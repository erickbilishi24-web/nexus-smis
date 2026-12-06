import { describe, expect, it } from "vitest";
import { validateCurriculumText } from "../shared/curriculum-source";

const validDesign = `Strand 1.0 Numbers. Sub Strand 1.1 Whole Numbers. Specific Learning Outcomes: By the end of the sub strand, the learner should be able to read and write numbers in symbols and words up to 1,000,000,000. Suggested Learning Experiences: learners use place value charts and digital devices to read, write and order whole numbers. Key Inquiry Question: Why do we need to read and write numbers?`;

const wordPressPage = `Junior School Designs : Kenya Institute of Curriculum Development --> img:is([sizes=auto i],[sizes^="auto," i]){contain-intrinsic-size:3000px 1500px} .wp-block-button__link{color:#fff;background-color:#32373c;border-radius:9999px} body .kicd-hub .kh-hero { padding: 42px 38px !important; } #kicd-hi-library .khil-card { display: flex !important; }`;

describe("curriculum source validation", () => {
  it("accepts curriculum design text with strands, outcomes and experiences", () => {
    expect(validateCurriculumText(validDesign)).toEqual({ ok: true });
  });

  it("accepts set notation without mistaking it for code", () => {
    expect(validateCurriculumText(`${validDesign} Learners list sets such as {1, 2, 3} and {2, 4, 6}.`)).toEqual({ ok: true });
  });

  it("rejects a saved KICD web page full of CSS", () => {
    const result = validateCurriculumText(wordPressPage.repeat(3));
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.reason).toBe("markup");
  });

  it("rejects HTML tags and script text", () => {
    const result = validateCurriculumText(`<html><head><style>.a{color:red}</style></head><body>${validDesign}</body></html>`);
    expect(result.ok).toBe(false);
  });

  it("rejects text with no curriculum structure", () => {
    const result = validateCurriculumText("This is a long paragraph about school sports day and the arrangements for the term. ".repeat(6));
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.reason).toBe("no_structure");
  });

  it("rejects empty and very short text", () => {
    for (const value of ["", "   ", null, undefined, "Strand and learning outcomes"]) {
      const result = validateCurriculumText(value);
      expect(result.ok).toBe(false);
      if (!result.ok) expect(result.reason).toBe("too_short");
    }
  });
});
