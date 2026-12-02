import { and, desc, eq, inArray } from "drizzle-orm";
import { academicTerms, academicYears, assessments, attendances, auditLogs, grades, learners, marks, notifications, reportCards, schoolSettings, staffProfiles, subjects, teacherAllocations, users } from "../drizzle/schema";
import { getDb } from "./db";
import { assertScore, actorSchoolId, cbcLevel, getFinanceOverview, getSettings, writeAudit } from "./smis";
import { assignedRoles } from "./access";

export type AssessmentType = "mid_term" | "end_term";
export type MarklistType = AssessmentType | "average";
export type AssessmentScope = {
  academicYear: number;
  term: string;
  assessmentType: AssessmentType;
  gradeId: number;
  subjectId: number;
  teacherUserId?: number;
  customTitle?: string;
};

export function assessmentScopeKey(scope: Omit<AssessmentScope, "teacherUserId">) {
  return `${scope.academicYear}:${scope.term}:${scope.assessmentType}:${scope.gradeId}:${scope.subjectId}`;
}

export function missingAssessmentLearners(rosterIds: number[], rows: Array<{ learnerId: number; score: number | string | null }>) {
  const entered = new Set(rows.filter(row => row.score !== null).map(row => row.learnerId));
  return rosterIds.filter(id => !entered.has(id));
}

export function canTransitionAssessment(from: string, to: "approved" | "locked") {
  return to === "approved" ? from === "submitted" : from === "approved";
}

export function canClassTeacherReviewAssessment(status: string) {
  return status === "submitted";
}

export function averageAssessmentScores(midTerm: number | null, endTerm: number | null) {
  return midTerm === null || endTerm === null ? null : Math.round(((midTerm + endTerm) / 2) * 100) / 100;
}

type ActorAccess = { isAdmin: boolean; isMarklistReviewer: boolean; canOverrideInactiveTerm: boolean; profileRole: string | null };

async function requireDb() {
  const db = await getDb();
  if (!db) throw new Error("DATABASE_UNAVAILABLE");
  return db;
}

async function actorAccess(userId: number): Promise<ActorAccess> {
  const db = await requireDb();
  const row = (await db.select({ userRole: users.role, profileRole: staffProfiles.role })
    .from(users)
    .leftJoin(staffProfiles, eq(staffProfiles.userId, users.id))
    .where(eq(users.id, userId)).limit(1))[0];
  const profileRole = row?.profileRole ?? null;
  const roles = await assignedRoles(userId);
  return {
    isAdmin: ["admin", "super_admin"].includes(row?.userRole ?? "") || ["admin", "super_admin", "head_teacher", "deputy_head"].includes(profileRole ?? ""),
    isMarklistReviewer: roles.some(role => ["admin", "super_admin", "head_teacher", "deputy_head", "exam_council"].includes(role)),
    canOverrideInactiveTerm: roles.some(role => ["admin", "super_admin", "deputy_head"].includes(role)),
    profileRole,
  };
}

async function currentActiveTerm(db: Awaited<ReturnType<typeof requireDb>>, schoolId: number) {
  // Use the same operational scope as the school settings boundary. This
  // prevents the assessment entry card from falling back to an older settings
  // row while active teacher allocations are already on the new term.
  const allocationScope = (await db.select({ academicYear: teacherAllocations.academicYear, term: teacherAllocations.term })
    .from(teacherAllocations)
    .where(and(eq(teacherAllocations.schoolId, schoolId), eq(teacherAllocations.status, "active")))
    .orderBy(desc(teacherAllocations.academicYear), desc(teacherAllocations.id))
    .limit(1))[0];
  if (allocationScope) return allocationScope;
  const settings = (await db.select({ academicYear: schoolSettings.academicYear, term: schoolSettings.currentTerm })
    .from(schoolSettings).where(eq(schoolSettings.schoolId, schoolId)).limit(1))[0];
  if (settings) return settings;
  return (await db.select({ academicYear: academicYears.year, term: academicTerms.name })
    .from(academicYears)
    .innerJoin(academicTerms, eq(academicTerms.academicYearId, academicYears.id))
    .where(and(eq(academicYears.isCurrent, 1), eq(academicTerms.isActive, 1)))
    .limit(1))[0] ?? null;
}

async function assertTermEntryAllowed(scope: { academicYear: number; term: string }, schoolId: number, access: ActorAccess, allowInactiveTerm = false) {
  const db = await requireDb();
  const active = await currentActiveTerm(db, schoolId);
  if (!active) throw new Error("ACTIVE_TERM_NOT_CONFIGURED");
  if (active.academicYear === scope.academicYear && active.term === scope.term) return active;
  if (!access.canOverrideInactiveTerm) throw new Error(`INACTIVE_TERM_TEACHER_FORBIDDEN:${active.term}:${active.academicYear}`);
  if (!allowInactiveTerm) throw new Error(`INACTIVE_TERM_CONFIRMATION_REQUIRED:${scope.term}:${scope.academicYear}:${active.term}:${active.academicYear}`);
  return active;
}

export async function getActiveAssessmentTerm(userId: number) {
  const db = await requireDb();
  return currentActiveTerm(db, await actorSchoolId(userId));
}

export async function listInactiveTermOverrides(userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  if (!access.canOverrideInactiveTerm) throw new Error("FORBIDDEN");
  const schoolId = await actorSchoolId(userId);
  const rows = await db.select({ audit: auditLogs, user: users, staff: staffProfiles })
    .from(auditLogs)
    .leftJoin(users, eq(users.id, auditLogs.userId))
    .leftJoin(staffProfiles, eq(staffProfiles.userId, auditLogs.userId))
    .where(and(eq(auditLogs.schoolId, schoolId), eq(auditLogs.action, "assessment.inactive_term_override")))
    .orderBy(desc(auditLogs.createdAt));
  return rows.map(row => {
    let metadata: Record<string, unknown> = {};
    try { metadata = row.audit.metadata ? JSON.parse(row.audit.metadata) as Record<string, unknown> : {}; } catch { /* safe empty display */ }
    return { id: row.audit.id, changedAt: row.audit.createdAt, administrator: row.staff?.displayName ?? row.user?.name ?? row.user?.username ?? "Administrator", role: row.staff?.role ?? row.user?.role ?? "admin", assessmentId: row.audit.entityId, enteredTerm: String(metadata.enteredTerm ?? ""), enteredAcademicYear: Number(metadata.enteredAcademicYear ?? 0), activeTerm: String(metadata.activeTerm ?? ""), activeAcademicYear: Number(metadata.activeAcademicYear ?? 0), rowsUpdated: Number(metadata.rowsUpdated ?? 0) };
  });
}

async function allocationForScope(scope: AssessmentScope, userId: number, isAdmin: boolean) {
  const db = await requireDb();
  const filters = [
    eq(teacherAllocations.academicYear, scope.academicYear),
    eq(teacherAllocations.term, scope.term),
    eq(teacherAllocations.gradeId, scope.gradeId),
    eq(teacherAllocations.subjectId, scope.subjectId),
    eq(teacherAllocations.status, "active"),
  ];
  if (!isAdmin) filters.push(eq(teacherAllocations.teacherUserId, userId));
  else if (scope.teacherUserId) filters.push(eq(teacherAllocations.teacherUserId, scope.teacherUserId));
  const allocation = (await db.select().from(teacherAllocations).where(and(...filters)).orderBy(desc(teacherAllocations.id)).limit(1))[0];
  if (!allocation) throw new Error("ASSESSMENT_SCOPE_FORBIDDEN");
  return allocation;
}

async function assertAssessmentAccess(assessment: AssessmentScope, userId: number, isAdmin: boolean) {
  if (isAdmin) return;
  const db = await requireDb();
  const allocation = (await db.select({ id: teacherAllocations.id }).from(teacherAllocations).where(and(
    eq(teacherAllocations.teacherUserId, userId),
    eq(teacherAllocations.academicYear, assessment.academicYear),
    eq(teacherAllocations.term, assessment.term),
    eq(teacherAllocations.gradeId, assessment.gradeId),
    eq(teacherAllocations.subjectId, assessment.subjectId),
    eq(teacherAllocations.status, "active"),
  )).limit(1))[0];
  if (!allocation) throw new Error("ASSESSMENT_SCOPE_FORBIDDEN");
}

async function assessmentForScope(scope: AssessmentScope, schoolId?: number) {
  const db = await requireDb();
  const filters = [
    eq(assessments.academicYear, scope.academicYear),
    eq(assessments.term, scope.term),
    eq(assessments.assessmentType, scope.assessmentType),
    eq(assessments.gradeId, scope.gradeId),
    eq(assessments.subjectId, scope.subjectId),
  ];
  if (schoolId !== undefined) filters.push(eq(assessments.schoolId, schoolId));
  return (await db.select().from(assessments).where(and(...filters)).limit(1))[0] ?? null;
}

export async function listAssessmentScopes(userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  const schoolId = await actorSchoolId(userId);
  const filters = [
    eq(teacherAllocations.schoolId, schoolId),
    eq(teacherAllocations.status, "active"),] as ReturnType<typeof eq>[];
  if (!access.isAdmin && !access.isMarklistReviewer) filters.push(eq(teacherAllocations.teacherUserId, userId));
  if (!access.canOverrideInactiveTerm) {
    const active = await currentActiveTerm(db, schoolId);
    if (!active) return [];
    filters.push(eq(teacherAllocations.academicYear, active.academicYear), eq(teacherAllocations.term, active.term));
  }
  const rows = await db.select({ allocation: teacherAllocations, grade: grades, subject: subjects, staff: staffProfiles })
    .from(teacherAllocations)
    .innerJoin(grades, eq(grades.id, teacherAllocations.gradeId))
    .innerJoin(subjects, eq(subjects.id, teacherAllocations.subjectId))
    .leftJoin(staffProfiles, eq(staffProfiles.userId, teacherAllocations.teacherUserId))
    .where(and(...filters))
    .orderBy(desc(teacherAllocations.academicYear), grades.name, subjects.name);
  return rows.map(row => ({
    allocationId: row.allocation.id,
    academicYear: row.allocation.academicYear,
    term: row.allocation.term,
    gradeId: row.grade.id,
    gradeName: row.grade.name,
    gradeStream: row.grade.stream,
    subjectId: row.subject.id,
    subjectName: row.subject.name,
    subjectCode: row.subject.code,
    teacherUserId: row.allocation.teacherUserId,
    teacherName: row.staff?.displayName ?? `User ${row.allocation.teacherUserId}`,
  }));
}

/** Learners available to the report-card selector, scoped to the signed-in report role. */
export async function listReportLearners(userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  const schoolId = await actorSchoolId(userId);
  const rows = await db.select({ learner: learners, grade: grades })
    .from(learners)
    .leftJoin(grades, eq(grades.id, learners.gradeId))
    .where(access.isAdmin
      ? and(eq(learners.status, "active"), eq(learners.schoolId, schoolId))
      : and(eq(learners.status, "active"), eq(learners.schoolId, schoolId), eq(grades.classTeacherUserId, userId)))
    .orderBy(learners.fullName);
  return rows.map(({ learner, grade }) => ({
    ...learner,
    grade: grade ? `${grade.name}${grade.stream ? ` ${grade.stream}` : ""}` : "",
  }));
}

export async function ensureAssessment(scope: AssessmentScope, userId: number, allowInactiveTerm = false, allowCreate = true) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  const schoolId = await actorSchoolId(userId);
  await assertTermEntryAllowed(scope, schoolId, access, allowInactiveTerm);
  const existing = await assessmentForScope(scope, schoolId);
  if (existing) {
    await assertAssessmentAccess(existing, userId, access.isAdmin);
    if (access.isAdmin) await provisionAssessmentSet(scope, schoolId, userId);
    return existing;
  }
  const periodExists = (await db.select({ id: assessments.id })
    .from(assessments)
    .where(and(
      eq(assessments.schoolId, schoolId),
      eq(assessments.academicYear, scope.academicYear),
      eq(assessments.term, scope.term),
      eq(assessments.assessmentType, scope.assessmentType),
    ))
    .limit(1))[0];
  if (periodExists) {
    await provisionAssessmentSet(scope, schoolId, access.isAdmin ? userId : null);
    const provisioned = await assessmentForScope(scope, schoolId);
    if (provisioned) {
      await assertAssessmentAccess(provisioned, userId, access.isAdmin);
      return provisioned;
    }
  }
  if (!allowCreate) throw new Error("ASSESSMENT_MUST_BE_CREATED_BY_ADMINISTRATOR");
  const allocation = await allocationForScope(scope, userId, access.isAdmin);

  const grade = (await db.select().from(grades).where(eq(grades.id, scope.gradeId)).limit(1))[0];
  const subject = (await db.select().from(subjects).where(eq(subjects.id, scope.subjectId)).limit(1))[0];
  if (!grade || !subject) throw new Error("ASSESSMENT_MASTER_RECORD_NOT_FOUND");
  const title = scope.customTitle?.trim() || `${grade.name}${grade.stream ? ` ${grade.stream}` : ""} · ${subject.name} · ${scope.assessmentType.replace("_", " ")}`;
  try {
    const inserted = (await db.insert(assessments).values({
      schoolId,
      title,
      term: scope.term,
      academicYear: scope.academicYear,
      gradeId: scope.gradeId,
      subjectId: scope.subjectId,
      teacherUserId: allocation.teacherUserId,
      assessmentType: scope.assessmentType,
      status: "draft",
    }).$returningId())[0];
    await writeAudit(userId, "assessment.create", "assessment", inserted.id, { academicYear: scope.academicYear, term: scope.term, assessmentType: scope.assessmentType, gradeId: scope.gradeId, subjectId: scope.subjectId });
  } catch (error) {
    // Another user may have created the unique period/class/subject concurrently.
    const raced = await assessmentForScope(scope, schoolId);
    if (raced) return raced;
    throw error;
  }
  const created = await assessmentForScope(scope, schoolId);
  if (!created) throw new Error("ASSESSMENT_CREATE_FAILED");
  if (access.isAdmin) await provisionAssessmentSet(scope, schoolId, userId);
  return created;
}

async function provisionAssessmentSet(scope: AssessmentScope, schoolId: number, administratorId: number | null) {
  const db = await requireDb();
  const allocations = await db.select({ gradeId: teacherAllocations.gradeId, subjectId: teacherAllocations.subjectId, teacherUserId: teacherAllocations.teacherUserId })
    .from(teacherAllocations)
    .where(and(
      eq(teacherAllocations.schoolId, schoolId),
      eq(teacherAllocations.academicYear, scope.academicYear),
      eq(teacherAllocations.term, scope.term),
      eq(teacherAllocations.status, "active"),
    ));
  for (const allocation of allocations) {
    const existing = await assessmentForScope({ ...scope, gradeId: allocation.gradeId, subjectId: allocation.subjectId }, schoolId);
    if (existing) continue;
    const grade = (await db.select().from(grades).where(eq(grades.id, allocation.gradeId)).limit(1))[0];
    const subject = (await db.select().from(subjects).where(eq(subjects.id, allocation.subjectId)).limit(1))[0];
    if (!grade || !subject) continue;
    const title = `${grade.name}${grade.stream ? ` ${grade.stream}` : ""} · ${subject.name} · ${scope.assessmentType.replace("_", " ")}`;
    try {
      const inserted = (await db.insert(assessments).values({ schoolId, title, term: scope.term, academicYear: scope.academicYear, gradeId: allocation.gradeId, subjectId: allocation.subjectId, teacherUserId: allocation.teacherUserId, assessmentType: scope.assessmentType, status: "draft" }).$returningId())[0];
      if (inserted?.id && administratorId !== null) await writeAudit(administratorId, "assessment.create", "assessment", inserted.id, { provisioned: true, academicYear: scope.academicYear, term: scope.term, assessmentType: scope.assessmentType, gradeId: allocation.gradeId, subjectId: allocation.subjectId });
    } catch {
      // A concurrent administrator may have provisioned this scope already.
    }
  }
}

export async function getAssessmentEntries(assessmentId: number, userId: number) {
  const db = await requireDb();
  const schoolId = await actorSchoolId(userId);
  const assessment = (await db.select().from(assessments).where(and(eq(assessments.id, assessmentId), eq(assessments.schoolId, schoolId))).limit(1))[0];
  if (!assessment) throw new Error("ASSESSMENT_NOT_FOUND");
  const access = await actorAccess(userId);
  await assertAssessmentAccess(assessment, userId, access.isAdmin);
  const roster = await db.select().from(learners).where(and(eq(learners.schoolId, schoolId), eq(learners.gradeId, assessment.gradeId), eq(learners.status, "active"))).orderBy(learners.fullName);
  const saved = await db.select().from(marks).where(and(eq(marks.schoolId, schoolId), eq(marks.assessmentId, assessmentId)));
  const byLearner = new Map(saved.map(mark => [mark.learnerId, mark]));
  return {
    assessment,
    learners: roster.map(learner => {
      const mark = byLearner.get(learner.id);
      return {
        learnerId: learner.id,
        fullName: learner.fullName,
        admissionNumber: learner.admissionNumber,
        score: mark?.score == null ? null : Number(mark.score),
        teacherRemark: mark?.teacherRemark ?? "",
        missing: mark?.score == null,
        updatedAt: mark?.updatedAt ?? null,
      };
    }),
  };
}

export async function saveAssessmentMarks(input: { assessmentId: number; rows: Array<{ learnerId: number; score: number | null; teacherRemark?: string | null }>; allowInactiveTerm?: boolean }, userId: number) {
  const db = await requireDb();
  const schoolId = await actorSchoolId(userId);
  if (new Set(input.rows.map(row => row.learnerId)).size !== input.rows.length) throw new Error("DUPLICATE_LEARNER_MARK");
  const assessment = (await db.select().from(assessments).where(and(eq(assessments.id, input.assessmentId), eq(assessments.schoolId, schoolId))).limit(1))[0];
  if (!assessment) throw new Error("ASSESSMENT_NOT_FOUND");
  const access = await actorAccess(userId);
  const active = await assertTermEntryAllowed(assessment, schoolId, access, input.allowInactiveTerm === true);
  await assertAssessmentAccess(assessment, userId, access.isAdmin);
  if (assessment.status === "locked") throw new Error("ASSESSMENT_LOCKED_USE_CORRECTION");
  if (assessment.status === "approved") throw new Error("ASSESSMENT_APPROVED_USE_CORRECTION");
  if (assessment.status === "submitted" && !access.isAdmin) throw new Error("ASSESSMENT_SUBMITTED");

  const roster = await db.select({ id: learners.id }).from(learners).where(and(eq(learners.schoolId, schoolId), eq(learners.gradeId, assessment.gradeId), eq(learners.status, "active")));
  const allowedLearners = new Set(roster.map(row => row.id));
  for (const row of input.rows) {
    if (!allowedLearners.has(row.learnerId)) throw new Error("LEARNER_OUTSIDE_ASSESSMENT_CLASS");
    if (row.score !== null) assertScore(row.score);
    const score = row.score === null ? null : String(row.score);
    const values = {
      schoolId,
      assessmentId: assessment.id,
      learnerId: row.learnerId,
      subjectId: assessment.subjectId,
      teacherUserId: userId,
      score,
      midTerm: assessment.assessmentType === "mid_term" ? score : null,
      endTerm: assessment.assessmentType === "end_term" ? score : null,
      average: score,
      cbcLevel: row.score === null ? null : cbcLevel(row.score) as "EE1" | "EE2" | "ME1" | "ME2" | "AE1" | "AE2" | "BE1" | "BE2",
      teacherRemark: row.teacherRemark?.trim() || null,
      updatedByUserId: userId,
      updatedAt: new Date(),
    };
    await db.insert(marks).values(values).onDuplicateKeyUpdate({ set: values });
  }
  await writeAudit(userId, "assessment.marks.save", "assessment", assessment.id, { rowsUpdated: input.rows.length, assessmentType: assessment.assessmentType, gradeId: assessment.gradeId, subjectId: assessment.subjectId });
  if (active.academicYear !== assessment.academicYear || active.term !== assessment.term) {
    await writeAudit(userId, "assessment.inactive_term_override", "assessment", assessment.id, { enteredTerm: assessment.term, enteredAcademicYear: assessment.academicYear, activeTerm: active.term, activeAcademicYear: active.academicYear, rowsUpdated: input.rows.length });
  }
  return { ok: true, rowsUpdated: input.rows.length };
}

export async function submitAssessment(assessmentId: number, userId: number) {
  const db = await requireDb();
  const schoolId = await actorSchoolId(userId);
  const assessment = (await db.select().from(assessments).where(and(eq(assessments.id, assessmentId), eq(assessments.schoolId, schoolId))).limit(1))[0];
  if (!assessment) throw new Error("ASSESSMENT_NOT_FOUND");
  const access = await actorAccess(userId);
  await assertAssessmentAccess(assessment, userId, access.isAdmin);
  if (assessment.status === "locked" || assessment.status === "approved") throw new Error("ASSESSMENT_STATUS_FINAL");
  const roster = await db.select({ id: learners.id }).from(learners).where(and(eq(learners.schoolId, schoolId), eq(learners.gradeId, assessment.gradeId), eq(learners.status, "active")));
  const saved = await db.select({ learnerId: marks.learnerId, score: marks.score }).from(marks).where(and(eq(marks.schoolId, schoolId), eq(marks.assessmentId, assessment.id)));
  const missingCount = missingAssessmentLearners(roster.map(row => row.id), saved).length;
  if (!roster.length) throw new Error("ASSESSMENT_CLASS_HAS_NO_ACTIVE_LEARNERS");
  if (missingCount) throw new Error(`ASSESSMENT_HAS_MISSING_MARKS:${missingCount}`);
  await db.update(assessments).set({ status: "submitted", submittedAt: new Date(), returnedByUserId: null, returnedAt: null, returnReason: null, updatedAt: new Date() }).where(and(eq(assessments.id, assessment.id), eq(assessments.schoolId, schoolId)));
  await writeAudit(userId, "assessment.submit", "assessment", assessment.id, { academicYear: assessment.academicYear, term: assessment.term, assessmentType: assessment.assessmentType, gradeId: assessment.gradeId, subjectId: assessment.subjectId });
  return { ok: true, status: "submitted" as const, learnerCount: roster.length };
}

async function assertAssessmentReviewer(assessment: typeof assessments.$inferSelect, userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  const schoolId = await actorSchoolId(userId);
  if (assessment.schoolId !== schoolId) throw new Error("ASSESSMENT_NOT_FOUND");
  const grade = (await db.select({ classTeacherUserId: grades.classTeacherUserId }).from(grades).where(and(eq(grades.id, assessment.gradeId), eq(grades.schoolId, schoolId))).limit(1))[0];
  if (grade?.classTeacherUserId === userId && assessment.teacherUserId === userId) throw new Error("CLASS_TEACHER_CANNOT_APPROVE_OWN_MARKS");
  if (access.isMarklistReviewer) return { schoolId, isClassTeacher: false };
  if (grade?.classTeacherUserId !== userId) throw new Error("CLASS_TEACHER_APPROVAL_SCOPE_FORBIDDEN");
  return { schoolId, isClassTeacher: true };
}

export async function reviewAssessment(input: { assessmentId: number; action: "approve" | "return"; reason?: string | null }, userId: number) {
  const db = await requireDb();
  const schoolId = await actorSchoolId(userId);
  const assessment = (await db.select().from(assessments).where(and(eq(assessments.id, input.assessmentId), eq(assessments.schoolId, schoolId))).limit(1))[0];
  if (!assessment) throw new Error("ASSESSMENT_NOT_FOUND");
  await assertAssessmentReviewer(assessment, userId);
  if (!canClassTeacherReviewAssessment(assessment.status)) throw new Error("ASSESSMENT_MUST_BE_SUBMITTED");
  const now = new Date();
  if (input.action === "return") {
    const reason = input.reason?.trim() ?? "";
    if (reason.length < 10) throw new Error("RETURN_REASON_REQUIRED");
    await db.update(assessments).set({ status: "returned", returnedByUserId: userId, returnedAt: now, returnReason: reason, updatedAt: now }).where(and(eq(assessments.id, assessment.id), eq(assessments.schoolId, schoolId)));
    await db.insert(notifications).values({ schoolId, recipientUserId: assessment.teacherUserId, audience: "staff", title: "Assessment returned for correction", body: `${assessment.title} · ${assessment.term} ${assessment.academicYear} was returned for correction. Feedback: ${reason}`, status: "published", createdByUserId: userId });
    await writeAudit(userId, "assessment.return", "assessment", assessment.id, { reason, from: assessment.status, to: "returned" });
    return { ok: true, status: "returned" as const };
  }
  const roster = await db.select({ id: learners.id }).from(learners).where(and(eq(learners.schoolId, schoolId), eq(learners.gradeId, assessment.gradeId), eq(learners.status, "active")));
  const saved = await db.select({ learnerId: marks.learnerId, score: marks.score }).from(marks).where(and(eq(marks.schoolId, schoolId), eq(marks.assessmentId, assessment.id)));
  if (!roster.length || missingAssessmentLearners(roster.map(row => row.id), saved).length) throw new Error("ASSESSMENT_INCOMPLETE_CANNOT_APPROVE");
  await db.update(assessments).set({ status: "approved", verifiedByUserId: userId, verifiedAt: now, updatedAt: now }).where(and(eq(assessments.id, assessment.id), eq(assessments.schoolId, schoolId)));
  await writeAudit(userId, "assessment.class_teacher_approve", "assessment", assessment.id, { from: assessment.status, to: "approved" });
  return { ok: true, status: "approved" as const };
}

export async function batchApproveAssessments(assessmentIds: number[], userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  if (!access.isAdmin) throw new Error("ASSESSMENT_ADMIN_REQUIRED");
  const uniqueIds = Array.from(new Set(assessmentIds));
  if (!uniqueIds.length) throw new Error("BATCH_APPROVAL_SELECTION_REQUIRED");
  const schoolId = await actorSchoolId(userId);
  const rows = await db.select().from(assessments).where(and(eq(assessments.schoolId, schoolId), inArray(assessments.id, uniqueIds)));
  if (rows.length !== uniqueIds.length) throw new Error("ASSESSMENT_NOT_FOUND");
  if (rows.some(row => row.status !== "submitted")) throw new Error("BATCH_APPROVAL_ONLY_SUBMITTED");
  const gradeIds = Array.from(new Set(rows.map(row => row.gradeId)));
  const rosters = await db.select({ id: learners.id, gradeId: learners.gradeId }).from(learners).where(and(eq(learners.schoolId, schoolId), inArray(learners.gradeId, gradeIds), eq(learners.status, "active")));
  const rosterByGrade = new Map<number, number[]>();
  for (const learner of rosters) rosterByGrade.set(learner.gradeId, [...(rosterByGrade.get(learner.gradeId) ?? []), learner.id]);
  const saved = await db.select({ assessmentId: marks.assessmentId, learnerId: marks.learnerId, score: marks.score }).from(marks).where(and(eq(marks.schoolId, schoolId), inArray(marks.assessmentId, uniqueIds)));
  for (const assessment of rows) {
    const rosterIds = rosterByGrade.get(assessment.gradeId) ?? [];
    const assessmentMarks = saved.filter(mark => mark.assessmentId === assessment.id);
    if (!rosterIds.length || missingAssessmentLearners(rosterIds, assessmentMarks).length) throw new Error(`BATCH_APPROVAL_INCOMPLETE:${assessment.id}`);
  }
  const now = new Date();
  await db.transaction(async tx => {
    for (const assessment of rows) {
      await tx.update(assessments).set({ status: "approved", verifiedByUserId: userId, verifiedAt: now, updatedAt: now }).where(and(eq(assessments.id, assessment.id), eq(assessments.schoolId, schoolId), eq(assessments.status, "submitted")));
      await tx.insert(auditLogs).values({ schoolId, userId, action: "assessment.batch_approve", entityType: "assessment", entityId: String(assessment.id), metadata: JSON.stringify({ from: assessment.status, to: "approved", batchSize: rows.length }) });
    }
  });
  return { ok: true, approved: rows.length };
}

export async function batchReturnAssessments(input: { assessmentIds: number[]; reason: string }, userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  if (!access.isAdmin) throw new Error("ASSESSMENT_ADMIN_REQUIRED");
  const uniqueIds = Array.from(new Set(input.assessmentIds));
  const reason = input.reason.trim();
  if (!uniqueIds.length) throw new Error("BATCH_APPROVAL_SELECTION_REQUIRED");
  if (reason.length < 10) throw new Error("RETURN_REASON_REQUIRED");
  const schoolId = await actorSchoolId(userId);
  const rows = await db.select().from(assessments).where(and(eq(assessments.schoolId, schoolId), inArray(assessments.id, uniqueIds)));
  if (rows.length !== uniqueIds.length) throw new Error("ASSESSMENT_NOT_FOUND");
  if (rows.some(row => row.status !== "submitted")) throw new Error("BATCH_APPROVAL_ONLY_SUBMITTED");
  const now = new Date();
  await db.transaction(async tx => {
    for (const assessment of rows) {
      await tx.update(assessments).set({ status: "returned", returnedByUserId: userId, returnedAt: now, returnReason: reason, updatedAt: now }).where(and(eq(assessments.id, assessment.id), eq(assessments.schoolId, schoolId), eq(assessments.status, "submitted")));
      await tx.insert(notifications).values({ schoolId, recipientUserId: assessment.teacherUserId, audience: "staff", title: "Assessment returned for correction", body: `${assessment.title} · ${assessment.term} ${assessment.academicYear} was returned for correction. Feedback: ${reason}`, status: "published", createdByUserId: userId });
      await tx.insert(auditLogs).values({ schoolId, userId, action: "assessment.batch_return", entityType: "assessment", entityId: String(assessment.id), metadata: JSON.stringify({ from: assessment.status, to: "returned", reason, batchSize: rows.length }) });
    }
  });
  return { ok: true, returned: rows.length };
}

export async function listAssessmentApprovals(userId: number) {
  const db = await requireDb();
  const schoolId = await actorSchoolId(userId);
  const access = await actorAccess(userId);
  const rows = await db.select({ assessment: assessments, grade: grades, subject: subjects, teacher: staffProfiles })
    .from(assessments)
    .innerJoin(grades, eq(grades.id, assessments.gradeId))
    .innerJoin(subjects, eq(subjects.id, assessments.subjectId))
    .leftJoin(staffProfiles, eq(staffProfiles.userId, assessments.teacherUserId))
    .where(and(eq(assessments.schoolId, schoolId), access.isMarklistReviewer ? eq(grades.schoolId, schoolId) : eq(grades.classTeacherUserId, userId)))
    .orderBy(desc(assessments.updatedAt), grades.name, subjects.name);
  if (!rows.length) return [];
  const assessmentIds = rows.map(row => row.assessment.id);
  const saved = await db.select({ assessmentId: marks.assessmentId, learnerId: marks.learnerId, score: marks.score }).from(marks).where(and(eq(marks.schoolId, schoolId), inArray(marks.assessmentId, assessmentIds)));
  const marksByAssessment = new Map<number, typeof saved>();
  for (const row of saved) marksByAssessment.set(row.assessmentId, [...(marksByAssessment.get(row.assessmentId) ?? []), row]);
  const rosterCounts = new Map<number, number>();
  for (const gradeId of Array.from(new Set(rows.map(row => row.assessment.gradeId)))) {
    const roster = await db.select({ id: learners.id }).from(learners).where(and(eq(learners.schoolId, schoolId), eq(learners.gradeId, gradeId), eq(learners.status, "active")));
    rosterCounts.set(gradeId, roster.length);
  }
  return rows.map(row => {
    const entered = (marksByAssessment.get(row.assessment.id) ?? []).filter(mark => mark.score !== null).length;
    const rosterCount = rosterCounts.get(row.assessment.gradeId) ?? 0;
    return { assessment: row.assessment, grade: row.grade, subject: row.subject, teacherName: row.teacher?.displayName ?? `User ${row.assessment.teacherUserId}`, entered, missing: Math.max(0, rosterCount - entered), canReview: row.assessment.status === "submitted" };
  });
}

export async function listAssessmentReturnHistory(userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  if (!access.isAdmin) throw new Error("ASSESSMENT_ADMIN_REQUIRED");
  const schoolId = await actorSchoolId(userId);
  const logs = await db.select({ log: auditLogs, actorName: users.name, actorUsername: users.username })
    .from(auditLogs)
    .leftJoin(users, eq(users.id, auditLogs.userId))
    .where(and(eq(auditLogs.schoolId, schoolId), inArray(auditLogs.action, ["assessment.return", "assessment.batch_return"])))
    .orderBy(desc(auditLogs.createdAt), desc(auditLogs.id));
  const assessmentIds = Array.from(new Set(logs.map(row => Number(row.log.entityId)).filter(id => Number.isInteger(id) && id > 0)));
  if (!assessmentIds.length) return [];
  const assessmentsWithContext = await db.select({ assessment: assessments, grade: grades, subject: subjects, teacher: staffProfiles })
    .from(assessments)
    .innerJoin(grades, and(eq(grades.id, assessments.gradeId), eq(grades.schoolId, schoolId)))
    .innerJoin(subjects, and(eq(subjects.id, assessments.subjectId), eq(subjects.schoolId, schoolId)))
    .leftJoin(staffProfiles, and(eq(staffProfiles.userId, assessments.teacherUserId), eq(staffProfiles.schoolId, schoolId)))
    .where(and(eq(assessments.schoolId, schoolId), inArray(assessments.id, assessmentIds)));
  const byId = new Map(assessmentsWithContext.map(row => [row.assessment.id, row]));
  return logs.flatMap(row => {
    const assessmentId = Number(row.log.entityId);
    const context = byId.get(assessmentId);
    if (!context) return [];
    let metadata: Record<string, unknown> = {};
    try { metadata = JSON.parse(row.log.metadata ?? "{}"); } catch { /* retain the audit row with a safe fallback */ }
    return [{
      id: row.log.id,
      returnedAt: row.log.createdAt,
      assessmentId,
      feedback: typeof metadata.reason === "string" ? metadata.reason : context.assessment.returnReason ?? "Feedback recorded in audit history",
      administrator: row.actorName ?? row.actorUsername ?? `User ${row.log.userId ?? "unknown"}`,
      grade: context.grade,
      subject: context.subject,
      teacherName: context.teacher?.displayName ?? `User ${context.assessment.teacherUserId}`,
      term: context.assessment.term,
      academicYear: context.assessment.academicYear,
      assessmentType: context.assessment.assessmentType,
    }];
  });
}

export async function setAssessmentFinalState(input: { assessmentId: number; status: "approved" | "locked" }, userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  if (!access.isAdmin) throw new Error("ASSESSMENT_ADMIN_REQUIRED");
  const schoolId = await actorSchoolId(userId);
  const assessment = (await db.select().from(assessments).where(and(eq(assessments.id, input.assessmentId), eq(assessments.schoolId, schoolId))).limit(1))[0];
  if (!assessment) throw new Error("ASSESSMENT_NOT_FOUND");
  if (!canTransitionAssessment(assessment.status, input.status)) {
    throw new Error(input.status === "approved" ? "ASSESSMENT_MUST_BE_SUBMITTED" : "ASSESSMENT_MUST_BE_APPROVED");
  }
  if (input.status === "approved") {
    const roster = await db.select({ id: learners.id }).from(learners).where(and(eq(learners.schoolId, schoolId), eq(learners.gradeId, assessment.gradeId), eq(learners.status, "active")));
    const saved = await db.select({ learnerId: marks.learnerId, score: marks.score }).from(marks).where(and(eq(marks.schoolId, schoolId), eq(marks.assessmentId, assessment.id)));
    if (!roster.length || missingAssessmentLearners(roster.map(row => row.id), saved).length) throw new Error("ASSESSMENT_INCOMPLETE_CANNOT_APPROVE");
  }
  const now = new Date();
  await db.update(assessments).set(input.status === "approved"
    ? { status: "approved", verifiedByUserId: userId, verifiedAt: now, updatedAt: now }
    : { status: "locked", lockedAt: now, updatedAt: now }).where(and(eq(assessments.id, assessment.id), eq(assessments.schoolId, schoolId)));
  await writeAudit(userId, `assessment.${input.status}`, "assessment", assessment.id, { from: assessment.status, to: input.status });
  return { ok: true, status: input.status };
}

export async function correctLockedAssessmentMark(input: { assessmentId: number; learnerId: number; score: number; reason: string }, userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  if (!access.isAdmin) throw new Error("ASSESSMENT_ADMIN_REQUIRED");
  if (input.reason.trim().length < 10) throw new Error("CORRECTION_REASON_REQUIRED");
  const assessment = (await db.select().from(assessments).where(eq(assessments.id, input.assessmentId)).limit(1))[0];
  if (!assessment || assessment.status !== "locked") throw new Error("ASSESSMENT_NOT_LOCKED");
  const existing = (await db.select().from(marks).where(and(eq(marks.assessmentId, input.assessmentId), eq(marks.learnerId, input.learnerId))).limit(1))[0];
  if (!existing) throw new Error("MARK_NOT_FOUND");
  const score = assertScore(input.score);
  const level = cbcLevel(score) as "EE1" | "EE2" | "ME1" | "ME2" | "AE1" | "AE2" | "BE1" | "BE2";
  await db.update(marks).set({
    score: String(score),
    midTerm: assessment.assessmentType === "mid_term" ? String(score) : null,
    endTerm: assessment.assessmentType === "end_term" ? String(score) : null,
    average: String(score),
    cbcLevel: level,
    updatedByUserId: userId,
    updatedAt: new Date(),
  }).where(eq(marks.id, existing.id));
  await writeAudit(userId, "assessment.locked_mark.correct", "mark", existing.id, {
    assessmentId: assessment.id,
    learnerId: input.learnerId,
    oldScore: existing.score == null ? null : Number(existing.score),
    newScore: score,
    reason: input.reason.trim(),
  });
  return { ok: true, score, cbcLevel: level };
}

export async function getClassMarklist(input: { academicYear: number; term: string; assessmentType: MarklistType; gradeId: number }, userId: number) {
  const db = await requireDb();
  const access = await actorAccess(userId);
  const schoolId = await actorSchoolId(userId);
  const filters = [
    eq(teacherAllocations.schoolId, schoolId),
    eq(teacherAllocations.academicYear, input.academicYear),
    eq(teacherAllocations.term, input.term),
    eq(teacherAllocations.gradeId, input.gradeId),
    eq(teacherAllocations.status, "active"),
  ];
  if (!access.isAdmin && !access.isMarklistReviewer) filters.push(eq(teacherAllocations.teacherUserId, userId));
  const allocationRows = await db.select({ allocation: teacherAllocations, subject: subjects, staff: staffProfiles })
    .from(teacherAllocations)
    .innerJoin(subjects, eq(subjects.id, teacherAllocations.subjectId))
    .leftJoin(staffProfiles, eq(staffProfiles.userId, teacherAllocations.teacherUserId))
    .where(and(...filters))
    .orderBy(subjects.name);
  if (!allocationRows.length) throw new Error("MARKLIST_SCOPE_FORBIDDEN");

  const grade = (await db.select().from(grades).where(and(eq(grades.id, input.gradeId), eq(grades.schoolId, schoolId))).limit(1))[0];
  if (!grade) throw new Error("GRADE_NOT_FOUND");
  const school = (await db.select().from(schoolSettings).where(eq(schoolSettings.schoolId, schoolId)).limit(1))[0] ?? null;
  const roster = await db.select().from(learners).where(and(eq(learners.schoolId, schoolId), eq(learners.gradeId, input.gradeId), eq(learners.status, "active"))).orderBy(learners.fullName);
  const subjectRows = Array.from(new Map(allocationRows.map(row => [row.subject.id, {
    id: row.subject.id,
    name: row.subject.name,
    code: row.subject.code,
    assessmentId: null as number | null,
    status: "missing" as string,
    teacherName: row.staff?.displayName ?? `User ${row.allocation.teacherUserId}`,
  }])).values());
  const selectedAssessmentTypes: AssessmentType[] = input.assessmentType === "average" ? ["mid_term", "end_term"] : [input.assessmentType];
  const assessmentsForPeriod = await db.select().from(assessments).where(and(
    eq(assessments.academicYear, input.academicYear),
    eq(assessments.term, input.term),
    inArray(assessments.assessmentType, selectedAssessmentTypes),
    eq(assessments.gradeId, input.gradeId),
    eq(assessments.schoolId, schoolId),
  ));
  const assessmentBySubjectType = new Map(assessmentsForPeriod.map(row => [`${row.subjectId}:${row.assessmentType}`, row]));
  for (const subject of subjectRows) {
    if (input.assessmentType === "average") {
      const periodRecords = selectedAssessmentTypes.map(type => assessmentBySubjectType.get(`${subject.id}:${type}`));
      const statuses = periodRecords.filter((row): row is NonNullable<typeof row> => Boolean(row)).map(row => row.status);
      subject.status = periodRecords.some(row => !row) ? "missing" : statuses.every(status => status === "locked") ? "locked" : statuses.every(status => status === "approved" || status === "locked") ? "approved" : statuses.includes("submitted") ? "submitted" : "draft";
    } else {
      const record = assessmentBySubjectType.get(`${subject.id}:${input.assessmentType}`);
      if (record) {
        subject.assessmentId = record.id;
        subject.status = record.status;
      }
    }
  }
  const assessmentIds = assessmentsForPeriod.map(row => row.id);
  const saved = assessmentIds.length
    ? await db.select().from(marks).where(and(inArray(marks.assessmentId, assessmentIds), eq(marks.schoolId, schoolId)))
    : [];
  const assessmentTypeById = new Map(assessmentsForPeriod.map(row => [row.id, row.assessmentType]));
  const changedByIds = Array.from(new Set(saved.map(row => row.updatedByUserId).filter((id): id is number => id !== null)));
  const changedByUsers = changedByIds.length ? await db.select({ id: users.id, name: users.name, username: users.username }).from(users).where(inArray(users.id, changedByIds)) : [];
  const changedByName = new Map(changedByUsers.map(row => [row.id, row.name ?? row.username ?? `User ${row.id}`]));
  const marksBySubjectLearnerType = new Map(saved.map(row => [`${row.subjectId}:${row.learnerId}:${assessmentTypeById.get(row.assessmentId)}`, row]));
  const classList = roster.map(learner => {
    const subjectMarks = subjectRows.map(subject => {
      const mid = marksBySubjectLearnerType.get(`${subject.id}:${learner.id}:mid_term`);
      const end = marksBySubjectLearnerType.get(`${subject.id}:${learner.id}:end_term`);
      const selected = input.assessmentType === "average" ? null : marksBySubjectLearnerType.get(`${subject.id}:${learner.id}:${input.assessmentType}`);
      const midScore = mid?.score == null ? null : Number(mid.score);
      const endScore = end?.score == null ? null : Number(end.score);
      const score = input.assessmentType === "average"
        ? averageAssessmentScores(midScore, endScore)
        : selected?.score == null ? null : Number(selected.score);
      const changed = input.assessmentType === "average" ? (end ?? mid) : selected;
      return { subjectId: subject.id, score, cbcLevel: score === null ? null : cbcLevel(score), missing: score === null, lastChangedBy: changed?.updatedByUserId ? (changedByName.get(changed.updatedByUserId) ?? `User ${changed.updatedByUserId}`) : null, lastChangedAt: changed?.updatedAt ?? null };
    });
    const entered = subjectMarks.filter(mark => mark.score !== null);
    const total = entered.reduce((sum, mark) => sum + (mark.score ?? 0), 0);
    return {
      learnerId: learner.id,
      admissionNumber: learner.admissionNumber,
      fullName: learner.fullName,
      marks: subjectMarks,
      enteredCount: entered.length,
      missingCount: subjectMarks.length - entered.length,
      total: entered.length ? Math.round(total * 100) / 100 : null,
      average: entered.length ? Math.round((total / entered.length) * 100) / 100 : null,
    };
  });
  return {
    schoolName: school?.schoolName ?? "School",
    academicYear: input.academicYear,
    term: input.term,
    assessmentType: input.assessmentType,
    grade: { id: grade.id, name: grade.name, stream: grade.stream },
    subjects: subjectRows,
    learners: classList,
    missingCount: classList.reduce((sum, row) => sum + row.missingCount, 0),
  };
}

export async function getPerformanceReports(input: { academicYear: number; term: string; gradeId?: number }, userId: number) {
  const db = await requireDb();
  const schoolId = await actorSchoolId(userId);
  const gradeRows = await db.select({ id: grades.id, name: grades.name, stream: grades.stream }).from(grades).where(eq(grades.schoolId, schoolId)).orderBy(grades.name);
  const selectedGrades = input.gradeId ? gradeRows.filter(row => row.id === input.gradeId) : gradeRows;
  const gradeIds = selectedGrades.map(row => row.id);
  if (!gradeIds.length) return { academicYear: input.academicYear, term: input.term, grades: gradeRows, rows: [], subjects: [] };
  const assessmentRows = await db.select().from(assessments).where(and(eq(assessments.schoolId, schoolId), eq(assessments.academicYear, input.academicYear), eq(assessments.term, input.term), inArray(assessments.gradeId, gradeIds)));
  const assessmentIds = assessmentRows.map(row => row.id);
  const markRows = assessmentIds.length ? await db.select().from(marks).where(and(eq(marks.schoolId, schoolId), inArray(marks.assessmentId, assessmentIds))) : [];
  const subjectIds = Array.from(new Set(markRows.map(row => row.subjectId)));
  const subjectRows = subjectIds.length ? await db.select({ id: subjects.id, name: subjects.name, code: subjects.code }).from(subjects).where(and(eq(subjects.schoolId, schoolId), inArray(subjects.id, subjectIds))) : [];
  const subjectName = new Map(subjectRows.map(row => [row.id, row.name]));
  const bySubject = subjectIds.map(subjectId => {
    const scores = markRows.filter(row => row.subjectId === subjectId).map(row => Number(row.score)).filter(Number.isFinite);
    return { subjectId, subject: subjectName.get(subjectId) ?? `Subject ${subjectId}`, averageMark: scores.length ? Math.round(scores.reduce((a,b) => a + b, 0) / scores.length * 100) / 100 : null, highest: scores.length ? Math.max(...scores) : null, lowest: scores.length ? Math.min(...scores) : null, enteredMarks: scores.length };
  }).sort((a, b) => a.subject.localeCompare(b.subject));
  const byGrade = selectedGrades.map(grade => {
    const ids = new Set(assessmentRows.filter(row => row.gradeId === grade.id).map(row => row.id));
    const scores = markRows.filter(row => ids.has(row.assessmentId)).map(row => Number(row.score)).filter(Number.isFinite);
    return { gradeId: grade.id, grade: grade.name, stream: grade.stream, learnersAssessed: new Set(markRows.filter(row => ids.has(row.assessmentId)).map(row => row.learnerId)).size, enteredMarks: scores.length, averageMark: scores.length ? Math.round(scores.reduce((a,b) => a + b, 0) / scores.length * 100) / 100 : null, highest: scores.length ? Math.max(...scores) : null, lowest: scores.length ? Math.min(...scores) : null };
  });
  return { academicYear: input.academicYear, term: input.term, grades: gradeRows, rows: byGrade, subjects: bySubject };
}

export async function getSubjectGradeDistributionReport(input: { academicYear: number; term: string; gradeId: number; assessmentType: AssessmentType }, userId: number) {
  const db = await requireDb();
  const schoolId = await actorSchoolId(userId);
  const gradeRow = (await db.select({ id: grades.id, name: grades.name, stream: grades.stream }).from(grades).where(and(eq(grades.id, input.gradeId), eq(grades.schoolId, schoolId))).limit(1))[0];
  if (!gradeRow) throw new Error("GRADE_NOT_FOUND");
  const school = (await db.select().from(schoolSettings).where(eq(schoolSettings.schoolId, schoolId)).limit(1))[0] ?? null;
  const roster = await db.select({ id: learners.id }).from(learners).where(and(eq(learners.schoolId, schoolId), eq(learners.gradeId, input.gradeId), eq(learners.status, "active")));
  const assessmentRows = await db.select().from(assessments).where(and(eq(assessments.schoolId, schoolId), eq(assessments.gradeId, input.gradeId), eq(assessments.academicYear, input.academicYear), eq(assessments.term, input.term), eq(assessments.assessmentType, input.assessmentType)));
  const assessmentIds = assessmentRows.map(row => row.id);
  const markRows = assessmentIds.length ? await db.select().from(marks).where(and(eq(marks.schoolId, schoolId), inArray(marks.assessmentId, assessmentIds), inArray(marks.learnerId, roster.map(row => row.id)))) : [];
  const previousAssessmentRows = await db.select().from(assessments).where(and(eq(assessments.schoolId, schoolId), eq(assessments.gradeId, input.gradeId), eq(assessments.academicYear, input.academicYear - 1), eq(assessments.term, input.term), eq(assessments.assessmentType, input.assessmentType)));
  const previousAssessmentIds = previousAssessmentRows.map(row => row.id);
  const previousMarks = previousAssessmentIds.length ? await db.select().from(marks).where(and(eq(marks.schoolId, schoolId), inArray(marks.assessmentId, previousAssessmentIds))) : [];
  const subjectIds = Array.from(new Set(assessmentRows.map(row => row.subjectId)));
  const subjectRows = subjectIds.length ? await db.select().from(subjects).where(and(eq(subjects.schoolId, schoolId), inArray(subjects.id, subjectIds))).orderBy(subjects.name) : [];
  const allocationRows = subjectIds.length ? await db.select({ allocation: teacherAllocations, staff: staffProfiles }).from(teacherAllocations).leftJoin(staffProfiles, eq(staffProfiles.userId, teacherAllocations.teacherUserId)).where(and(eq(teacherAllocations.schoolId, schoolId), eq(teacherAllocations.gradeId, input.gradeId), eq(teacherAllocations.academicYear, input.academicYear), eq(teacherAllocations.term, input.term), eq(teacherAllocations.status, "active"), inArray(teacherAllocations.subjectId, subjectIds))) : [];
  const teacherBySubject = new Map<number, string[]>()
  for (const row of allocationRows) { const name = row.staff?.displayName ?? `User ${row.allocation.teacherUserId}`; teacherBySubject.set(row.allocation.subjectId, [...(teacherBySubject.get(row.allocation.subjectId) ?? []), name]); }
  const points: Record<string, number> = { EE1: 8, EE2: 7, ME1: 6, ME2: 5, AE1: 4, AE2: 3, BE1: 2, BE2: 1 };
  const rows = subjectRows.map(subject => {
    const values = markRows.filter(row => row.subjectId === subject.id).map(row => Number(row.score ?? row.average)).filter(Number.isFinite);
    const mean = values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
    const level = mean == null ? null : cbcLevel(mean);
    const previousValues = previousMarks.filter(row => row.subjectId === subject.id).map(row => Number(row.score ?? row.average)).filter(Number.isFinite);
    const previousMean = previousValues.length ? previousValues.reduce((sum, value) => sum + value, 0) / previousValues.length : null;
    const previousLevel = previousMean == null ? null : cbcLevel(previousMean);
    const counts = Object.fromEntries(Object.keys(points).map(code => [code, 0]));
    for (const row of markRows.filter(item => item.subjectId === subject.id)) { const code = row.cbcLevel ?? (row.score == null ? null : cbcLevel(Number(row.score))); if (code && code in counts) counts[code] += 1; }
    const avgPoints = level ? points[level] : null;
    const prevPoints = previousLevel ? points[previousLevel] : null;
    return { subject: subject.name, code: subject.code, teacherNames: teacherBySubject.get(subject.id) ?? [], ...counts, entry: values.length, x: null, y: null, avgMarks: mean == null ? null : Math.round(mean * 1000) / 1000, avgPoints, pos: null, level, prevPoints, dev: avgPoints == null || prevPoints == null ? null : Math.round((avgPoints - prevPoints) * 100) / 100 };
  });
  const overall = Object.fromEntries(Object.keys(points).map(code => [code, rows.reduce((sum, row) => sum + Number(row[code as keyof typeof row] ?? 0), 0)]));
  return { schoolName: school?.schoolName ?? "School", logoPath: school?.logoPath ?? null, grade: gradeRow, academicYear: input.academicYear, term: input.term, assessmentType: input.assessmentType, examName: input.assessmentType === "mid_term" ? "MIDTERM" : "ENDTERM", candidates: roster.length, rows, overall, streamTeacherSummary: [{ stream: gradeRow.stream ?? "", teachers: Array.from(new Set(allocationRows.map(row => row.staff?.displayName ?? `User ${row.allocation.teacherUserId}`))), entry: roster.length, avgMarks: rows.length ? rows.reduce((sum, row) => sum + (row.avgMarks ?? 0), 0) / rows.filter(row => row.avgMarks != null).length || null : null, avgPoints: rows.length ? rows.reduce((sum, row) => sum + (row.avgPoints ?? 0), 0) / rows.filter(row => row.avgPoints != null).length || null : null }] };
}

export async function getAssessmentReportCard(input: { learnerId: number; academicYear: number; term: string; assessmentType: AssessmentType; includeFees?: boolean }, userId: number) {
  const db = await requireDb();
  const schoolId = await actorSchoolId(userId);
  const learnerRow = (await db.select({ learner: learners, grade: grades }).from(learners)
    .leftJoin(grades, eq(grades.id, learners.gradeId)).where(and(eq(learners.id, input.learnerId), eq(learners.schoolId, schoolId))).limit(1))[0];
  if (!learnerRow) throw new Error("LEARNER_NOT_FOUND");
  const access = await actorAccess(userId);
  const canViewWholeClass = access.isAdmin || learnerRow.grade?.classTeacherUserId === userId;
  const allocationFilters = [
    eq(teacherAllocations.schoolId, schoolId),
    eq(teacherAllocations.gradeId, learnerRow.learner.gradeId),
    eq(teacherAllocations.academicYear, input.academicYear),
    eq(teacherAllocations.term, input.term),
    eq(teacherAllocations.status, "active"),
  ];
  if (!canViewWholeClass) allocationFilters.push(eq(teacherAllocations.teacherUserId, userId));
  const allocations = await db.select({ allocation: teacherAllocations, subject: subjects, staff: staffProfiles })
    .from(teacherAllocations).innerJoin(subjects, eq(subjects.id, teacherAllocations.subjectId))
    .leftJoin(staffProfiles, eq(staffProfiles.userId, teacherAllocations.teacherUserId))
    .where(and(...allocationFilters)).orderBy(subjects.name);
  const periodAssessments = await db.select().from(assessments).where(and(
    eq(assessments.schoolId, schoolId),
    eq(assessments.gradeId, learnerRow.learner.gradeId),
    eq(assessments.academicYear, input.academicYear),
    eq(assessments.term, input.term),
    eq(assessments.assessmentType, input.assessmentType),
  ));
  // Prefer finalized assessments, but do not blank a report card while marks
  // are still in the normal teacher-entry/review workflow. If no finalized
  // subject exists for this period, use the saved period assessment rows so
  // the report card reflects the marks already entered by subject teachers.
  const finalizedAssessments = periodAssessments.filter(row => row.status === "approved" || row.status === "locked");
  const sourceAssessments = finalizedAssessments.length ? finalizedAssessments : periodAssessments;
  const ids = sourceAssessments.map(row => row.id);
  const saved = ids.length
    ? await db.select().from(marks).where(and(eq(marks.schoolId, schoolId), eq(marks.learnerId, input.learnerId), inArray(marks.assessmentId, ids)))
    : [];
  const savedBySubject = new Map(saved.map(row => [row.subjectId, row]));
  const scopedSubjects = allocations;
  if (!scopedSubjects.length) throw new Error(canViewWholeClass ? "REPORT_CLASS_HAS_NO_ACTIVE_ALLOCATIONS" : "REPORT_SCOPE_FORBIDDEN");
  const allocationBySubject = new Map(allocations.map(row => [row.subject.id, row]));
  const marksheet = Array.from(new Map(scopedSubjects.map(row => [row.subject.id, row])).values()).map(row => {
    const assessment = periodAssessments.find(item => item.subjectId === row.subject.id);
    const finalizedAssessment = finalizedAssessments.find(item => item.subjectId === row.subject.id);
    const sourceAssessment = sourceAssessments.find(item => item.subjectId === row.subject.id);
    const mark = savedBySubject.get(row.subject.id);
    const assignment = allocationBySubject.get(row.subject.id);
    return {
      subject: row.subject,
      score: mark?.score == null ? null : Number(mark.score),
      midTerm: mark?.midTerm == null ? null : Number(mark.midTerm),
      endTerm: mark?.endTerm == null ? null : Number(mark.endTerm),
      average: mark?.average == null ? null : Number(mark.average),
      cbcLevel: mark?.cbcLevel ?? null,
      teacherRemark: mark?.teacherRemark ?? null,
      assessmentStatus: finalizedAssessment?.status ?? (sourceAssessment?.status ?? assessment?.status ?? "missing"),
      teacherName: assignment?.staff?.displayName ?? null,
    };
  });
  const attendanceRows = await db.select().from(attendances).where(eq(attendances.learnerId, input.learnerId));
  const present = attendanceRows.filter(row => row.status === "present" || row.status === "late").length;
  const absent = attendanceRows.filter(row => row.status === "absent").length;
  const classTeacher = learnerRow.grade?.classTeacherUserId
    ? (await db.select().from(staffProfiles).where(eq(staffProfiles.userId, learnerRow.grade.classTeacherUserId)).limit(1))[0]?.displayName ?? null
    : null;
  const existing = (await db.select().from(reportCards).where(and(
    eq(reportCards.schoolId, schoolId),
    eq(reportCards.learnerId, input.learnerId),
    eq(reportCards.academicYear, input.academicYear),
    eq(reportCards.term, input.term),
    eq(reportCards.assessmentType, input.assessmentType),
  )).limit(1))[0];
  if (!existing) {
    // The live preview query and bulk Generate action can request the same
    // learner concurrently. Make row creation idempotent so a unique-key
    // race cannot hide an otherwise valid report card.
    await db.insert(reportCards).values({ ...input, schoolId, status: "draft", generatedByUserId: userId }).onDuplicateKeyUpdate({
      set: { updatedAt: new Date() },
    });
  }
  const report = existing ?? (await db.select().from(reportCards).where(and(
    eq(reportCards.schoolId, schoolId),
    eq(reportCards.learnerId, input.learnerId),
    eq(reportCards.academicYear, input.academicYear),
    eq(reportCards.term, input.term),
    eq(reportCards.assessmentType, input.assessmentType),
  )).limit(1))[0] ?? null;
  const statuses = marksheet.map(row => row.assessmentStatus);
  const assessmentStatus = statuses.includes("missing") ? "incomplete" : statuses.includes("draft") ? "draft" : statuses.includes("submitted") ? "submitted" : statuses.includes("approved") ? "approved" : "locked";
  const levels = marksheet.map(row => row.cbcLevel).filter((level): level is NonNullable<typeof level> => level !== null);
  const overall = levels.length ? (levels.filter(level => level.startsWith("EE")).length >= Math.ceil(levels.length / 2) ? "EE" : levels.filter(level => level.startsWith("ME")).length >= Math.ceil(levels.length / 2) ? "ME" : levels.filter(level => level.startsWith("BE")).length >= Math.ceil(levels.length / 2) ? "BE" : "AE") : null;
  const settings = await getSettings(schoolId);
  // Reuse the Finance module calculation and the authenticated school scope.
  // No fee data is queried when the report-card option is unchecked.
  const finance = input.includeFees ? await getFinanceOverview(input.learnerId, userId) : null;
  return {
    learner: learnerRow.learner,
    grade: learnerRow.grade,
    settings,
    academicYear: input.academicYear,
    term: input.term,
    assessmentType: input.assessmentType,
    marksheet,
    missingCount: marksheet.filter(row => row.score === null).length,
    assessmentStatus,
    overall,
    attendance: { openingDays: attendanceRows.length, present, absent },
    classTeacher,
    report,
    finance: finance?.balances[0] ?? null,
  };
}
