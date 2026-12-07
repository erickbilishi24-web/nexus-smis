import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { isRecordComplete, parseCurriculumDesign } from "../shared/curriculum-parser";
import { buildScheme, CHECK_NOTE, HALF_TERM_ROW_LABEL, TEACHER_TO_COMPLETE } from "../shared/scheme-builder";

// A short excerpt of the published KICD Grade 7 Mathematics design: two cleanly laid out sub-strands and one
// whose table columns are interleaved by the page layout, followed by the generic CSL section and appendices.
const design = readFileSync(new URL("./fixtures/grade7-mathematics-excerpt.txt", import.meta.url), "utf8");
const parsed = parseCurriculumDesign(design);
const byCode = (code: string) => parsed.records.find(record => record.subStrandCode === code)!;

describe("curriculum design parser", () => {
  it("finds each sub-strand with its strand and lesson count", () => {
    expect(parsed.records.map(record => record.subStrandCode)).toEqual(["1.1", "1.3", "5.1"]);
    expect(byCode("1.1")).toMatchObject({ strand: "Numbers", subStrand: "Whole Numbers", lessons: 20, codeFromSource: true });
    expect(byCode("5.1")).toMatchObject({ strand: "Data Handling and Probability", lessons: 10 });
  });

  it("reads a cleanly laid out sub-strand word for word", () => {
    const record = byCode("1.1");
    expect(record.outcomes).toHaveLength(9);
    expect(record.outcomes[0]).toBe("use place value and total value of digits up to hundreds of millions in real life");
    expect(record.outcomes[8]).toBe("appreciate use of whole numbers in real life situations.");
    expect(record.experiences).toHaveLength(8);
    expect(record.experiences[0]).toBe("identify and write place value and total value of digits using place value apparatus");
    expect(record.inquiryQuestions).toEqual(["Why do we write numbers in words and/or symbols?", "Where do we write numbers in words or symbols?"]);
    expect(record.coreCompetencies).toHaveLength(3);
    expect(record.values).toHaveLength(3);
    expect(record.pcis).toHaveLength(2);
    expect(record.linkToOtherSubjects).toBe("Languages: writing numbers in words.");
    expect(isRecordComplete(record)).toBe(true);
    expect(record.warnings).toEqual([]);
  });

  it("keeps outcomes that the page layout split across a page break", () => {
    const letters = byCode("1.3").outcomes;
    expect(letters).toHaveLength(10);
    expect(letters[3]).toBe("multiply fractions by a whole number, fraction and a mixed number in real life situations");
    expect(letters[9]).toBe("recognise use of fractions in real life situations.");
    expect(byCode("1.3").experiences).toHaveLength(8);
    expect(byCode("1.3").warnings.join(" ")).not.toContain("mixes table columns");
  });

  it("does not file learning experiences under competencies, values or PCIs", () => {
    const record = byCode("1.3");
    expect([...record.coreCompetencies, ...record.values, ...record.pcis].every(item => /\bas learners?\b/i.test(item))).toBe(true);
    expect(record.experiences.some(item => /\bas learners?\b/i.test(item))).toBe(false);
  });

  it("says so when a question cannot be read cleanly instead of guessing it", () => {
    const record = byCode("1.3");
    expect(record.inquiryQuestions).toEqual(["Where do we use fractions in daily activities?"]);
    expect(record.warnings.join(" ")).toContain("could not be read cleanly");
  });

  it("flags a sub-strand whose table columns are interleaved", () => {
    const record = byCode("5.1");
    expect(record.warnings.join(" ")).toContain("mixes table columns");
    expect(record.inquiryQuestions).toEqual([]);
  });

  it("stops the last sub-strand before the CSL class activity and appendices", () => {
    const text = JSON.stringify(byCode("5.1"));
    expect(text).not.toContain("choose a PCI");
    expect(text).not.toContain("determine community needs");
  });

  it("returns no records for text that is not in the supported layout", () => {
    const result = parseCurriculumDesign("Strand 1 Numbers. Specific learning outcomes: the learner should be able to count. ".repeat(20));
    expect(result.records).toEqual([]);
    expect(result.warnings[0]).toContain("supported curriculum design layout");
  });

  it("returns no records for web page code", () => {
    expect(parseCurriculumDesign("body .kicd-hub .kh-hero { padding: 42px !important; } .wp-block-button__link{color:#fff}").records).toEqual([]);
  });

  it("gives the same records when line breaks are lost, as in the ZIP importer", () => {
    const flat = parseCurriculumDesign(design.replace(/\s+/g, " "));
    expect(flat.records.map(record => [record.subStrandCode, record.outcomes.length, record.experiences.length])).toEqual(parsed.records.map(record => [record.subStrandCode, record.outcomes.length, record.experiences.length]));
  });
});

describe("scheme of work builder", () => {
  const options = { weeks: 4, lessonsPerWeek: 5, halfTermWeek: null as number | null };

  it("fills the term in order and uses only wording from the records", () => {
    const result = buildScheme(parsed.records, options);
    expect(result.rows).toHaveLength(20);
    expect(result.lessonsScheduled).toBe(20);
    const record = byCode("1.1");
    for (const row of result.rows) {
      expect(row.subStrand.startsWith("1.1 Whole Numbers")).toBe(true);
      for (const part of row.outcome.split("; ")) expect(record.outcomes).toContain(part);
    }
    expect(result.rows[0]).toMatchObject({ wk: "1", lsn: "1", strand: "1.0 Numbers" });
    expect(result.rows[19]).toMatchObject({ wk: "4", lsn: "5" });
  });

  it("uses every outcome of a sub-strand exactly where it fits", () => {
    const used = buildScheme(parsed.records, options).rows.map(row => row.outcome).join("; ");
    for (const outcome of byCode("1.1").outcomes) expect(used).toContain(outcome);
  });

  it("continues in the next term where the last one stopped", () => {
    const next = buildScheme(parsed.records, { ...options, skipLessons: 20 });
    expect(next.rows[0].subStrand.startsWith("1.3 Fractions")).toBe(true);
    expect(next.rows).toHaveLength(19);
    expect(next.carriedOver).toEqual([]);
  });

  it("can start part-way through a sub-strand", () => {
    const next = buildScheme(parsed.records, { weeks: 2, lessonsPerWeek: 5, halfTermWeek: null, skipLessons: 15 });
    expect(next.rows.slice(0, 5).every(row => row.subStrand.startsWith("1.1"))).toBe(true);
    expect(next.rows[5].subStrand.startsWith("1.3")).toBe(true);
  });

  it("reports what falls after the term", () => {
    const result = buildScheme(parsed.records, { weeks: 2, lessonsPerWeek: 5, halfTermWeek: null });
    expect(result.carriedOver[0]).toBe("1.1 Whole Numbers (10 of 20 lessons remain)");
    expect(result.carriedOver).toContain("1.3 Fractions");
  });

  it("leaves the half-term week without lessons and marks it", () => {
    const result = buildScheme(parsed.records, { weeks: 5, lessonsPerWeek: 5, halfTermWeek: 3 });
    expect(result.rows.filter(row => row.wk === "3" && row.lsn)).toHaveLength(0);
    expect(result.rows.filter(row => row.strand === HALF_TERM_ROW_LABEL)).toHaveLength(1);
    expect(result.lessonsAvailable).toBe(20);
    expect(result.rows.filter(row => row.lsn)).toHaveLength(20);
  });

  it("marks sub-strands the teacher must check and leaves unreadable cells for the teacher", () => {
    const result = buildScheme(parsed.records, { weeks: 4, lessonsPerWeek: 5, halfTermWeek: null, skipLessons: 29 });
    expect(result.needsChecking).toEqual(["5.1 Data handling"]);
    expect(result.rows[0].subStrand).toContain(CHECK_NOTE);
    expect(result.rows[0].inquiry).toBe(TEACHER_TO_COMPLETE);
    expect(result.rows.every(row => row.resources === "" && row.assessment === "")).toBe(true);
  });

  it("returns no rows when the design is used up", () => {
    expect(buildScheme(parsed.records, { ...options, skipLessons: 500 }).rows).toEqual([]);
  });
});
