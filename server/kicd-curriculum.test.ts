import { describe, expect, it } from "vitest";
import { lookupKicdCurriculum } from "./kicd-curriculum";
import { driveLearningAreaFor } from "./curriculum-cache";

describe("KICD curriculum source registry", () => {
  it("maps Teaching Documents aliases to Drive canonical learning areas", () => {
    expect(driveLearningAreaFor("CRE")).toBe("Christian Religious Education");
    expect(driveLearningAreaFor(" Agriculture and Nutrition ")).toBe("Agriculture and Nutrition");
  });

  it.each([
    ["Grade 7", "CRE", "kicd:7:cre", "Grade 7 Christian Religious Education Curriculum Design"],
    ["Grade 7", "Mathematics", "kicd:7:mathematics", "Grade 7 Mathematics Curriculum Design"],
    ["Grade 8", "English", "kicd:8:english", "Grade 8 English Curriculum Design"],
    ["Grade 9", "Mathematics", "kicd:9:mathematics", "Grade 9 Mathematics Curriculum Design"],
  ])("keeps official metadata for %s %s", async (grade, subject, cacheKey, sourceDocument) => {
    const result = await lookupKicdCurriculum(grade, subject);
    expect(result.status).toBe("upload_required");
    expect(result.cacheKey).toBe(cacheKey);
    expect(result.sourceDocument).toBe(sourceDocument);
    expect(result.readerUrl).toMatch(subject === "Mathematics" && grade === "Grade 7" ? /kicd\.ac\.ke/ : /drive\.google\.com\/file\/d\//);
    expect(result.content).toBeNull();
  });

  it("fails closed for an unsupported grade and learning area", async () => {
    const result = await lookupKicdCurriculum("Grade 12", "History");
    expect(result.status).toBe("upload_required");
    expect(result.cacheKey).toBe("kicd:12:history");
    expect(result.content).toBeNull();
    expect(result.message).toContain("Upload the authorised curriculum design ZIP");
  });
});
