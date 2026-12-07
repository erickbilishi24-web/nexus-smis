/**
 * Turns the text of a KICD curriculum design into structured sub-strand records.
 *
 * Rules this module keeps:
 *  - Wording is copied from the design exactly (only line breaks and page footers are removed).
 *  - Nothing is invented. A part that cannot be read with confidence is left empty and named in `warnings`.
 *  - Every record starts as "needs_review". Only a person approves a record for use.
 *
 * Works on text from PDF extraction, where columns of the design table are often interleaved. It targets the
 * KICD "Junior School Curriculum Design" layout, which has a `Sub Strand: <title>` heading above each table.
 * Text without those headings returns no records, so an unsupported layout is never half-parsed.
 */

export type CurriculumRecord = {
  strandNumber: number;
  strand: string;
  subStrandCode: string;
  /** true when the code was taken from the design; false when it was counted from position. */
  codeFromSource: boolean;
  subStrand: string;
  lessons: number | null;
  outcomes: string[];
  experiences: string[];
  inquiryQuestions: string[];
  coreCompetencies: string[];
  values: string[];
  pcis: string[];
  linkToOtherSubjects: string;
  pageFrom: string | null;
  pageTo: string | null;
  warnings: string[];
};

export type ParseResult = { records: CurriculumRecord[]; warnings: string[] };

const FOOTERS = /Property of the Government of Kenya|Not for Sale(?: Page \| [0-9ivxlcdm]+)?/gi;
const FOOTER_TEST = /Property of the Government of Kenya|Not for Sale/i;
const PAGE_MARK = /Page \| ([0-9]+|[ivxlcdm]+)\b/gi;
const SUB_HEADER = /Sub Strand:\s*(.+?)(?=\s+Strand\s+Sub\s+Strand|\s+By the end of the sub|\s+STRAND\s+\d\.0\s*:|\s+The learner is guided|\s*$)/gi;
const STRAND_LABEL = /STRAND\s+(\d)\.0\s*:\s*([A-Z][A-Z ,&-]*?)(?=\s+(?:Sub Strand|\d+\b|[A-Z][a-z])|\s*$)/g;
const LETTERED = /(?:^|\s)([a-n])\)\s/g;
const STOP = /\s(?:The learner is guided to|Core Competencies|Pertinent and Contemporary|Link to other subjects|Sub Strand|Strand Sub Strand|Assessment Rubric)\b|\s●|\s\(\d+\s+lessons?\)|\s\d\.\d\s+[A-Z]|\s\d\.\s+[A-Z][a-z]+ [a-z]|\s(?:How|Why|What|Where|When|Which|Who) (?:do|does|can|is|are|should|would|will) /;

const clean = (value: string) => value.replace(/\s+/g, " ").trim();
const titleCase = (value: string) => value.toLowerCase().replace(/(^|[\s-])([a-z])/g, (_, a, b) => a + b.toUpperCase()).replace(/\bAnd\b/g, "and");

type Block = { strandNumber: number; title: string; text: string; start: number };

function strandNames(text: string) {
  const names = new Map<number, string>();
  for (const m of text.matchAll(/STRAND\s+(\d)\.0\s*:\s*([A-Z][A-Z ,&-]*?)\s+\d+\b/g)) if (!names.has(Number(m[1]))) names.set(Number(m[1]), titleCase(clean(m[2])));
  return names;
}

function splitBlocks(text: string): Block[] {
  const headers = Array.from(text.matchAll(SUB_HEADER), m => ({ index: m.index ?? 0, end: (m.index ?? 0) + m[0].length, title: clean(m[1]) }));
  const strandMarks = Array.from(text.matchAll(STRAND_LABEL), m => ({ index: m.index ?? 0, number: Number(m[1]) }));
  const blocks: Block[] = [];
  let current = 0;
  headers.forEach((header, i) => {
    const mark = strandMarks.filter(item => item.index < header.index && header.index - item.index < 80).pop();
    if (mark) current = mark.number;
    let end = i + 1 < headers.length ? headers[i + 1].index : text.length;
    if (i + 1 === headers.length) {
      // The last sub-strand is followed by the generic Community Service Learning class activity and the appendices.
      const appendix = text.slice(header.end).search(/Community Service[- ]Learning Class Activity|\bAPPENDICES\b|\bAPPENDIX\s+1\b|\bAppendix\s+1\s*:/);
      if (appendix >= 0) end = header.end + appendix;
    }
    blocks.push({ strandNumber: current, title: header.title, text: text.slice(header.index, end), start: header.index });
  });
  return blocks;
}

function lettered(text: string): { items: string[]; contiguous: boolean } {
  const found = new Map<string, string>();
  const marks = Array.from(text.matchAll(LETTERED), m => ({ letter: m[1], at: (m.index ?? 0) + m[0].length }));
  marks.forEach((mark, i) => {
    if (found.has(mark.letter)) return;
    const rest = text.slice(mark.at, i + 1 < marks.length ? marks[i + 1].at - 4 : undefined);
    const stop = rest.search(STOP);
    const item = clean(stop >= 0 ? rest.slice(0, stop) : rest);
    if (item) found.set(mark.letter, item);
  });
  const letters = Array.from(found.keys()).sort();
  const contiguous = letters.every((letter, i) => letter === String.fromCharCode(97 + i));
  return { items: letters.map(letter => found.get(letter) as string), contiguous: letters.length > 0 && contiguous };
}

type Bucket = "experiences" | "coreCompetencies" | "values" | "pcis" | "link";

function bullets(text: string) {
  const out: Record<Exclude<Bucket, "link">, string[]> = { experiences: [], coreCompetencies: [], values: [], pcis: [] };
  let link = "";
  const tokens = Array.from(text.matchAll(/(Core Competencies(?: to be developed)?:?)|((?<=\s)Values:?(?=\s*●))|(Pertinent and Contemporary [Ii]ssues(?: \(PCIs\))?:?|(?<=\s)PCIs:?(?=\s*●))|(Link to other subjects:?)|●/gi));
  let state: Bucket = "experiences";
  tokens.forEach((token, i) => {
    const kind = token[1] ? "coreCompetencies" : token[2] ? "values" : token[3] ? "pcis" : token[4] ? "link" : null;
    if (kind) { state = kind; if (kind === "link") { const rest = text.slice((token.index ?? 0) + token[0].length, i + 1 < tokens.length ? tokens[i + 1].index : undefined); const stop = rest.search(/\s[a-n]\)\s|\s\d\.\s+[A-Z][a-z]+ [a-z]|\sSub Strand|\sAssessment Rubric/i); link = clean(stop >= 0 ? rest.slice(0, stop) : rest); } return; }
    if (state === "link") return;
    const from = (token.index ?? 0) + 1;
    let segment = text.slice(from, i + 1 < tokens.length ? tokens[i + 1].index : undefined);
    const cut = segment.search(/\s(?:Core Competencies|Pertinent and Contemporary|Link to other subjects|Values:?\s*$)|\s[a-n]\)\s|\s\d\.\s+[A-Z][a-z]+ [a-z]|\s\(\d+\s+lessons?\)|\s\d\.\d\s+[A-Z]|\s(?:How|Why|What|Where|When|Which|Who) (?:do|does|can|is|are|should|would|will) /);
    if (cut >= 0) segment = segment.slice(0, cut);
    const item = clean(segment.replace(/\s(?:Core Competencies to be developed|Values|PCIs|Pertinent and Contemporary Issues \(PCIs\))\s*:?\s*$/i, ""));
    if (!item) return;
    // Bullets that describe a competency, value or PCI always say what learners do ("... as learners ...").
    // A bullet that does not is a learning experience, even when the page layout placed it after a heading.
    const describes = /\bas (?:the )?learners?\b/i.test(item);
    if (!describes) out.experiences.push(item);
    else if (state === "values") out.values.push(item);
    else if (state === "pcis") out.pcis.push(item);
    else out.coreCompetencies.push(item);
  });
  return { ...out, link };
}

function inquiryQuestions(text: string): { questions: string[]; unreadable: number } {
  // Questions share table columns with the sub-strand title and lesson count, so their words can be interleaved.
  // Accept only questions that read cleanly; anything with a leaked title, code or lesson count is left for review.
  const questions: string[] = [];
  let unreadable = 0;
  for (const m of text.matchAll(/(?:^|\s)(?:\d\.\s+)?((?:How|Why|What|Where|When|Which|Who)\b[^?●]{6,260}\?)/g)) {
    const question = clean(m[1]);
    if (/\(\d+\s+lessons?\)|\b\d\.\d\b|\b[a-n]\)\s|\s\d\.\s/.test(question)) { unreadable++; continue; }
    if (!questions.includes(question)) questions.push(question);
  }
  // A numbered question whose words were split across columns may not match at all, so count the numbers too.
  const numbered = Array.from(text.matchAll(/(?:^|\s)(\d)\.\s+(?:How|Why|What|Where|When|Which|Who)\b/g)).length;
  return { questions, unreadable: Math.max(unreadable, numbered - questions.length) };
}

/**
 * True when other table columns (bullets, questions, lesson counts) sit between two consecutive outcome letters
 * on the same page, so the wording of outcomes and experiences may be joined incorrectly.
 * An outcome list that simply continues after a page break is fine: a page footer separates its two halves.
 */
function outcomesInterleaved(rawText: string) {
  const marks = Array.from(rawText.matchAll(LETTERED), m => m.index ?? 0);
  for (let i = 1; i < marks.length; i++) {
    const between = rawText.slice(marks[i - 1], marks[i]);
    if (FOOTER_TEST.test(between)) continue;
    if (/●|\(\d+\s+lessons?\)|The learner is guided|\s\d\.\s+(?:How|Why|What|Where|When|Which|Who)\b/.test(between)) return true;
  }
  return false;
}

export function parseCurriculumDesign(rawText: string): ParseResult {
  const withMarks = rawText.replace(/\\(?=[.!\[\]#*_()-])/g, "").replace(/\s+/g, " ");
  const names = strandNames(withMarks);
  const blocks = splitBlocks(withMarks);
  if (!blocks.length) return { records: [], warnings: ["No `Sub Strand:` headings were found, so this text is not in the supported curriculum design layout."] };

  const counters = new Map<number, number>();
  const records: CurriculumRecord[] = blocks.map(block => {
    const pages = Array.from(block.text.matchAll(PAGE_MARK), m => m[1]);
    const text = block.text.replace(FOOTERS, " ").replace(/\s+/g, " ");
    const warnings: string[] = [];
    const lessons = text.match(/\((\d+)\s+lessons?\)/i);
    const code = Array.from(text.matchAll(/(?:^|\s)(\d)\.([1-9]\d?)\s+(?=[A-Z])/g)).find(m => Number(m[1]) === block.strandNumber);
    const count = (counters.get(block.strandNumber) ?? 0) + 1;
    counters.set(block.strandNumber, count);
    const outcomes = lettered(text);
    const parts = bullets(text);
    const asked = inquiryQuestions(text);
    const questions = asked.questions;
    if (!outcomes.items.length) warnings.push("No specific learning outcomes could be read.");
    else if (!outcomes.contiguous) warnings.push("Outcome letters are not continuous, so one may be missing. Check against the design.");
    if (!parts.experiences.length) warnings.push("No suggested learning experiences could be read.");
    if (!questions.length) warnings.push("Key inquiry questions could not be read cleanly. Copy them from the design.");
    else if (asked.unreadable > 0) warnings.push("Some key inquiry questions could not be read cleanly. Check the list against the design.");
    if (outcomesInterleaved(block.text)) warnings.push("The design page mixes table columns, so the wording of outcomes and experiences may be joined incorrectly. Check against the design.");
    if (!lessons) warnings.push("The lesson count was not found.");
    if (!code) warnings.push("The sub-strand number was counted from position, not read from the design.");
    return {
      strandNumber: block.strandNumber,
      strand: names.get(block.strandNumber) ?? `Strand ${block.strandNumber}`,
      subStrandCode: code ? `${code[1]}.${code[2]}` : `${block.strandNumber}.${count}`,
      codeFromSource: Boolean(code),
      subStrand: block.title,
      lessons: lessons ? Number(lessons[1]) : null,
      outcomes: outcomes.items,
      experiences: parts.experiences,
      inquiryQuestions: questions,
      coreCompetencies: parts.coreCompetencies,
      values: parts.values,
      pcis: parts.pcis,
      linkToOtherSubjects: parts.link,
      pageFrom: pages[0] ?? null,
      pageTo: pages[pages.length - 1] ?? null,
      warnings,
    };
  });
  return { records, warnings: [] };
}

/** A record can be offered for approval only when its core parts were read. */
export const isRecordComplete = (record: CurriculumRecord) => record.outcomes.length > 0 && record.experiences.length > 0 && record.lessons !== null;
