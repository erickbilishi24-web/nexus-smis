import { createHash } from "node:crypto";
import { and, asc, desc, eq, inArray } from "drizzle-orm";
import { getDb } from "./db";
import { actorSchoolId, writeAudit } from "./smis";
import { curriculumCache, curriculumRecords } from "../drizzle/schema";
import { DriveError } from "./drive/errors";
import { getDriveService, missingDriveSettings } from "./drive/runtime";
import { driveLearningAreaFor, normalizeSubject } from "./curriculum-cache";
import { parseCurriculumDesign, type CurriculumRecord } from "../shared/curriculum-parser";
import { validateCurriculumText } from "../shared/curriculum-source";

export type RecordStatus = "needs_review" | "approved" | "rejected";
export type StoredCurriculumRecord = CurriculumRecord & { id: number; status: RecordStatus; sourceName: string; sourceKind: "drive" | "upload" };
export type CurriculumRecordsResult = {
  records: StoredCurriculumRecord[];
  source: "saved" | "drive" | "upload" | "none";
  sourceName: string;
  message: string;
};

type Row = typeof curriculumRecords.$inferSelect;
type Origin = { kind: "drive" | "upload"; name: string; documentId: number | null; revisionId: number | null };

const asList = (value: string): string[] => {
  try { const parsed = JSON.parse(value); return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === "string") : []; } catch { return []; }
};

const hashOf = (record: CurriculumRecord) => createHash("sha256").update(JSON.stringify([record.outcomes, record.experiences, record.inquiryQuestions, record.lessons])).digest("hex");

const fromRow = (row: Row): StoredCurriculumRecord => ({
  id: row.id,
  status: row.status,
  sourceName: row.sourceName,
  sourceKind: row.sourceKind,
  strandNumber: row.strandNumber,
  strand: row.strand,
  subStrandCode: row.subStrandCode,
  codeFromSource: row.codeFromSource === 1,
  subStrand: row.subStrand,
  lessons: row.lessons,
  outcomes: asList(row.outcomes),
  experiences: asList(row.experiences),
  inquiryQuestions: asList(row.inquiryQuestions),
  coreCompetencies: asList(row.coreCompetencies),
  values: asList(row.valuesList),
  pcis: asList(row.pcis),
  linkToOtherSubjects: row.linkToOtherSubjects,
  pageFrom: row.pageFrom,
  pageTo: row.pageTo,
  warnings: asList(row.warnings),
});

/** Design order: by strand, then by position in the design (the id order the records were saved in). */
const inDesignOrder = (rows: Row[]) => [...rows].sort((a, b) => a.strandNumber - b.strandNumber || a.id - b.id);

async function savedRows(schoolId: number, grade: string, subject: string) {
  const db = await getDb();
  if (!db) return [];
  const rows = await db.select().from(curriculumRecords).where(and(eq(curriculumRecords.schoolId, schoolId), eq(curriculumRecords.grade, grade))).orderBy(asc(curriculumRecords.id));
  return rows.filter(row => normalizeSubject(row.learningArea) === normalizeSubject(subject));
}

/**
 * Replaces the records that came from one source with a fresh reading of it. A record whose outcomes, experiences and
 * questions did not change keeps its review status, so approving a record is not undone by re-reading the same design.
 */
async function saveRecords(schoolId: number, grade: string, subject: string, origin: Origin, parsed: CurriculumRecord[]) {
  const db = await getDb();
  if (!db) throw new Error("DATABASE_UNAVAILABLE");
  const area = driveLearningAreaFor(subject);
  await db.transaction(async tx => {
    const existing = (await tx.select().from(curriculumRecords).where(and(eq(curriculumRecords.schoolId, schoolId), eq(curriculumRecords.grade, grade)))).filter(row => normalizeSubject(row.learningArea) === normalizeSubject(subject) && row.sourceKind === origin.kind);
    const kept = new Map(existing.map(row => [`${row.subStrandCode}:${row.contentHash}`, row]));
    if (existing.length) await tx.delete(curriculumRecords).where(inArray(curriculumRecords.id, existing.map(row => row.id)));
    for (const record of parsed) {
      const hash = hashOf(record);
      const previous = kept.get(`${record.subStrandCode}:${hash}`);
      await tx.insert(curriculumRecords).values({
        schoolId, grade, learningArea: area,
        strandNumber: record.strandNumber, strand: record.strand.slice(0, 200), subStrandCode: record.subStrandCode.slice(0, 20), codeFromSource: record.codeFromSource ? 1 : 0, subStrand: record.subStrand.slice(0, 255), lessons: record.lessons,
        outcomes: JSON.stringify(record.outcomes), experiences: JSON.stringify(record.experiences), inquiryQuestions: JSON.stringify(record.inquiryQuestions), coreCompetencies: JSON.stringify(record.coreCompetencies), valuesList: JSON.stringify(record.values), pcis: JSON.stringify(record.pcis),
        linkToOtherSubjects: record.linkToOtherSubjects, warnings: JSON.stringify(record.warnings), contentHash: hash,
        sourceName: origin.name.slice(0, 255), sourceKind: origin.kind, sourceDriveDocumentId: origin.documentId, sourceRevisionId: origin.revisionId, pageFrom: record.pageFrom, pageTo: record.pageTo,
        status: previous?.status ?? "needs_review", reviewedByUserId: previous?.reviewedByUserId ?? null, reviewedAt: previous?.reviewedAt ?? null,
      });
    }
  });
}

type DriveReading = { origin: Origin; text: string } | { origin: null; reason: string };

/** Reads the indexed Drive document for this grade and learning area. Nothing is read from Google here; the pages are already in NEXUS. */
async function readIndexedDriveDocument(userId: number, schoolId: number, grade: string, subject: string): Promise<DriveReading> {
  if (missingDriveSettings().length) return { origin: null, reason: "Google Drive is not set up for NEXUS." };
  try {
    const service = getDriveService();
    const found = await service.retrieve({ userId, schoolId }, { grade, learningArea: driveLearningAreaFor(subject) });
    if (!found.found || !found.documents.length) return { origin: null, reason: found.message };
    const document = found.documents[0];
    const full = await service.readAllPages({ userId, schoolId }, document.id);
    if (!full.pages.length) return { origin: null, reason: `The Drive document ${document.name} has no readable pages yet.` };
    return { origin: { kind: "drive", name: document.name, documentId: document.id, revisionId: document.revisionId }, text: full.pages.map(page => page.content).join("\n") };
  } catch (error) {
    if (!(error instanceof DriveError)) console.warn("[Curriculum records] Drive reading failed; trying uploaded curriculum.", error);
    return { origin: null, reason: "Google Drive could not be read just now." };
  }
}

async function readUploadedCurriculum(schoolId: number, grade: string, subject: string): Promise<{ origin: Origin; text: string } | null> {
  const db = await getDb();
  if (!db) return null;
  const candidates = await db.select().from(curriculumCache).where(and(eq(curriculumCache.schoolId, schoolId), eq(curriculumCache.grade, grade))).orderBy(desc(curriculumCache.createdAt)).limit(100);
  const rows = candidates.filter(row => normalizeSubject(row.learningArea ?? "") === normalizeSubject(subject) && validateCurriculumText(row.contentText).ok);
  if (!rows.length) return null;
  return { origin: { kind: "upload", name: rows[0].sourceDocument, documentId: null, revisionId: null }, text: rows[0].contentText };
}

/**
 * Returns the structured records for a grade and learning area, building and saving them first when needed.
 * Order: saved records that are still current, then the indexed Drive document, then an uploaded curriculum design.
 * A source that cannot be parsed in the supported layout produces no records and says why; nothing is guessed.
 */
export async function ensureCurriculumRecords(userId: number, grade: string, subject: string): Promise<CurriculumRecordsResult> {
  const schoolId = await actorSchoolId(userId);
  const saved = await savedRows(schoolId, grade, subject);
  const usable = (rows: Row[]) => inDesignOrder(rows.filter(row => row.status !== "rejected")).map(fromRow);

  const drive = await readIndexedDriveDocument(userId, schoolId, grade, subject);
  const fromDrive = saved.filter(row => row.sourceKind === "drive");
  let driveProblem = "";
  if (drive.origin) {
    const current = fromDrive.length > 0 && fromDrive.every(row => row.sourceDriveDocumentId === drive.origin.documentId && row.sourceRevisionId === drive.origin.revisionId);
    if (current) return { records: usable(fromDrive), source: "saved", sourceName: drive.origin.name, message: "" };
    const check = validateCurriculumText(drive.text);
    if (check.ok) {
      const parsed = parseCurriculumDesign(drive.text);
      if (parsed.records.length) {
        await saveRecords(schoolId, grade, subject, drive.origin, parsed.records);
        await writeAudit(userId, "ai.curriculum_records_import", "curriculum_records", null, { grade, subject, source: drive.origin.name, records: parsed.records.length });
        return { records: usable(await savedRows(schoolId, grade, subject)).filter(record => record.sourceKind === "drive"), source: "drive", sourceName: drive.origin.name, message: `Read ${parsed.records.length} sub-strands from ${drive.origin.name}. They are not yet reviewed.` };
      }
      driveProblem = `${drive.origin.name} is not in the supported layout, so no sub-strands could be read from it. ${parsed.warnings.join(" ")}`.trim();
    } else {
      driveProblem = `${drive.origin.name}: ${check.message}`;
    }
  } else {
    driveProblem = drive.reason;
  }

  // Drive could not provide records. Keep using records already saved from Drive, if any, then try an uploaded design.
  if (fromDrive.length) return { records: usable(fromDrive), source: "saved", sourceName: fromDrive[0].sourceName, message: `Using saved records. ${driveProblem}` };
  const upload = await readUploadedCurriculum(schoolId, grade, subject);
  if (upload) {
    const fromUpload = saved.filter(row => row.sourceKind === "upload");
    if (fromUpload.length) return { records: usable(fromUpload), source: "saved", sourceName: upload.origin.name, message: "" };
    const parsed = parseCurriculumDesign(upload.text);
    if (parsed.records.length) {
      await saveRecords(schoolId, grade, subject, upload.origin, parsed.records);
      await writeAudit(userId, "ai.curriculum_records_import", "curriculum_records", null, { grade, subject, source: upload.origin.name, records: parsed.records.length });
      return { records: usable(await savedRows(schoolId, grade, subject)).filter(record => record.sourceKind === "upload"), source: "upload", sourceName: upload.origin.name, message: `Read ${parsed.records.length} sub-strands from the uploaded ${upload.origin.name}. They are not yet reviewed.` };
    }
    return { records: [], source: "none", sourceName: upload.origin.name, message: `${driveProblem} The uploaded ${upload.origin.name} is not in the supported layout. ${parsed.warnings.join(" ")}`.trim() };
  }
  return { records: [], source: "none", sourceName: "", message: `${driveProblem} Add the ${grade} ${subject} curriculum design to the connected Google Drive folder, or upload it, then try again.`.trim() };
}

export async function setCurriculumRecordStatus(userId: number, id: number, status: RecordStatus) {
  const schoolId = await actorSchoolId(userId);
  const db = await getDb();
  if (!db) throw new Error("DATABASE_UNAVAILABLE");
  const row = (await db.select().from(curriculumRecords).where(and(eq(curriculumRecords.id, id), eq(curriculumRecords.schoolId, schoolId))).limit(1))[0];
  if (!row) throw new Error("CURRICULUM_RECORD_NOT_FOUND");
  await db.update(curriculumRecords).set({ status, reviewedByUserId: userId, reviewedAt: new Date() }).where(eq(curriculumRecords.id, id));
  await writeAudit(userId, "ai.curriculum_record_review", "curriculum_records", id, { status, subStrand: `${row.subStrandCode} ${row.subStrand}` });
  return { ok: true, id, status };
}
