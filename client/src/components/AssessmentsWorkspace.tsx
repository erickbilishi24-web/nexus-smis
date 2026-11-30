import { useEffect, useMemo, useState } from "react";
import { Activity, AlertTriangle, CheckCircle2, Download, Printer, RotateCcw, Save, Send, ShieldCheck, Upload } from "lucide-react";
import { trpc } from "@/lib/trpc";
import { rankMarklistRows } from "@shared/marklist";
import { toast } from "sonner";

import { toUserError } from "@/lib/errorText";
type AssessmentType = "mid_term" | "end_term";
type MarklistType = AssessmentType | "average";
type ViewMode = "entry" | "marklist";
type MarklistSortKey = "name" | "admission" | "average";
const assessmentLabel = (type: AssessmentType) => type === "mid_term" ? "Mid-Term" : "End-Term";
const marklistLabel = (type: MarklistType) => type === "average" ? "Average" : assessmentLabel(type);
const scopeKey = (scope: { academicYear: number; term: string; gradeId: number; subjectId: number }) => `${scope.academicYear}:${scope.term}:${scope.gradeId}:${scope.subjectId}`;
const subjectAbbreviation = (name: string, code?: string | null) => {
  const normalized = name.trim().toLowerCase().replace(/\s+/g, " ");
  const known: Record<string, string> = { english: "ENG", kiswahili: "KIS", "integrated science": "INT SCI", "integrated sciences": "INT SCI", "social studies": "SST", "social studies and life skills": "SST", mathematics: "MATH", math: "MATH", "creative arts and sports": "CAS", "creative arts": "CA", agriculture: "AGRI", "religious education": "RE", "christian religious education": "CRE", "islamic religious education": "IRE", "business studies": "BST", "computer studies": "COMP", "life skills": "LIFE", "physical education": "PE", science: "SCI" };
  if (known[normalized]) return known[normalized];
  const compactCode = code?.trim().toUpperCase().replace(/[^A-Z0-9 ]/g, " ").replace(/\s+/g, " ");
  if (compactCode && compactCode.length <= 8) return compactCode;
  return name.trim().split(/\s+/).map(word => word[0]).join("").toUpperCase().slice(0, 6) || "SUBJ";
};
const LEVEL_POINTS: Record<string, number> = { EE1: 8, EE2: 7, ME1: 6, ME2: 5, AE1: 4, AE2: 3, BE1: 2, BE2: 1 };
const levelPoints = (level: string | null) => level ? LEVEL_POINTS[level] ?? null : null;
const levelForScore = (score: number | null) => score === null ? null : score >= 90 ? "EE1" : score >= 75 ? "EE2" : score >= 58 ? "ME1" : score >= 41 ? "ME2" : score >= 31 ? "AE1" : score >= 21 ? "AE2" : score >= 11 ? "BE1" : "BE2";
const formatNumber = (value: number | null, digits = 2) => value === null ? "—" : Number.isInteger(value) ? String(value) : value.toFixed(digits);

export function AssessmentsWorkspace({ canReview = false }: { canReview?: boolean }) {
  const settings = trpc.smis.settings.get.useQuery();
  const activeTerm = trpc.smis.assessments.activeTerm.useQuery();
  const [mode, setMode] = useState<ViewMode>("entry");
  const [selectedApprovalIds, setSelectedApprovalIds] = useState<number[]>([]);
  const reviewAccess = trpc.smis.assessments.reviewAccess.useQuery();
  const mayReview = canReview || reviewAccess.data === true;
  const batchApprovalAccess = trpc.smis.assessments.batchApprovalAccess.useQuery();
  const inactiveTermOverrideAccess = trpc.smis.assessments.inactiveTermOverrideAccess.useQuery();
  const approvalQueue = trpc.smis.assessments.approvalQueue.useQuery();
  const returnHistory = trpc.smis.assessments.returnHistory.useQuery(undefined, { enabled: batchApprovalAccess.data === true });
  const inactiveTermOverrides = trpc.smis.assessments.inactiveTermOverrides.useQuery(undefined, { enabled: inactiveTermOverrideAccess.data === true });
  const creationAccess = trpc.smis.assessments.creationAccess.useQuery();
  const entryAccess = trpc.smis.assessments.entryAccess.useQuery();
  const wholeClassAccess = trpc.smis.assessments.wholeClassAccess.useQuery();
  const catalog = trpc.smis.people.catalog.useQuery(undefined, { enabled: mayReview });
  const [newGrade, setNewGrade] = useState("");
  const [newStream, setNewStream] = useState("");
  const [newSubject, setNewSubject] = useState("");
  const [newSubjectCode, setNewSubjectCode] = useState("");
  const [assessmentType, setAssessmentType] = useState<AssessmentType>("mid_term");
  const [customTitle, setCustomTitle] = useState("");
  const [marklistType, setMarklistType] = useState<MarklistType>("mid_term");
  const [selectedScopeKey, setSelectedScopeKey] = useState("");
  const [assessmentId, setAssessmentId] = useState<number | null>(null);
  const [draftScores, setDraftScores] = useState<Record<number, string>>({});
  const [lastSavedAt, setLastSavedAt] = useState<Date | null>(null);
  const [analysisOpen, setAnalysisOpen] = useState(false);
  const [sortKey, setSortKey] = useState<MarklistSortKey>("name");
  const [sortDirection, setSortDirection] = useState<"asc" | "desc">("asc");
  const [analysisTarget, setAnalysisTarget] = useState("50");
  const [markImporting, setMarkImporting] = useState(false);
  const scopes = trpc.smis.assessments.scopes.useQuery();
  const utils = trpc.useUtils();
  const scope = useMemo(() => scopes.data?.find(row => scopeKey(row) === selectedScopeKey), [scopes.data, selectedScopeKey]);
  const classScopes = useMemo(() => {
    const grouped = new Map<string, { key: string; academicYear: number; term: string; gradeId: number; gradeName: string; gradeStream: string | null; subjectCount: number }>();
    for (const row of scopes.data ?? []) {
      const key = `${row.academicYear}:${row.term}:${row.gradeId}`;
      const current = grouped.get(key);
      if (current) { current.subjectCount += 1; continue; }
      grouped.set(key, { key, academicYear: row.academicYear, term: row.term, gradeId: row.gradeId, gradeName: row.gradeName, gradeStream: row.gradeStream, subjectCount: 1 });
    }
    return Array.from(grouped.values()).sort((a, b) => b.academicYear - a.academicYear || a.gradeName.localeCompare(b.gradeName) || a.term.localeCompare(b.term));
  }, [scopes.data]);
  const [selectedClassScopeKey, setSelectedClassScopeKey] = useState("");
  const classScope = useMemo(() => classScopes.find(row => row.key === selectedClassScopeKey) ?? classScopes[0], [classScopes, selectedClassScopeKey]);
  const entry = trpc.smis.assessments.entries.useQuery({ assessmentId: assessmentId ?? 0 }, { enabled: assessmentId !== null });
  const marklist = trpc.smis.assessments.classMarklist.useQuery({
    academicYear: classScope?.academicYear ?? 2026,
    term: classScope?.term ?? "Term 1",
    assessmentType: marklistType,
    gradeId: classScope?.gradeId ?? 0,
  }, { enabled: mode === "marklist" && Boolean(classScope) });
  const openAssessment = trpc.smis.assessments.open.useMutation({
    onSuccess: async assessment => {
      setAssessmentId(assessment.id);
      await utils.smis.assessments.entries.invalidate();
      toast.success("Assessment roster loaded", { description: `${assessmentLabel(assessmentType)} · ${scope?.term} ${scope?.academicYear}` });
    },
    onError: error => toast.error(toUserError(error)),
  });
  const saveRows = trpc.smis.assessments.saveRows.useMutation({
    onSuccess: async result => {
      setLastSavedAt(new Date());
      toast.success("Marks synchronized successfully", { description: `${result.rowsUpdated} learner rows saved and available to marklists and report cards.` });
      await Promise.all([utils.smis.assessments.entries.invalidate(), utils.smis.assessments.classMarklist.invalidate()]);
    },
    onError: error => toast.error(toUserError(error)),
  });
  const submit = trpc.smis.assessments.submit.useMutation({
    onSuccess: async () => {
      toast.success("Marks submitted for verification");
      await Promise.all([utils.smis.assessments.entries.invalidate(), utils.smis.assessments.classMarklist.invalidate()]);
    },
    onError: error => toast.error(toUserError(error)),
  });
  const review = trpc.smis.assessments.review.useMutation({
    onSuccess: async result => {
      toast.success(result.status === "approved" ? "Assessment approved" : "Assessment returned to the teacher", { description: result.status === "approved" ? "The class-teacher review is complete." : "The teacher can correct the marks and resubmit." });
      await Promise.all([approvalQueue.refetch(), utils.smis.assessments.entries.invalidate(), utils.smis.assessments.classMarklist.invalidate(), utils.smis.assessments.scopes.invalidate()]);
    },
    onError: error => toast.error(toUserError(error)),
  });
  const batchApprove = trpc.smis.assessments.batchApprove.useMutation({
    onSuccess: async result => {
      setSelectedApprovalIds([]);
      toast.success(`${result.approved} assessments approved`, { description: "The selected assessments are now available to approved report-card workflows." });
      await Promise.all([approvalQueue.refetch(), utils.smis.assessments.entries.invalidate(), utils.smis.assessments.classMarklist.invalidate(), utils.smis.assessments.scopes.invalidate()]);
    },
    onError: error => toast.error(toUserError(error)),
  });
  const batchReturn = trpc.smis.assessments.batchReturn.useMutation({
    onSuccess: async result => {
      setSelectedApprovalIds([]);
      toast.success(`${result.returned} assessments returned for correction`, { description: "The shared feedback message is now visible to the responsible teachers." });
      await Promise.all([approvalQueue.refetch(), utils.smis.assessments.entries.invalidate(), utils.smis.assessments.classMarklist.invalidate(), utils.smis.assessments.scopes.invalidate()]);
    },
    onError: error => toast.error(toUserError(error)),
  });
  const finalize = trpc.smis.assessments.setFinalState.useMutation({
    onSuccess: async result => {
      toast.success(`Assessment ${result.status}`);
      await Promise.all([utils.smis.assessments.entries.invalidate(), utils.smis.assessments.classMarklist.invalidate()]);
    },
    onError: error => toast.error(toUserError(error)),
  });
  const correct = trpc.smis.assessments.correctLockedMark.useMutation({
    onSuccess: async () => {
      toast.success("Locked mark corrected and audit recorded");
      await Promise.all([utils.smis.assessments.entries.invalidate(), utils.smis.assessments.classMarklist.invalidate()]);
    },
    onError: error => toast.error(toUserError(error)),
  });
  const createGrade = trpc.smis.settings.createGrade.useMutation({
    onSuccess: async () => {
      toast.success("Class saved"); setNewGrade(""); setNewStream("");
      await Promise.all([utils.smis.people.catalog.invalidate(), utils.smis.assessments.scopes.invalidate()]);
    }, onError: error => toast.error(toUserError(error)),
  });
  const createSubject = trpc.smis.settings.createSubject.useMutation({
    onSuccess: async () => {
      toast.success("Learning area saved"); setNewSubject(""); setNewSubjectCode("");
      await Promise.all([utils.smis.people.catalog.invalidate(), utils.smis.assessments.scopes.invalidate()]);
    }, onError: error => toast.error(toUserError(error)),
  });

  useEffect(() => {
    if (!scopes.data?.length) return;
    if (!selectedScopeKey || !scopes.data.some(row => scopeKey(row) === selectedScopeKey)) {
      setSelectedScopeKey(scopeKey(scopes.data[0]));
      setAssessmentId(null);
    }
  }, [scopes.data, selectedScopeKey]);
  useEffect(() => {
    if (!classScopes.length) return;
    if (!selectedClassScopeKey || !classScopes.some(row => row.key === selectedClassScopeKey)) setSelectedClassScopeKey(classScopes[0].key);
  }, [classScopes, selectedClassScopeKey]);
  useEffect(() => {
    if (!entry.data) return;
    setDraftScores(Object.fromEntries(entry.data.learners.map(row => [row.learnerId, row.score == null ? "" : String(row.score)])));
  }, [entry.data]);
  useEffect(() => {
    setLastSavedAt(null);
  }, [assessmentId]);

  const markRows = entry.data?.learners ?? [];
  const missing = markRows.filter(row => (draftScores[row.learnerId] ?? (row.score == null ? "" : String(row.score))).trim() === "").length;
  const pendingMarks = markRows.filter(row => {
    const draft = (draftScores[row.learnerId] ?? (row.score == null ? "" : String(row.score))).trim();
    const saved = row.score == null ? "" : String(row.score);
    return draft !== saved;
  }).length;
  const isEditable = entry.data?.assessment.status === "draft" || entry.data?.assessment.status === "returned" || entry.data?.assessment.status === "submitted" && canReview;
  const entryIsInactive = Boolean(entry.data && activeTerm.data && (entry.data.assessment.academicYear !== activeTerm.data.academicYear || entry.data.assessment.term !== activeTerm.data.term));

  const selectScope = (value: string) => { setSelectedScopeKey(value); setAssessmentId(null); setDraftScores({}); };
  const openSelected = () => {
    if (!scope) return;
    const inactive = Boolean(activeTerm.data && (scope.academicYear !== activeTerm.data.academicYear || scope.term !== activeTerm.data.term));
    if (inactive && !window.confirm(`The active term is ${activeTerm.data?.term} ${activeTerm.data?.academicYear}. Are you sure you want to enter marks for ${scope.term} ${scope.academicYear}? Only an Administrator, Super Administrator, or Deputy may continue.`)) return;
    openAssessment.mutate({ academicYear: scope.academicYear, term: scope.term, assessmentType, gradeId: scope.gradeId, subjectId: scope.subjectId, customTitle: customTitle.trim() || undefined, allowInactiveTerm: inactive });
  };
  const downloadMarklistTemplate = async () => {
    const XLSX = await import("xlsx");
    const rows = (entry.data?.learners ?? []).map(row => ({
      "Admission No": row.admissionNumber,
      "Assessment Number": row.admissionNumber,
      "Learner Name": row.fullName,
      "Mark": row.score ?? "",
      "Teacher Remark": row.teacherRemark ?? "",
    }));
    const workbook = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(workbook, XLSX.utils.json_to_sheet(rows), "Marks");
    XLSX.writeFile(workbook, `NEXUS-marklist-${scope?.gradeName ?? "class"}-${scope?.subjectName ?? "subject"}.xlsx`);
  };
  const downloadWholeClassTemplate = async () => {
    if (!marklist.data) return;
    const XLSX = await import("xlsx");
    const subjects = marklist.data.subjects;
    const rows = marklist.data.learners.map(learner => Object.fromEntries([
      ["Admission Number", learner.admissionNumber],
      ["Assessment Number", learner.admissionNumber],
      ["Learner Name", learner.fullName],
      ...subjects.map(subject => [subjectAbbreviation(subject.name, subject.code), ""]),
    ]));
    const sheet = XLSX.utils.json_to_sheet(rows);
    sheet["!cols"] = [{ wch: 18 }, { wch: 18 }, { wch: 28 }, ...subjects.map(() => ({ wch: 12 }))];
    const book = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(book, sheet, "Class Marklist");
    XLSX.utils.book_append_sheet(book, XLSX.utils.aoa_to_sheet([
      ["NEXUS marklist upload instructions"],
      ["Required key", "Use Admission Number or Assessment Number. Values must match the existing learner record."],
      ["Marks", "Enter a percentage from 0 to 100. Blank cells remain missing and are not treated as zero."],
      ["Learning areas", `Use the supplied subject columns for ${subjects.map(subject => subjectAbbreviation(subject.name, subject.code)).join(", ")}.`],
      ["Order", "Learners may be in any order; the key identifies the learner."],
      ["Scope", `${marklist.data.grade.name}${marklist.data.grade.stream ? ` ${marklist.data.grade.stream}` : ""} · ${marklist.data.academicYear} · ${marklist.data.term} · ${marklistLabel(marklistType)}`],
    ]), "Instructions");
    XLSX.writeFile(book, `NEXUS-${marklist.data.grade.name}-multi-subject-marklist-template.xlsx`);
  };
  const importWholeClassMarklist = async (file: File) => {
    if (!marklist.data || marklistType === "average") return;
    setMarkImporting(true);
    try {
      const XLSX = await import("xlsx");
      const workbook = XLSX.read(await file.arrayBuffer(), { type: "array" });
      const rows = XLSX.utils.sheet_to_json<Record<string, unknown>>(workbook.Sheets[workbook.SheetNames[0]], { defval: "" });
      const normalize = (value: unknown) => String(value ?? "").trim().toLowerCase().replace(/[^a-z0-9]/g, "");
      const learnersByKey = new Map(marklist.data.learners.flatMap(learner => [[normalize(learner.admissionNumber), learner], [normalize(String(learner.learnerId)), learner]]));
      const subjectsByColumn = new Map<string, typeof marklist.data.subjects[number]>();
      for (const subject of marklist.data.subjects) for (const label of [subject.name, subject.code, subjectAbbreviation(subject.name, subject.code)]) subjectsByColumn.set(normalize(label), subject);
      const rowsBySubject = new Map<number, Array<{ learnerId: number; score: number | null; teacherRemark: string | null }>>();
      let matched = 0; let invalid = 0; let unknown = 0;
      for (const row of rows) {
        const keys = Object.keys(row);
        const keyColumn = keys.find(key => ["admissionnumber", "admissionno", "assessmentnumber", "assessmentno", "assno", "studentid", "studentno"].includes(normalize(key)));
        const learner = keyColumn ? learnersByKey.get(normalize(row[keyColumn])) : undefined;
        if (!learner) { unknown++; continue; }
        matched++;
        for (const [column, subject] of Array.from(subjectsByColumn.entries())) {
          const sourceKey = keys.find(key => normalize(key) === column);
          if (!sourceKey || !subject.assessmentId) continue;
          const raw = String(row[sourceKey] ?? "").trim();
          const score = raw === "" ? null : Number(raw);
          if (score !== null && (!Number.isFinite(score) || score < 0 || score > 100)) { invalid++; continue; }
          const list = rowsBySubject.get(subject.id) ?? [];
          list.push({ learnerId: learner.learnerId, score, teacherRemark: null });
          rowsBySubject.set(subject.id, list);
        }
      }
      const inactive = Boolean(activeTerm.data && (marklist.data.academicYear !== activeTerm.data.academicYear || marklist.data.term !== activeTerm.data.term));
      if (inactive && !window.confirm(`The active term is ${activeTerm.data?.term} ${activeTerm.data?.academicYear}. Are you sure you want to enter marks for ${marklist.data.term} ${marklist.data.academicYear}?`)) return;
      let saved = 0;
      for (const subject of marklist.data.subjects) {
        const rowsForSubject = rowsBySubject.get(subject.id);
        if (!rowsForSubject?.length || !subject.assessmentId) continue;
        const result = await saveRows.mutateAsync({ assessmentId: subject.assessmentId, rows: rowsForSubject, allowInactiveTerm: inactive });
        saved += result.rowsUpdated;
      }
      await marklist.refetch();
      toast.success(`Multi-subject marklist uploaded`, { description: `${saved} mark rows saved for ${matched} keyed learner rows${unknown ? ` · ${unknown} unmatched rows skipped` : ""}${invalid ? ` · ${invalid} invalid scores skipped` : ""}.` });
    } catch {
      toast.error("Could not read or save the class marklist. Use the supplied NEXUS template and keep Admission Number or Assessment Number unchanged.");
    } finally {
      setMarkImporting(false);
    }
  };
  const importMarklist = async (file: File) => {
    if (!entry.data) return;
    setMarkImporting(true);
    try {
      const XLSX = await import("xlsx");
      const workbook = XLSX.read(await file.arrayBuffer(), { type: "array" });
      const sheet = workbook.Sheets[workbook.SheetNames[0]];
      const rows = XLSX.utils.sheet_to_json<Record<string, unknown>>(sheet, { defval: "" });
      const normalize = (value: unknown) => String(value ?? "").trim().toLowerCase().replace(/[^a-z0-9]/g, "");
      const byAdmission = new Map(entry.data.learners.map(row => [normalize(row.admissionNumber), row]));
      const next = { ...draftScores };
      let matched = 0;
      let invalid = 0;
      for (const row of rows) {
        const keys = Object.keys(row);
        const admissionKey = keys.find(key => ["admissionno", "admissionnumber", "assno", "studentid", "studentno"].includes(normalize(key)));
        const markKey = keys.find(key => ["mark", "score", "marks", "score100"].includes(normalize(key)));
        const learner = admissionKey ? byAdmission.get(normalize(row[admissionKey])) : undefined;
        if (!learner || !markKey) continue;
        const raw = String(row[markKey] ?? "").trim();
        if (raw === "") { next[learner.learnerId] = ""; matched++; continue; }
        const score = Number(raw);
        if (!Number.isFinite(score) || score < 0 || score > 100) { invalid++; continue; }
        next[learner.learnerId] = String(score); matched++;
      }
      setDraftScores(next);
      toast.success(`Marklist matched ${matched} learner${matched === 1 ? "" : "s"}`, { description: invalid ? `${invalid} invalid score${invalid === 1 ? "" : "s"} were skipped.` : "Order and alphabetic arrangement do not matter; admission number was used as the reference." });
    } catch {
      toast.error("Could not read the Excel marklist. Use the NEXUS template or include Admission No and Mark columns.");
    } finally {
      setMarkImporting(false);
    }
  };

  const persistRows = () => {
    if (!entry.data) return;
    const inactive = Boolean(activeTerm.data && (entry.data.assessment.academicYear !== activeTerm.data.academicYear || entry.data.assessment.term !== activeTerm.data.term));
    if (inactive && !window.confirm(`The active term is ${activeTerm.data?.term} ${activeTerm.data?.academicYear}. Are you sure you want to enter marks for ${entry.data.assessment.term} ${entry.data.assessment.academicYear}?`)) return;
    const rows = entry.data.learners.map(row => {
      const raw = (draftScores[row.learnerId] ?? (row.score == null ? "" : String(row.score))).trim();
      const score = raw === "" ? null : Number(raw);
      if (score !== null && (!Number.isFinite(score) || score < 0 || score > 100)) throw new Error(`Invalid mark for ${row.fullName}; enter 0–100 or leave blank.`);
      return { learnerId: row.learnerId, score, teacherRemark: row.teacherRemark || null };
    });
    saveRows.mutate({ assessmentId: entry.data.assessment.id, rows, allowInactiveTerm: inactive });
  };
  const exportExcel = async () => {
    if (!marklist.data || !tableRows) return;
    const XLSX = await import("xlsx");
    const data = marklist.data;
    const headings = ["S.No.", "ASS NO", "STUDENT NAME", "STREAM", "STREAM POS", "OVERALL POS", "PRV STR POS", "PRV OVR POS", ...data.subjects.map(subject => subjectAbbreviation(subject.name, subject.code)), "SUB. ENTRY", "TOTAL MARKS", "AVG MARKS", "TOTAL POINTS", "AVG POINTS", "LEVEL"];
    const rows = tableRows.map(({ learner, position, totalPoints, averagePoints, level }, index) => [index + 1, learner.admissionNumber, learner.fullName, data.grade.stream || "—", sortKey === "average" ? index + 1 : position ?? "", sortKey === "average" ? index + 1 : position ?? "", "—", "—", ...learner.marks.map(mark => mark.score === null ? "X" : `${formatNumber(mark.score)} ${levelForScore(mark.score)}`), learner.enteredCount, learner.total ?? "—", learner.average ?? "—", totalPoints, averagePoints ?? "—", level ?? "—"]);
    const summaryMarks = Array(14 + data.subjects.length).fill("");
    const summaryPoints = Array(14 + data.subjects.length).fill("");
    summaryMarks[0] = "SUBJECT AVG. MARKS";
    summaryPoints[0] = "SUBJECT AVG. POINTS";
    subjectSummary.forEach((item, index) => { summaryMarks[9 + index] = item.averageMark ?? "—"; summaryPoints[9 + index] = item.averagePoints ?? "—"; });
    summaryMarks[9 + data.subjects.length] = "CLASS AVG";
    summaryMarks[10 + data.subjects.length] = averageClassMark ?? "—";
    summaryPoints[9 + data.subjects.length] = "CLASS AVG";
    summaryPoints[10 + data.subjects.length] = averageClassPoints ?? "—";
    const sheet = XLSX.utils.aoa_to_sheet([headings, ...rows, [], summaryMarks, summaryPoints]);
    sheet["!cols"] = headings.map((_, index) => {
      if (index === 0) return { wch: 6 };
      if (index === 1) return { wch: 13 };
      if (index === 2) return { wch: 27 };
      if (index === 6 || index === 7) return { wch: 3 };
      const subjectIndex = index - 8;
      if (subjectIndex >= 0 && subjectIndex < data.subjects.length) return { wch: subjectSummary[subjectIndex]?.averageMark === null ? 3 : 10 };
      return { wch: 9 };
    });
    const book = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(book, sheet, `${marklistLabel(marklistType)} Marklist`);
    XLSX.writeFile(book, `NEXUS-${data.grade.name}-${data.academicYear}-${marklistType}.xlsx`);
  };
  const correctLocked = (assessmentId: number, learnerId: number, fullName: string, current: number | null) => {
    const proposed = window.prompt(`Correct mark for ${fullName} (current: ${current ?? "missing"}; 0–100):`, current == null ? "" : String(current));
    if (proposed === null) return;
    const score = Number(proposed);
    if (!Number.isFinite(score) || score < 0 || score > 100) { toast.error("Mark must be between 0 and 100"); return; }
    const reason = window.prompt("Enter the reason for this post-lock correction (minimum 10 characters):");
    if (reason === null) return;
    correct.mutate({ assessmentId, learnerId, score, reason });
  };
  const printRows = useMemo(() => {
    if (!marklist.data) return null;
    return rankMarklistRows(marklist.data.learners).map(({ position, ...learner }) => {
      const totalPoints = learner.marks.reduce((sum, mark) => sum + (levelPoints(mark.score === null ? null : levelForScore(mark.score)) ?? 0), 0);
      return { learner, position, totalPoints, averagePoints: learner.enteredCount ? Math.round((totalPoints / learner.enteredCount) * 100) / 100 : null, level: levelForScore(learner.average) };
    });
  }, [marklist.data]);
  const tableRows = useMemo(() => {
    if (!printRows) return null;
    const direction = sortDirection === "asc" ? 1 : -1;
    return [...printRows].sort((a, b) => {
      const left = sortKey === "average" ? (a.learner.average ?? -1) : sortKey === "admission" ? a.learner.admissionNumber : a.learner.fullName;
      const right = sortKey === "average" ? (b.learner.average ?? -1) : sortKey === "admission" ? b.learner.admissionNumber : b.learner.fullName;
      if (typeof left === "number" && typeof right === "number") return (left - right) * direction || a.learner.fullName.localeCompare(b.learner.fullName);
      return String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: "base" }) * direction;
    });
  }, [printRows, sortDirection, sortKey]);
  const toggleSort = (key: MarklistSortKey) => {
    if (sortKey === key) setSortDirection(current => current === "asc" ? "desc" : "asc");
    else { setSortKey(key); setSortDirection(key === "average" ? "desc" : "asc"); }
  };
  const sortArrow = (key: MarklistSortKey) => sortKey === key ? (sortDirection === "asc" ? " ↑" : " ↓") : " ↕";
  const subjectSummary = useMemo(() => marklist.data?.subjects.map((subject, index) => {
    const scores = marklist.data!.learners.map(learner => learner.marks[index]?.score).filter((score): score is number => score !== undefined && score !== null);
    const points = marklist.data!.learners.map(learner => levelPoints(learner.marks[index]?.score == null ? null : levelForScore(learner.marks[index]!.score))).filter((point): point is number => point !== null);
    return {
      subject,
      averageMark: scores.length ? Math.round((scores.reduce((sum, score) => sum + score, 0) / scores.length) * 100) / 100 : null,
      averagePoints: points.length ? Math.round((points.reduce((sum, point) => sum + point, 0) / points.length) * 100) / 100 : null,
    };
  }) ?? [], [marklist.data]);
  const classAverages = printRows?.map(row => row.learner.average).filter((score): score is number => score !== null) ?? [];
  const averageClassMark = classAverages.length ? classAverages.reduce((sum, score) => sum + score, 0) / classAverages.length : null;
  const classPointAverages = printRows?.map(row => row.averagePoints).filter((point): point is number => point !== null) ?? [];
  const averageClassPoints = classPointAverages.length ? classPointAverages.reduce((sum, point) => sum + point, 0) / classPointAverages.length : null;
  const analysis = useMemo(() => {
    if (!marklist.data || !printRows) return null;
    const target = Math.max(0, Math.min(100, Number(analysisTarget) || 0));
    const complete = printRows.filter(row => row.learner.missingCount === 0 && row.learner.enteredCount > 0);
    const incomplete = printRows.length - complete.length;
    const categories = Object.fromEntries(["BE", "AE", "ME", "EE"].map(prefix => [prefix, printRows.reduce((count, row) => count + (row.learner.marks.some(mark => (levelForScore(mark.score)?.startsWith(prefix) ?? false)) ? 1 : 0), 0)]));
    const subjects = subjectSummary.map(item => {
      const scores = marklist.data!.learners.map(learner => learner.marks.find(mark => mark.subjectId === item.subject.id)?.score).filter((score): score is number => score !== null && score !== undefined);
      const below = scores.filter(score => score < target).length;
      return { ...item, highest: scores.length ? Math.max(...scores) : null, lowest: scores.length ? Math.min(...scores) : null, entered: scores.length, below, belowPercent: scores.length ? Math.round((below / scores.length) * 100) : 0 };
    }).sort((a, b) => (b.averageMark ?? -1) - (a.averageMark ?? -1));
    return { target, complete: complete.length, incomplete, assessed: printRows.length, mean: averageClassMark, categories, subjects, support: complete.filter(row => (row.learner.average ?? 0) < target).slice(0, 8), enrichment: complete.filter(row => (row.learner.average ?? 0) >= 75).slice(0, 8) };
  }, [analysisTarget, averageClassMark, marklist.data, printRows, subjectSummary]);
  const submittedApprovalRows = approvalQueue.data?.filter(row => row.assessment.status === "submitted") ?? [];
  const allSubmittedSelected = submittedApprovalRows.length > 0 && submittedApprovalRows.every(row => selectedApprovalIds.includes(row.assessment.id));

  return <div className="assessment-workspace page-enter space-y-5">
    <header className="flex flex-col gap-4 border-b border-[#dfdbd1] pb-5 lg:flex-row lg:items-end lg:justify-between">
      <div><p className="eyebrow">Assessments · single source of truth</p><h1 className="mt-1 font-editorial text-3xl text-[#193d32]">Mark entry & class marklist</h1><p className="mt-2 max-w-3xl text-sm leading-6 text-[#69796f]">Marks are linked to year, term, assessment type, class, subject and allocated teacher. Report cards read directly from these records.</p></div>
      <div className="flex flex-wrap gap-2"><button type="button" className={`quiet-button ${mode === "entry" ? "bg-[#e7f0e7] text-[#1d6a57]" : ""}`} onClick={() => setMode("entry")}>Teacher entry</button>{wholeClassAccess.data === true && <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-[#d8ded7] bg-[#fffefa] px-3 py-2 text-xs font-bold text-[#28483f]"><input type="checkbox" checked={mode === "marklist"} onChange={event => setMode(event.target.checked ? "marklist" : "entry")} />Whole Class Marklist (All Subjects)</label>}</div>
    </header>
    <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 border-[#1d6a57] bg-[#e7f5eb] px-4 py-3 shadow-sm"><div className="flex items-center gap-3"><span className="inline-flex h-9 w-9 items-center justify-center rounded-full bg-[#1d6a57] text-white"><CheckCircle2 size={18} /></span><div><p className="text-[.68rem] font-extrabold uppercase tracking-[.12em] text-[#1d6a57]">Active Term</p><p className="text-lg font-black text-[#193d32]">{activeTerm.data ? `${activeTerm.data.term} ${activeTerm.data.academicYear}` : "Loading active term…"}</p></div></div><p className="max-w-xl text-xs font-semibold text-[#315c4c]">Teachers may enter and save marks only for this term. Past-term corrections require an authorized administrator confirmation.</p></section>
    {(approvalQueue.data?.length ?? 0) > 0 && <section className="soft-card overflow-hidden rounded-xl border border-[#d8ded7] bg-[#fffefa]">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e7e2d7] bg-[#edf2ed] p-4"><div><p className="eyebrow"><CheckCircle2 size={13} /> Approval workflow</p><h2 className="mt-1 text-lg font-bold text-[#28483f]">Submitted assessments</h2><p className="mt-1 text-xs text-[#718077]">Class teachers review submitted subject marks before they are used as approved results.</p></div><div className="flex flex-wrap items-center gap-2"><span className="rounded-full bg-white px-3 py-1 text-xs font-bold text-[#1d6a57]">{submittedApprovalRows.length} awaiting review</span>{batchApprovalAccess.data === true && submittedApprovalRows.length > 0 && <><label className="inline-flex items-center gap-2 rounded-lg border border-[#d8ded7] bg-white px-3 py-2 text-xs font-bold text-[#28483f]"><input type="checkbox" checked={allSubmittedSelected} onChange={event => setSelectedApprovalIds(event.target.checked ? submittedApprovalRows.map(row => row.assessment.id) : [])} />Select all</label><button type="button" className="action-button" disabled={!selectedApprovalIds.length || batchApprove.isPending} onClick={() => batchApprove.mutate({ assessmentIds: selectedApprovalIds })}><CheckCircle2 size={14} />{batchApprove.isPending ? "Approving…" : `Approve selected${selectedApprovalIds.length ? ` (${selectedApprovalIds.length})` : ""}`}</button><button type="button" className="quiet-button" disabled={!selectedApprovalIds.length || batchReturn.isPending} onClick={() => { const reason = window.prompt("Enter shared feedback for the selected assessments (at least 10 characters):"); if (reason !== null) batchReturn.mutate({ assessmentIds: selectedApprovalIds, reason }); }}>{batchReturn.isPending ? "Returning…" : "Return selected"}</button></>}</div></div>
      <div className="divide-y divide-[#eee9df]">{approvalQueue.data?.map(row => <div key={row.assessment.id} className="flex flex-col gap-3 p-4 lg:flex-row lg:items-center lg:justify-between"><div className="flex min-w-0 items-start gap-3">{batchApprovalAccess.data === true && row.assessment.status === "submitted" && <input aria-label={`Select ${row.grade.name} ${row.subject.name} assessment`} type="checkbox" checked={selectedApprovalIds.includes(row.assessment.id)} onChange={event => setSelectedApprovalIds(current => event.target.checked ? Array.from(new Set([...current, row.assessment.id])) : current.filter(id => id !== row.assessment.id))} className="mt-1 h-4 w-4" />}<div><p className="text-sm font-bold text-[#28483f]">{row.grade.name}{row.grade.stream ? ` ${row.grade.stream}` : ""} · {row.subject.name}</p><p className="mt-1 text-xs text-[#718077]">{row.assessment.term} {row.assessment.academicYear} · {row.assessment.assessmentType === "mid_term" ? ((settings.data?.assessmentCategories as string[] | undefined)?.[0] ?? "Mid-Term") : ((settings.data?.assessmentCategories as string[] | undefined)?.[1] ?? "End-Term")} · Teacher: {row.teacherName}</p><p className="mt-1 text-xs font-semibold text-[#53675d]">{row.entered} entered · {row.missing} missing · <span className="capitalize">{row.assessment.status}</span>{row.assessment.status === "returned" && row.assessment.returnReason ? ` · ${row.assessment.returnReason}` : ""}</p></div></div>{row.assessment.status === "submitted" && <div className="flex flex-wrap gap-2"><button type="button" className="action-button" disabled={review.isPending || row.missing > 0} onClick={() => review.mutate({ assessmentId: row.assessment.id, action: "approve" })}><CheckCircle2 size={14} />Approve</button><button type="button" className="quiet-button" disabled={review.isPending} onClick={() => { const reason = window.prompt("Explain what the teacher must correct (at least 10 characters):"); if (reason !== null) review.mutate({ assessmentId: row.assessment.id, action: "return", reason }); }}><RotateCcw size={14} />Return for correction</button></div>}</div>)}</div>
    </section>}
    {batchApprovalAccess.data === true && <section className="soft-card overflow-hidden rounded-xl border border-[#d8ded7] bg-[#fffefa]"><div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e7e2d7] bg-[#fbf5e5] p-4"><div><p className="eyebrow"><RotateCcw size={13} /> Assessment history</p><h2 className="mt-1 text-lg font-bold text-[#28483f]">Return history</h2><p className="mt-1 text-xs text-[#718077]">A permanent record of returned assessments, shared feedback, and the administrator responsible.</p></div><span className="rounded-full bg-white px-3 py-1 text-xs font-bold text-[#76591d]">{returnHistory.data?.length ?? 0} returned</span></div>{returnHistory.isLoading ? <p className="p-4 text-sm text-[#718077]">Loading return history…</p> : returnHistory.data?.length ? <div className="overflow-x-auto"><table className="w-full min-w-[900px] text-left text-xs"><thead className="bg-[#fffaf0] uppercase tracking-wider text-[#76591d]"><tr><th className="p-3">Returned</th><th className="p-3">Class & subject</th><th className="p-3">Teacher</th><th className="p-3">Administrator</th><th className="p-3">Shared feedback</th></tr></thead><tbody>{returnHistory.data.map(row => <tr key={row.id} className="border-t border-[#eee9df] align-top"><td className="whitespace-nowrap p-3 text-[#718077]">{new Date(row.returnedAt).toLocaleString()}</td><td className="p-3 font-semibold text-[#28483f]">{row.grade.name}{row.grade.stream ? ` ${row.grade.stream}` : ""}<span className="block font-normal text-[#718077]">{row.subject.name} · {row.term} {row.academicYear}</span></td><td className="p-3 text-[#53675d]">{row.teacherName}</td><td className="p-3 font-semibold text-[#53675d]">{row.administrator}</td><td className="max-w-[28rem] whitespace-normal p-3 leading-5 text-[#53675d]">{row.feedback}</td></tr>)}</tbody></table></div> : <p className="p-4 text-sm text-[#718077]">No assessment returns have been recorded.</p>}</section>}
    {inactiveTermOverrideAccess.data === true && <section className="soft-card overflow-hidden rounded-xl border border-[#d8ded7] bg-[#fffefa]"><div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e7e2d7] bg-[#fff2ef] p-4"><div><p className="eyebrow"><ShieldCheck size={13} /> Sensitive mark changes</p><h2 className="mt-1 text-lg font-bold text-[#28483f]">Inactive-term override history</h2><p className="mt-1 text-xs text-[#718077]">Authorized administrators who confirmed and saved marks for a term other than the school’s active term.</p></div><span className="rounded-full bg-white px-3 py-1 text-xs font-bold text-[#9c4038]">{inactiveTermOverrides.data?.length ?? 0} overrides</span></div>{inactiveTermOverrides.isLoading ? <p className="p-4 text-sm text-[#718077]">Loading override history…</p> : inactiveTermOverrides.data?.length ? <div className="overflow-x-auto"><table className="w-full min-w-[820px] text-left text-xs"><thead className="bg-[#fff8f6] uppercase tracking-wider text-[#9c4038]"><tr><th className="p-3">Changed</th><th className="p-3">Administrator</th><th className="p-3">Role</th><th className="p-3">Entered term</th><th className="p-3">Active term</th><th className="p-3">Rows</th></tr></thead><tbody>{inactiveTermOverrides.data.map(row => <tr key={row.id} className="border-t border-[#eee9df]"><td className="whitespace-nowrap p-3 text-[#718077]">{new Date(row.changedAt).toLocaleString()}</td><td className="p-3 font-bold text-[#28483f]">{row.administrator}</td><td className="p-3 capitalize text-[#53675d]">{String(row.role).replaceAll("_", " ")}</td><td className="p-3 font-semibold text-[#9c4038]">{String(row.enteredTerm)} {String(row.enteredAcademicYear)}</td><td className="p-3 text-[#1d6a57]">{String(row.activeTerm)} {String(row.activeAcademicYear)}</td><td className="p-3 text-[#53675d]">{String(row.rowsUpdated ?? "—")}</td></tr>)}</tbody></table></div> : <p className="p-4 text-sm text-[#718077]">No inactive-term overrides have been recorded for this school.</p>}</section>}
    <section className="soft-card grid gap-3 rounded-xl p-4 sm:grid-cols-[1fr_10rem_1.2fr_auto] sm:items-end">
      {mode === "marklist" && <div className="sm:col-span-4 grid gap-3 rounded-lg border border-[#d8ded7] bg-[#f7faf6] p-3 sm:grid-cols-4">
        <label className="text-xs font-bold text-[#53675d]">Grade<select value={String(classScope?.gradeId ?? "")} onChange={event => { const row = classScopes.find(item => String(item.gradeId) === event.target.value); if (row) setSelectedClassScopeKey(row.key); }} className="mt-1 w-full rounded-lg border border-[#d8ded7] bg-white px-3 py-2 text-sm">{Array.from(new Map(classScopes.map(row => [row.gradeId, row])).values()).map(row => <option key={row.gradeId} value={row.gradeId}>{row.gradeName}{row.gradeStream ? ` ${row.gradeStream}` : ""}</option>)}</select></label>
        <label className="text-xs font-bold text-[#53675d]">Academic Year<select value={String(classScope?.academicYear ?? "")} onChange={event => { const row = classScopes.find(item => String(item.academicYear) === event.target.value && item.gradeId === classScope?.gradeId) ?? classScopes.find(item => String(item.academicYear) === event.target.value); if (row) setSelectedClassScopeKey(row.key); }} className="mt-1 w-full rounded-lg border border-[#d8ded7] bg-white px-3 py-2 text-sm">{Array.from(new Set(classScopes.map(row => row.academicYear))).map(year => <option key={year} value={year}>{year}</option>)}</select></label>
        <label className="text-xs font-bold text-[#53675d]">Term<select value={classScope?.term ?? ""} onChange={event => { const row = classScopes.find(item => item.term === event.target.value && item.gradeId === classScope?.gradeId && item.academicYear === classScope?.academicYear) ?? classScopes.find(item => item.term === event.target.value); if (row) setSelectedClassScopeKey(row.key); }} className="mt-1 w-full rounded-lg border border-[#d8ded7] bg-white px-3 py-2 text-sm">{Array.from(new Set(classScopes.map(row => row.term))).map(term => <option key={term} value={term}>{term}</option>)}</select></label>
        <label className="text-xs font-bold text-[#53675d]">Assessment<select value={marklistType} onChange={event => setMarklistType(event.target.value as MarklistType)} className="mt-1 w-full rounded-lg border border-[#d8ded7] bg-white px-3 py-2 text-sm"><option value="mid_term">Mid-Term</option><option value="end_term">End-Term</option><option value="average">Average</option></select></label>
      </div>}
      {mode === "marklist" ? <label className="text-xs font-bold text-[#53675d]">Whole-class period<select value={classScope?.key ?? ""} onChange={event => setSelectedClassScopeKey(event.target.value)} className="mt-2 w-full rounded-lg border border-[#d8ded7] bg-[#fffefa] px-3 py-2.5 text-sm">
        {!classScopes.length && <option value="">No active teacher allocations</option>}
        {classScopes.map(row => <option key={row.key} value={row.key}>{row.gradeName}{row.gradeStream ? ` ${row.gradeStream}` : ""} · {row.term} {row.academicYear} · {row.subjectCount} learning areas</option>)}
      </select><span className="mt-1 block text-[.68rem] font-normal text-[#718077]">All learning areas allocated to this class for the selected term will appear together.</span></label> : <label className="text-xs font-bold text-[#53675d]">Allocated class & subject<select value={selectedScopeKey} onChange={event => selectScope(event.target.value)} className="mt-2 w-full rounded-lg border border-[#d8ded7] bg-[#fffefa] px-3 py-2.5 text-sm">
        {!scopes.data?.length && <option value="">No active teacher allocations</option>}
        {scopes.data?.map(row => <option key={scopeKey(row)} value={scopeKey(row)}>{row.gradeName}{row.gradeStream ? ` ${row.gradeStream}` : ""} · {row.subjectName} · {row.term} {row.academicYear} · {row.teacherName}</option>)}
      </select></label>}
      {mode === "entry" ? <label className="text-xs font-bold text-[#53675d]">Assessment type<select value={assessmentType} onChange={event => { setAssessmentType(event.target.value as AssessmentType); setAssessmentId(null); }} className="mt-2 w-full rounded-lg border border-[#d8ded7] bg-[#fffefa] px-3 py-2.5 text-sm"><option value="mid_term">{(settings.data?.assessmentCategories as string[] | undefined)?.[0] ?? "Mid-Term"}</option><option value="end_term">{(settings.data?.assessmentCategories as string[] | undefined)?.[1] ?? "End-Term"}</option></select></label> : <div className="text-xs text-[#718077]">Choose Mid-Term, End-Term, or Average below.</div>}
      {mode === "entry" && creationAccess.data === true && <label className="text-xs font-bold text-[#53675d]">Create New Assessment<input value={customTitle} onChange={event => setCustomTitle(event.target.value)} maxLength={120} placeholder="Optional custom title" className="mt-2 w-full rounded-lg border border-[#d8ded7] bg-[#fffefa] px-3 py-2.5 text-sm" /></label>}
      {mode === "entry" && entryAccess.data === true && <button type="button" onClick={openSelected} disabled={!scope || openAssessment.isPending} className="action-button justify-center disabled:opacity-50">{openAssessment.isPending ? "Loading…" : "Load learner roster"}</button>}
    </section>
    {mayReview && !scopes.isLoading && !scopes.data?.length && <section className="rounded-xl border border-dashed border-[#ccd8ce] bg-[#f7f8f3] p-5">
      <h2 className="font-bold text-[#28483f]">No active teacher allocations</h2>
      <p className="mt-1 max-w-3xl text-sm text-[#718077]">Assessment scopes come from existing classes, learning areas, staff and teacher allocations. No sample results are generated. Add the missing master data below, then add staff and learners in People and create allocations.</p>
      {mayReview && (!catalog.data?.grades.length || !catalog.data?.subjects.length) && <div className="mt-4 grid gap-5 lg:grid-cols-2">
        {!catalog.data?.grades.length && <form onSubmit={event => { event.preventDefault(); if (newGrade.trim()) createGrade.mutate({ name: newGrade.trim(), stream: newStream.trim() || null }); }} className="rounded-lg border border-[#e1e5de] bg-white p-4">
          <h3 className="text-sm font-bold text-[#28483f]">Add class / grade</h3><label className="mt-3 block text-xs font-semibold text-[#53675d]">Grade or class name<input required maxLength={80} value={newGrade} onChange={event => setNewGrade(event.target.value)} className="mt-1 w-full rounded-md border border-[#d8ded7] px-3 py-2" placeholder="Grade 7" /></label><label className="mt-3 block text-xs font-semibold text-[#53675d]">Stream (optional)<input maxLength={80} value={newStream} onChange={event => setNewStream(event.target.value)} className="mt-1 w-full rounded-md border border-[#d8ded7] px-3 py-2" placeholder="East" /></label><button className="action-button mt-3" disabled={createGrade.isPending}>Save class</button>
        </form>}
        {!catalog.data?.subjects.length && <form onSubmit={event => { event.preventDefault(); if (newSubject.trim() && newSubjectCode.trim()) createSubject.mutate({ name: newSubject.trim(), code: newSubjectCode.trim() }); }} className="rounded-lg border border-[#e1e5de] bg-white p-4">
          <h3 className="text-sm font-bold text-[#28483f]">Add learning area</h3><label className="mt-3 block text-xs font-semibold text-[#53675d]">Subject / learning area<input required maxLength={120} value={newSubject} onChange={event => setNewSubject(event.target.value)} className="mt-1 w-full rounded-md border border-[#d8ded7] px-3 py-2" placeholder="Mathematics" /></label><label className="mt-3 block text-xs font-semibold text-[#53675d]">Short code<input required maxLength={30} value={newSubjectCode} onChange={event => setNewSubjectCode(event.target.value)} className="mt-1 w-full rounded-md border border-[#d8ded7] px-3 py-2 uppercase" placeholder="MATH" /></label><button className="action-button mt-3" disabled={createSubject.isPending}>Save learning area</button>
        </form>}
      </div>}
    </section>}

    {mode === "entry" && <>
      {entry.isFetching && <p className="text-sm text-[#718077]">Loading class roster…</p>}
      {entry.data && <>
        {entryIsInactive && <div className="mb-3 flex items-start gap-3 rounded-xl border-2 border-[#c44f42] bg-[#fff0ed] p-4 text-sm text-[#8f3e34]"><AlertTriangle className="mt-0.5 shrink-0" size={19} /><div><p className="font-extrabold">Inactive-term warning</p><p className="mt-1">This assessment is for {entry.data.assessment.term} {entry.data.assessment.academicYear}, while the active term is {activeTerm.data?.term} {activeTerm.data?.academicYear}. Teachers cannot save these marks. An authorized administrator must confirm before making a past-term correction.</p></div></div>}
        <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#cfe0d3] bg-[#e7f0e7] p-4 text-sm text-[#315c4c]">
          <div><b>{entry.data.assessment.title}</b><span className="ml-2 rounded-full bg-white/75 px-2 py-1 text-xs font-bold capitalize">{entry.data.assessment.status}</span><p className="mt-1 text-xs">{assessmentLabel(assessmentType)} · {entry.data.assessment.term} {entry.data.assessment.academicYear} · {entry.data.learners.length - missing}/{entry.data.learners.length} marks entered · {missing} missing</p></div>
          <div className="flex flex-wrap gap-2">
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-[#d8ded7] bg-white/70 px-2 py-1.5"><span className="px-1 text-[.68rem] font-bold uppercase tracking-[.08em] text-[#53675d]">Bulk upload this subject</span><button type="button" onClick={downloadMarklistTemplate} className="quiet-button bg-white"><Download size={15} />Download template</button><label className={`action-button cursor-pointer ${markImporting ? "opacity-60" : ""}`}><Upload size={15} />{markImporting ? "Reading…" : "Upload typed marks"}<input type="file" accept=".xlsx,.xls,.csv" className="hidden" disabled={markImporting || !isEditable} onChange={event => { const file = event.target.files?.[0]; if (file) void importMarklist(file); event.currentTarget.value = ""; }} /></label></div>
            <div className="flex flex-wrap items-center gap-2"><button type="button" disabled={!isEditable || saveRows.isPending || pendingMarks === 0} onClick={() => { try { persistRows(); } catch (error) { toast.error(toUserError(error)); } }} className="action-button bg-[#1d6a57] text-white shadow-md disabled:cursor-not-allowed disabled:opacity-50" title={pendingMarks ? `Save all ${pendingMarks} changed learner marks` : "Enter marks before saving"}><Save size={15} />{saveRows.isPending ? "Saving marks…" : pendingMarks ? `Save marks (${pendingMarks})` : "Save marks"}</button><span className="text-[.68rem] font-semibold text-[#53675d]" aria-live="polite">Last saved at: {lastSavedAt ? lastSavedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "—"}</span></div>
            {(entry.data.assessment.status === "draft" || entry.data.assessment.status === "returned") && <button type="button" disabled={missing > 0 || submit.isPending} onClick={() => submit.mutate({ assessmentId: entry.data!.assessment.id })} className="action-button disabled:opacity-50"><Send size={15} />{entry.data.assessment.status === "returned" ? "Resubmit for verification" : "Submit for verification"}</button>}
            {mayReview && entry.data.assessment.status === "submitted" && <button type="button" onClick={() => finalize.mutate({ assessmentId: entry.data!.assessment.id, status: "approved" })} className="action-button"><ShieldCheck size={15} />Approve</button>}
            {mayReview && entry.data.assessment.status === "approved" && <button type="button" onClick={() => finalize.mutate({ assessmentId: entry.data!.assessment.id, status: "locked" })} className="action-button">Lock assessment</button>}
          </div>
        </section>
        <p className={`text-xs font-semibold ${pendingMarks ? "text-[#8c651e]" : "text-[#1d6a57]"}`}>{pendingMarks ? `${pendingMarks} learner mark${pendingMarks === 1 ? "" : "s"} entered or changed — click Save marks to save them all at once.` : "All entered marks are saved."}</p>
        <div className="overflow-x-auto rounded-xl border border-[#e7e2d7] bg-[#fffefa]"><table className="w-full min-w-[720px] text-left text-sm"><thead className="bg-[#edf2ed] text-[.67rem] uppercase tracking-wider text-[#53675d]"><tr><th className="p-3">Admission No.</th><th className="p-3">Learner</th><th className="p-3">Mark / 100</th><th className="p-3">Status</th><th className="p-3">Performance</th></tr></thead><tbody>{entry.data.learners.map(row => {
          const raw = draftScores[row.learnerId] ?? (row.score == null ? "" : String(row.score));
          const score = raw.trim() === "" ? null : Number(raw);
          const invalid = raw.trim() !== "" && (!Number.isFinite(score) || score! < 0 || score! > 100);
          return <tr key={row.learnerId} className="border-t border-[#eee9df]"><td className="p-3 font-mono text-xs">{row.admissionNumber}</td><td className="p-3 font-semibold text-[#28483f]">{row.fullName}</td><td className="p-3"><input aria-label={`Mark for ${row.fullName}`} disabled={!isEditable} type="number" min="0" max="100" step="0.01" value={raw} onChange={event => setDraftScores(current => ({ ...current, [row.learnerId]: event.target.value }))} className={`w-28 rounded-md border bg-[#fbfaf5] px-2.5 py-2 outline-none focus:border-[#1d6a57] disabled:opacity-60 ${invalid ? "border-red-600" : "border-[#d8ded7]"}`} /></td><td className="p-3">{invalid ? <span className="text-xs font-bold text-red-700">Invalid</span> : score === null ? <span className="rounded-full bg-[#f9efd8] px-2 py-1 text-xs font-bold text-[#966615]">Missing</span> : <span className="rounded-full bg-[#e7f0e7] px-2 py-1 text-xs font-bold text-[#1d6a57]">Entered</span>}</td><td className="p-3 text-xs text-[#718077]">{score === null || invalid ? "—" : `${score}%`}</td></tr>;
        })}</tbody></table></div>
      </>}
    </>}

    {mode === "marklist" && <>
      <div className="print-heading hidden items-center justify-center gap-4 border-b-2 border-[#193d32] pb-3 text-center">
        {settings.data?.logoPath && <img src={settings.data.logoPath} alt="School logo" className="h-16 w-16 object-contain" />}
        <div><p className="text-[9pt] font-bold uppercase tracking-[.18em]">Official School Assessment Record</p><h2 className="mt-1 text-[18pt] font-black uppercase">{settings.data?.schoolName ?? marklist.data?.schoolName}</h2><p className="mt-1 text-[8pt]">{settings.data?.motto ?? ""}{settings.data?.address ? ` · ${settings.data.address}` : ""}</p><p className="mt-1 text-[10pt] font-semibold">{marklist.data?.grade.name}{marklist.data?.grade.stream ? ` · ${marklist.data.grade.stream}` : ""} · {marklist.data?.academicYear} · {marklist.data?.term} · {marklistLabel(marklistType)} Marklist</p></div>
      </div>
      <section className="print:hidden flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#e7e2d7] bg-[#fffefa] p-4">
        <div><p className="text-sm font-bold text-[#28483f]">{marklist.data?.schoolName ?? "Class Marklist"} · {marklist.data?.grade.name}{marklist.data?.grade.stream ? ` ${marklist.data.grade.stream}` : ""}</p><p className="text-xs text-[#718077]">{marklist.data?.term} {marklist.data?.academicYear} · {marklistLabel(marklistType)} · {marklist.data?.missingCount ?? 0} missing cells</p></div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg bg-[#edf2ed] p-1" role="group" aria-label="Choose marklist type">
            {(["mid_term", "end_term", "average"] as const).map(type => <button key={type} type="button" aria-pressed={marklistType === type} onClick={() => setMarklistType(type)} className={`rounded-md px-3 py-2 text-xs font-bold transition ${marklistType === type ? "bg-[#1d6a57] text-white shadow-sm" : "text-[#53675d] hover:bg-white"}`}>{marklistLabel(type)}</button>)}
          </div>
          <button type="button" onClick={() => { const next = !analysisOpen; setAnalysisOpen(next); if (next) { setSortKey("average"); setSortDirection("desc"); } }} className={`quiet-button ${analysisOpen ? "bg-[#e7f0e7] text-[#1d6a57]" : ""}`}><Activity size={15} />{analysisOpen ? "Hide analysis" : "ANALYZE"}</button>
          <button type="button" onClick={() => { setSortKey("name"); setSortDirection("asc"); }} className="quiet-button">Reset Order</button>
          <button type="button" onClick={() => window.print()} className="quiet-button"><Printer size={15} />Print / PDF</button>
          {marklistType !== "average" && <div className="flex flex-wrap items-center gap-2 rounded-lg border border-[#d8ded7] bg-[#f7faf6] px-2 py-1.5"><span className="px-1 text-[.68rem] font-bold uppercase tracking-[.08em] text-[#53675d]">Bulk upload marks</span><button type="button" onClick={downloadWholeClassTemplate} disabled={!marklist.data} className="quiet-button bg-white disabled:opacity-50"><Download size={15} />Download template</button><label className="action-button cursor-pointer"><Upload size={15} />{markImporting ? "Uploading…" : "Upload typed marks"}<input type="file" accept=".xlsx,.xls,.csv" className="hidden" disabled={markImporting || !marklist.data} onChange={event => { const file = event.target.files?.[0]; if (file) void importWholeClassMarklist(file); event.target.value = ""; }} /></label></div>}
        </div>
      </section>
      {analysisOpen && analysis && <section className="print:hidden soft-card rounded-xl border border-[#cfe0d3] bg-[#fbfdf9] p-4">
        <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="eyebrow">Calculated assessment analysis</p><h2 className="mt-1 text-lg font-bold text-[#28483f]">{marklist.data?.grade.name}{marklist.data?.grade.stream ? ` · ${marklist.data.grade.stream}` : ""} performance summary</h2><p className="mt-1 text-xs text-[#718077]">Read-only analysis from the latest saved marks. It does not change, approve, or publish results.</p></div><label className="text-xs font-bold text-[#53675d]">Target %<input type="number" min="0" max="100" value={analysisTarget} onChange={event => setAnalysisTarget(event.target.value)} className="ml-2 w-20 rounded-md border border-[#d8ded7] bg-white px-2 py-1.5" /></label></div>
        <div className="mt-4 grid gap-2 sm:grid-cols-4"><div className="rounded-lg bg-[#edf2ed] p-3"><p className="text-[.62rem] uppercase text-[#53675d]">Learners assessed</p><p className="mt-1 text-xl font-bold text-[#1d6a57]">{analysis.assessed}</p></div><div className="rounded-lg bg-[#eaf1fb] p-3"><p className="text-[.62rem] uppercase text-[#53675d]">Class mean</p><p className="mt-1 text-xl font-bold text-[#365887]">{formatNumber(analysis.mean)}%</p></div><div className="rounded-lg bg-[#e7f0e7] p-3"><p className="text-[.62rem] uppercase text-[#53675d]">Complete results</p><p className="mt-1 text-xl font-bold text-[#1d6a57]">{analysis.complete}</p></div><div className="rounded-lg bg-[#fff7df] p-3"><p className="text-[.62rem] uppercase text-[#76591d]">Missing / incomplete</p><p className="mt-1 text-xl font-bold text-[#8c651e]">{analysis.incomplete}</p></div></div>
        <div className="mt-4 grid gap-4 lg:grid-cols-[1.2fr_.8fr]"><div className="overflow-x-auto rounded-lg border border-[#e5e1d8] bg-white"><table className="w-full text-left text-xs"><thead className="bg-[#edf2ed] text-[.62rem] uppercase text-[#53675d]"><tr><th className="p-2">Subject</th><th className="p-2">Mean</th><th className="p-2">High</th><th className="p-2">Low</th><th className="p-2">Below target</th></tr></thead><tbody>{analysis.subjects.map(item => <tr key={item.subject.id} className="border-t border-[#eee9df]"><td className="p-2 font-bold text-[#28483f]">{subjectAbbreviation(item.subject.name, item.subject.code)}</td><td className="p-2">{formatNumber(item.averageMark)}%</td><td className="p-2">{formatNumber(item.highest)}%</td><td className="p-2">{formatNumber(item.lowest)}%</td><td className={`p-2 font-bold ${item.belowPercent > 50 ? "text-[#9c4038]" : "text-[#1d6a57]"}`}>{item.below} ({item.belowPercent}%)</td></tr>)}</tbody></table></div><div className="space-y-3"><div className="rounded-lg border border-[#e5e1d8] bg-white p-3"><p className="text-xs font-bold text-[#28483f]">CBC distribution</p><div className="mt-2 grid grid-cols-4 gap-1 text-center text-[.65rem]">{Object.entries(analysis.categories).map(([label, count]) => <div key={label} className="rounded bg-[#f3f5ef] p-2"><b>{label}</b><br />{count}</div>)}</div></div><div className="rounded-lg border border-[#e5e1d8] bg-white p-3 text-xs"><p className="font-bold text-[#28483f]">Calculated recommendations</p><p className="mt-2 text-[#718077]">{analysis.subjects.filter(item => item.belowPercent > 50).length ? `Prioritise revision for ${analysis.subjects.filter(item => item.belowPercent > 50).map(item => subjectAbbreviation(item.subject.name, item.subject.code)).join(", ")}.` : "No subject is below the configured target for more than half of entered marks."}</p><p className="mt-2 text-[#718077]">{analysis.support.length} complete-result learner{analysis.support.length === 1 ? "" : "s"} below target; {analysis.enrichment.length} at or above 75% for enrichment.</p></div></div></div>
      </section>}
      {marklist.data && printRows && <>
        <section className="print:hidden flex items-center gap-4 rounded-xl border border-[#cfe0d3] bg-gradient-to-r from-[#193d32] to-[#286b57] p-5 text-white shadow-sm">
          {settings.data?.logoPath ? <img src={settings.data.logoPath} alt="School logo" className="h-16 w-16 rounded-xl bg-white object-contain p-1 shadow-sm" /> : <div className="flex h-16 w-16 items-center justify-center rounded-xl bg-white/15 text-2xl font-black">N</div>}
          <div className="min-w-0 flex-1"><p className="text-xs font-bold uppercase tracking-[.2em] text-[#d7ebdc]">Official school assessment record</p><h2 className="mt-1 truncate font-editorial text-2xl font-bold">{settings.data?.schoolName ?? marklist.data.schoolName}</h2><p className="mt-1 text-sm text-[#e2f1e5]">{settings.data?.motto ?? "Learn. Lead. Serve."}{settings.data?.address ? ` · ${settings.data.address}` : ""}</p><p className="mt-1 text-xs text-[#cce4d1]">{marklist.data.grade.name}{marklist.data.grade.stream ? ` · ${marklist.data.grade.stream}` : ""} · {marklist.data.academicYear} · {marklist.data.term} · {marklistLabel(marklistType)} Marklist</p></div>
          {sortKey === "average" && <span className="rounded-full bg-white/15 px-3 py-1 text-xs font-bold">Sorted by average {sortDirection === "asc" ? "↑" : "↓"}</span>}
        </section>
        <div className="marklist-print max-h-[70vh] overflow-auto rounded-xl border border-[#e7e2d7] bg-white">
        <table className="w-full min-w-0 border-collapse text-[9px] leading-tight">
          <colgroup>
            <col className="marklist-col-sno" /><col className="marklist-col-admission" /><col className="marklist-col-name" /><col className="marklist-col-stream" />
            <col className="marklist-col-position" /><col className="marklist-col-position" /><col className="marklist-col-empty" /><col className="marklist-col-empty" />
            {marklist.data.subjects.map((subject, index) => <col key={subject.id} className={subjectSummary[index]?.averageMark === null ? "marklist-col-empty" : "marklist-col-subject"} />)}
            <col className="marklist-col-summary" /><col className="marklist-col-summary" /><col className="marklist-col-summary" /><col className="marklist-col-summary" /><col className="marklist-col-summary" /><col className="marklist-col-level" />
          </colgroup>
          <thead className="bg-[#e9e8e2] text-[#333]">
            <tr>
              <th className="border border-[#a9a89f] px-1 py-1.5">S.No</th><th className="border border-[#a9a89f] px-1 py-1.5"><button type="button" onClick={() => toggleSort("admission")} className="font-bold hover:text-[#1d6a57]">ASS NO{sortArrow("admission")}</button></th><th className="border border-[#a9a89f] px-1.5 py-1.5 text-left"><button type="button" onClick={() => toggleSort("name")} className="font-bold hover:text-[#1d6a57]">STUDENT NAME{sortArrow("name")}</button></th><th className="border border-[#a9a89f] px-1 py-1.5">STREAM</th><th className="border border-[#a9a89f] px-1 py-1.5">STREAM POS</th><th className="border border-[#a9a89f] px-1 py-1.5">OVERALL POS</th><th className="marklist-empty-column border border-[#a9a89f] px-1 py-1.5" title="Previous stream position">PRV STR POS</th><th className="marklist-empty-column border border-[#a9a89f] px-1 py-1.5" title="Previous overall position">PRV OVR POS</th>
              {marklist.data.subjects.map((subject, index) => <th key={subject.id} title={subject.name} className={`${subjectSummary[index]?.averageMark === null ? "marklist-empty-column" : "marklist-content-column"} marklist-vertical-heading border border-[#a9a89f] px-1 py-1.5`}>{subjectAbbreviation(subject.name, subject.code)}</th>)}
              <th className="marklist-vertical-heading border border-[#a9a89f] px-1 py-1.5">SUB. ENTRY</th><th className="marklist-vertical-heading border border-[#a9a89f] px-1 py-1.5">TOTAL MARKS</th><th className="marklist-vertical-heading border border-[#a9a89f] px-1 py-1.5"><button type="button" onClick={() => toggleSort("average")} className="font-bold hover:text-[#1d6a57]">AVG MARKS{sortArrow("average")}</button></th><th className="marklist-vertical-heading border border-[#a9a89f] px-1 py-1.5">TOTAL POINTS</th><th className="marklist-vertical-heading border border-[#a9a89f] px-1 py-1.5">AVG POINTS</th><th className="marklist-vertical-heading border border-[#a9a89f] px-1 py-1.5">LEVEL</th>
            </tr>
          </thead>
          <tbody>{tableRows?.map(({ learner, position, totalPoints, averagePoints, level }, index) => <tr key={learner.learnerId} className="even:bg-[#f8f7f3]">
            <td className="border border-[#c9c8bf] px-1 py-1 text-center">{index + 1}</td><td className="border border-[#c9c8bf] px-1 py-1 text-center font-mono">{learner.admissionNumber}</td><td className="border border-[#c9c8bf] px-2 py-1 font-semibold">{learner.fullName}</td><td className="border border-[#c9c8bf] px-1 py-1 text-center">{marklist.data!.grade.stream || "—"}</td>
            <td className="border border-[#c9c8bf] px-1 py-1 text-center">{sortKey === "average" ? index + 1 : position ?? "—"}</td><td className="border border-[#c9c8bf] px-1 py-1 text-center">{sortKey === "average" ? index + 1 : position ?? "—"}</td><td className="marklist-empty-column border border-[#c9c8bf] px-1 py-1 text-center">—</td><td className="marklist-empty-column border border-[#c9c8bf] px-1 py-1 text-center">—</td>
            {learner.marks.map((mark, index) => <td key={mark.subjectId} className={`${subjectSummary[index]?.averageMark === null ? "marklist-empty-column" : "marklist-content-column"} border border-[#c9c8bf] px-1 py-1 text-center`}>{mark.score === null ? "X" : `${formatNumber(mark.score)} ${levelForScore(mark.score)}`}</td>)}
            <td className="border border-[#c9c8bf] px-1 py-1 text-center">{learner.enteredCount}</td><td className="border border-[#c9c8bf] px-1 py-1 text-center">{formatNumber(learner.total)}</td><td className="border border-[#c9c8bf] px-1 py-1 text-center">{formatNumber(learner.average)}</td><td className="border border-[#c9c8bf] px-1 py-1 text-center">{totalPoints}</td><td className="border border-[#c9c8bf] px-1 py-1 text-center">{formatNumber(averagePoints)}</td><td className="border border-[#c9c8bf] px-1 py-1 text-center font-bold">{level ?? "—"}</td>
          </tr>)}</tbody>
        </table>
        <div className="marklist-summary mt-4 flex flex-wrap items-end justify-between gap-4">
          <table className="border-collapse text-[10px]">
            <thead><tr><th className="border border-[#a9a89f] px-2 py-1.5 text-left">SUBJECT</th>{subjectSummary.map(row => <th key={row.subject.id} title={row.subject.name} className="border border-[#a9a89f] px-2 py-1.5">{subjectAbbreviation(row.subject.name, row.subject.code)}</th>)}</tr></thead>
            <tbody>
              <tr><th className="border border-[#a9a89f] px-2 py-1.5 text-left">AVG. MARKS</th>{subjectSummary.map(row => <td key={row.subject.id} className="border border-[#a9a89f] px-2 py-1.5 text-center">{row.averageMark === null ? "—" : `${formatNumber(row.averageMark)}%`}</td>)}</tr>
              <tr><th className="border border-[#a9a89f] px-2 py-1.5 text-left">AVG. POINTS</th>{subjectSummary.map(row => <td key={row.subject.id} className="border border-[#a9a89f] px-2 py-1.5 text-center">{row.averagePoints === null ? "—" : `${formatNumber(row.averagePoints, 4)} ${levelForScore(row.averageMark) ?? ""}`}</td>)}</tr>
            </tbody>
          </table>
          <p className="generated-on text-right text-[9px] text-[#555]">Report generated on: {new Date().toLocaleString()}</p>
        </div>
      </div>
      {marklist.data && printRows && <section className="class-performance-report mt-5 rounded-xl border border-[#cfe0d3] bg-[#fffefa] p-5">
        <div className="flex items-center gap-4 border-b border-[#d8e6dc] pb-4"><div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl bg-[#1d5144] p-1">{settings.data?.logoPath ? <img src={settings.data.logoPath} alt="School logo" className="h-full w-full object-contain" /> : <span className="text-xl font-black text-white">N</span>}</div><div><p className="text-[.63rem] font-bold uppercase tracking-[.18em] text-[#1d6a57]">Subject Distribution Report</p><h2 className="mt-1 text-xl font-black text-[#193d32]">{settings.data?.schoolName ?? marklist.data.schoolName}</h2><p className="mt-1 text-xs text-[#53675d]">{settings.data?.motto ?? ""}{settings.data?.address ? ` · ${settings.data.address}` : ""}</p><p className="mt-1 text-xs font-bold text-[#28483f]">{marklist.data.grade.name}{marklist.data.grade.stream ? ` · ${marklist.data.grade.stream}` : ""} · {marklist.data.term} {marklist.data.academicYear} · {marklistLabel(marklistType)}</p></div></div>
        <div className="mt-4 grid gap-3 sm:grid-cols-4"><div className="rounded-lg bg-[#edf2ed] p-3"><p className="text-[.62rem] uppercase text-[#53675d]">Learners</p><p className="mt-1 text-xl font-bold text-[#1d6a57]">{printRows.length}</p></div><div className="rounded-lg bg-[#eaf1fb] p-3"><p className="text-[.62rem] uppercase text-[#53675d]">Class average</p><p className="mt-1 text-xl font-bold text-[#365887]">{formatNumber(averageClassMark)}%</p></div><div className="rounded-lg bg-[#e7f0e7] p-3"><p className="text-[.62rem] uppercase text-[#53675d]">Average points</p><p className="mt-1 text-xl font-bold text-[#1d6a57]">{formatNumber(averageClassPoints, 2)}</p></div><div className="rounded-lg bg-[#fff7df] p-3"><p className="text-[.62rem] uppercase text-[#53675d]">Overall level</p><p className="mt-1 text-xl font-bold text-[#76591d]">{levelForScore(averageClassMark) ?? "—"}</p></div></div>
        <div className="mt-4 overflow-x-auto"><table className="w-full min-w-[620px] text-left text-xs"><thead className="bg-[#edf2ed] text-[.62rem] uppercase tracking-wider text-[#53675d]"><tr><th className="p-2">Learning area</th><th className="p-2">Mean mark</th><th className="p-2">Average points</th><th className="p-2">Level</th><th className="p-2">Entered</th></tr></thead><tbody>{subjectSummary.map(item => <tr key={item.subject.id} className="border-t border-[#eee9df]"><td className="p-2 font-bold text-[#28483f]">{item.subject.name}</td><td className="p-2">{formatNumber(item.averageMark)}%</td><td className="p-2">{formatNumber(item.averagePoints, 2)}</td><td className="p-2 font-bold">{levelForScore(item.averageMark) ?? "—"}</td><td className="p-2">{marklist.data!.learners.filter(learner => learner.marks.find(mark => mark.subjectId === item.subject.id)?.score != null).length}/{printRows.length}</td></tr>)}</tbody></table></div>
        <p className="mt-4 text-right text-[.65rem] text-[#718077]">Generated by NEXUS SMIS · {new Date().toLocaleString()}</p>
      </section>}
      </>}
      {mayReview && marklistType !== "average" && marklist.data && marklist.data.subjects.map(subject => subject.assessmentId && subject.status === "submitted" ? <div key={subject.id} className="flex items-center justify-between border-t p-2 text-xs print:hidden"><span>{subject.name} · submitted</span><button type="button" onClick={() => finalize.mutate({ assessmentId: subject.assessmentId!, status: "approved" })} className="quiet-button">Approve</button></div> : null)}
      {mayReview && marklistType !== "average" && marklist.data && marklist.data.subjects.map(subject => subject.assessmentId && subject.status === "approved" ? <div key={subject.id} className="flex items-center justify-between border-t p-2 text-xs print:hidden"><span>{subject.name} · approved</span><button type="button" onClick={() => finalize.mutate({ assessmentId: subject.assessmentId!, status: "locked" })} className="quiet-button">Lock</button></div> : null)}
      {mayReview && marklistType !== "average" && marklist.data && marklist.data.subjects.filter(subject => subject.assessmentId && subject.status === "locked").map(subject => <details key={subject.id} className="border-t p-2 text-xs print:hidden"><summary className="cursor-pointer font-bold">Correct a locked {subject.name} mark (reason required)</summary><div className="mt-2 flex flex-wrap gap-2">{marklist.data!.learners.map(learner => <button key={learner.learnerId} type="button" onClick={() => correctLocked(subject.assessmentId!, learner.learnerId, learner.fullName, learner.marks.find(mark => mark.subjectId === subject.id)?.score ?? null)} className="rounded border px-2 py-1">{learner.admissionNumber} · {learner.fullName}</button>)}</div></details>)}
      {marklist.isLoading && <p className="text-sm text-[#718077]">Loading comprehensive marklist…</p>}
      {marklist.error && <p className="rounded-lg bg-[#fbf5e5] p-3 text-sm text-[#76591d]">{marklist.error.message.replaceAll("_", " ")}</p>}
    </>}
    <p className="text-xs leading-5 text-[#718077]">Missing scores remain blank and are never treated as zero. Corrections update the same mark used by the marklist and report card.</p>
  </div>;
}
