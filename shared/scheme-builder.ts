import type { CurriculumRecord } from "./curriculum-parser";

/**
 * Arranges parsed curriculum records into a Scheme of Work.
 *
 * All wording comes from the records, unchanged. This module only decides order and spread:
 * which week and lesson each sub-strand falls in, and which outcomes and experiences go with which lesson.
 * Where a record has no inquiry question, the cell is left for the teacher and says so; nothing is made up.
 */

export type SchemeRow = {
  wk: string;
  lsn: string;
  strand: string;
  subStrand: string;
  outcome: string;
  experiences: string;
  inquiry: string;
  resources: string;
  assessment: string;
  refl: string;
};

export type SchemeOptions = {
  /** Weeks in the term, counting the half-term week. */
  weeks: number;
  lessonsPerWeek: number;
  /** 1-based week that is the half-term break, or null for none. */
  halfTermWeek: number | null;
  /** Lessons of the design already taught in earlier terms. The scheme continues after them. */
  skipLessons?: number;
};

export type SchemeResult = {
  rows: SchemeRow[];
  lessonsScheduled: number;
  lessonsAvailable: number;
  /** Sub-strands (or the rest of one) that fall after this term, so they belong to a later scheme. */
  carriedOver: string[];
  /** Sub-strands whose wording the parser could not read cleanly, so the teacher must check them. */
  needsChecking: string[];
};

export const MAX_SCHEME_LESSONS = 60;
export const TEACHER_TO_COMPLETE = "Teacher to complete from the curriculum design (not available in the record).";
export const HALF_TERM_ROW_LABEL = "HALF-TERM BREAK";
export const CHECK_NOTE = " [check wording against the design]";

export const columnsMixed = (record: CurriculumRecord) => record.warnings.some(w => w.includes("mixes table columns"));
const incomplete = (record: CurriculumRecord) => !record.outcomes.length || !record.experiences.length;
export const needsChecking = (record: CurriculumRecord) => columnsMixed(record) || incomplete(record);
const label = (record: CurriculumRecord) => `${record.subStrandCode} ${record.subStrand}`;
const lessonCount = (record: CurriculumRecord) => (record.lessons && record.lessons > 0 ? record.lessons : 1);

/** Splits `items` into `count` consecutive groups. Every item is used once; with more groups than items, items repeat. */
function spread<T>(items: T[], count: number): T[][] {
  if (!items.length) return Array.from({ length: count }, () => []);
  return Array.from({ length: count }, (_, k) => {
    const start = Math.floor((k * items.length) / count);
    const end = Math.max(start + 1, Math.floor(((k + 1) * items.length) / count));
    return items.slice(start, end);
  });
}

const joinOutcomes = (items: string[]) => items.map(item => item.trim()).join("; ");
const joinExperiences = (items: string[]) => items.map(item => `• ${item.trim()}`).join("\n");

export function buildScheme(records: CurriculumRecord[], options: SchemeOptions): SchemeResult {
  const perWeek = Math.max(1, Math.floor(options.lessonsPerWeek) || 1);
  const weeks = Math.max(1, Math.floor(options.weeks) || 1);
  const half = options.halfTermWeek && options.halfTermWeek >= 1 && options.halfTermWeek <= weeks ? Math.floor(options.halfTermWeek) : null;
  const lessonsAvailable = Math.min((weeks - (half ? 1 : 0)) * perWeek, MAX_SCHEME_LESSONS);

  // Lesson slots in order, skipping the half-term week.
  const slots: Array<{ wk: number; lsn: number }> = [];
  for (let wk = 1; wk <= weeks && slots.length < lessonsAvailable; wk++) {
    if (wk === half) continue;
    for (let lsn = 1; lsn <= perWeek && slots.length < lessonsAvailable; lsn++) slots.push({ wk, lsn });
  }

  // The whole design as one lesson sequence, so a later term can pick up part-way through a sub-strand.
  const plan: Array<{ record: CurriculumRecord; k: number; of: number }> = [];
  for (const record of records) for (let k = 0; k < lessonCount(record); k++) plan.push({ record, k, of: lessonCount(record) });
  const skip = Math.max(0, Math.floor(options.skipLessons ?? 0) || 0);
  const chosen = plan.slice(skip, skip + slots.length);
  const later = plan.slice(skip + slots.length);

  const groups = new Map<CurriculumRecord, { outcomes: string[][]; experiences: string[][]; questions: string[][] }>();
  const groupsFor = (record: CurriculumRecord) => {
    let found = groups.get(record);
    if (!found) {
      const of = lessonCount(record);
      found = { outcomes: spread(record.outcomes, of), experiences: spread(record.experiences, of), questions: spread(record.inquiryQuestions, of) };
      groups.set(record, found);
    }
    return found;
  };

  const rows: SchemeRow[] = [];
  const check: string[] = [];
  let halfWritten = false;
  chosen.forEach(({ record, k }, i) => {
    const slot = slots[i];
    if (half && !halfWritten && slot.wk > half) {
      halfWritten = true;
      rows.push({ wk: String(half), lsn: "", strand: HALF_TERM_ROW_LABEL, subStrand: "", outcome: "", experiences: "", inquiry: "", resources: "", assessment: "", refl: "" });
    }
    const group = groupsFor(record);
    const flagged = needsChecking(record);
    if (flagged && !check.includes(label(record))) check.push(label(record));
    rows.push({
      wk: String(slot.wk),
      lsn: String(slot.lsn),
      strand: `${record.strandNumber}.0 ${record.strand}`,
      subStrand: `${label(record)}${flagged ? CHECK_NOTE : ""}`,
      outcome: group.outcomes[k].length ? joinOutcomes(group.outcomes[k]) : TEACHER_TO_COMPLETE,
      experiences: group.experiences[k].length ? joinExperiences(group.experiences[k]) : TEACHER_TO_COMPLETE,
      inquiry: group.questions[k].length ? group.questions[k].join(" ") : TEACHER_TO_COMPLETE,
      // The design lists no resources or assessment per lesson, so these stay open for the teacher.
      resources: "",
      assessment: "",
      refl: "",
    });
  });

  const carriedOver: string[] = [];
  for (const { record } of later) {
    const name = label(record);
    if (!carriedOver.some(entry => entry === name || entry.startsWith(`${name} (`))) {
      const remaining = later.filter(item => item.record === record).length;
      carriedOver.push(remaining < lessonCount(record) ? `${name} (${remaining} of ${lessonCount(record)} lessons remain)` : name);
    }
  }
  return { rows, lessonsScheduled: chosen.length, lessonsAvailable, carriedOver, needsChecking: check };
}
