import { createHash } from "node:crypto";
import { execFile } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { promisify } from "node:util";
import { and, desc, eq } from "drizzle-orm";
import { getDb } from "./db";
import { actorSchoolId, writeAudit } from "./smis";
import { curriculumCache } from "../drizzle/schema";
import { storagePutForSchool } from "./storage";
import { DriveError } from "./drive/errors";
import { getDriveService, missingDriveSettings } from "./drive/runtime";
import { classify, LEARNING_AREAS } from "./drive/classify";

const execFileAsync = promisify(execFile);
const MAX_ARCHIVE_BYTES = 120 * 1024 * 1024;
const MAX_ENTRIES = 500;
const MAX_TEXT_BYTES = 8 * 1024 * 1024;
const SUPPORTED = /\.(docx|pdf|txt|md)$/i;
const KICD_INDEX = "https://kicd.ac.ke/cbc-materials/curriculum-designs/";
const KICD_JUNIOR = "https://kicd.ac.ke/cbc-materials/curriculum-designs/junior-school-designs/";

export type CurriculumLookup = {
  status: "verified" | "upload_required";
  grade: string;
  subject: string;
  sourceDocument: string;
  sourceUrl: string;
  readerUrl: string;
  version: string;
  section: string;
  cacheKey: string;
  message: string;
  content: string | null;
};

type Source = Omit<CurriculumLookup, "status" | "grade" | "subject" | "cacheKey" | "message" | "content"> & { grade: string; subject: string };
const SOURCES: Source[] = [
  { grade: "Grade 7", subject: "CRE", sourceDocument: "Grade 7 Christian Religious Education Curriculum Design", sourceUrl: KICD_INDEX, readerUrl: "https://drive.google.com/file/d/1Vx6Y8lWUiSpWO-MBO58nEOtPlFDM7JA3/preview", version: "KICD online reader · current listing", section: "Grade 7 / Christian Religious Education" },
  { grade: "Grade 7", subject: "Mathematics", sourceDocument: "Grade 7 Mathematics Curriculum Design", sourceUrl: KICD_INDEX, readerUrl: KICD_JUNIOR, version: "KICD junior-school curriculum listing · authorised source required", section: "Grade 7 / Mathematics" },
  { grade: "Grade 8", subject: "English", sourceDocument: "Grade 8 English Curriculum Design", sourceUrl: KICD_INDEX, readerUrl: "https://drive.google.com/file/d/1WmQXD4FTiFrInrCQMu1w-cjmPPaLEvw5/preview", version: "KICD online reader · current listing", section: "Grade 8 / English" },
  { grade: "Grade 9", subject: "Mathematics", sourceDocument: "Grade 9 Mathematics Curriculum Design", sourceUrl: KICD_INDEX, readerUrl: "https://drive.google.com/file/d/1HgntYl8nS1zydy8k00KrjEt_zJiMqISL/preview", version: "KICD online reader · current listing", section: "Grade 9 / Mathematics" },
];

const areaKey = (value: string) => value.toLowerCase().replace(/&/g, " and ").replace(/[^a-z0-9]/g, "");
const canonicalLearningAreaFor = (value: string) => {
  const lower = value.toLowerCase().trim();
  if (/^(cre|christian religious education|christian religious)$/.test(lower)) return "Christian Religious Education";
  if (/^(ire|islamic religious education|islamic religious)$/.test(lower)) return "Islamic Religious Education";
  if (/^(hre|hindu religious education|hindu religious)$/.test(lower)) return "Hindu Religious Education";
  if (/^(agriculture|agriculture nutrition|agriculture and nutrition)$/.test(lower)) return "Agriculture and Nutrition";
  if (/^(math|maths|mathematics|mathematical activities)$/.test(lower)) return "Mathematics";
  if (/^(pe|physical education|physical health|physical and health education)$/.test(lower)) return "Physical Education";
  return LEARNING_AREAS.find(area => areaKey(area) === areaKey(value)) ?? value.trim();
};
const normalizeSubject = (value: string) => {
  const canonical = canonicalLearningAreaFor(value);
  if (canonical === "Christian Religious Education") return "cre";
  if (canonical === "Agriculture and Nutrition") return "agriculture";
  return areaKey(canonical);
};
const normalizeGrade = (value: string) => {
  const lower = value.toLowerCase().replace(/\s+/g, "");
  const pp = lower.match(/pp[12]/);
  if (pp) return pp[0];
  const grade = lower.match(/(?:grade|gr)?(1[0-2]|[1-9])/);
  return grade?.[1] ?? lower.replace(/[^a-z0-9]/g, "");
};
const sourceFor = (grade: string, subject: string) => SOURCES.find(item => normalizeGrade(item.grade) === normalizeGrade(grade) && normalizeSubject(item.subject) === normalizeSubject(subject));
const cacheKeyFor = (grade: string, subject: string) => `kicd:${normalizeGrade(grade)}:${normalizeSubject(subject)}`;

function decodeXml(value: string) {
  return value.replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">\\").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/\s+/g, " ").trim();
}

async function fetchOfficialReader(source: Source): Promise<string | null> {
  const urls = Array.from(new Set([source.readerUrl, source.sourceUrl])).filter(url => url.startsWith("https://"));
  for (const url of urls) {
    const dir = await mkdtemp(`${tmpdir()}/nexus-kicd-`);
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(12000), headers: { Accept: "application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/html,text/plain" } });
      if (!response.ok) continue;
      const buffer = Buffer.from(await response.arrayBuffer());
      const contentType = response.headers.get("content-type")?.toLowerCase() ?? "";
      let content = "";
      if (contentType.includes("pdf") || buffer.subarray(0, 4).toString() === "%PDF") {
        const filePath = `${dir}/curriculum.pdf`;
        await writeFile(filePath, buffer);
        const { stdout } = await execFileAsync("pdftotext", ["-layout", filePath, "-"], { maxBuffer: MAX_TEXT_BYTES });
        content = String(stdout).replace(/\s+/g, " ").trim();
      } else if (contentType.includes("wordprocessingml") || buffer.subarray(0, 2).toString() === "PK") {
        const filePath = `${dir}/curriculum.docx`;
        await writeFile(filePath, buffer);
        const { stdout: xml } = await execFileAsync("unzip", ["-p", filePath, "word/document.xml"], { maxBuffer: MAX_TEXT_BYTES, encoding: "utf8" });
        content = decodeXml(String(xml));
      } else {
        content = decodeXml(buffer.toString("utf8"));
      }
      const normalized = content.toLowerCase();
      const subjectToken = normalizeSubject(source.subject).replace(/[^a-z0-9]/g, "");
      const subjectWords = canonicalLearningAreaFor(source.subject).toLowerCase().split(/\s+/).filter(word => word.length > 3);
      const hasSubject = normalized.includes(subjectToken) || subjectWords.some(word => normalized.includes(word));
      const hasCurriculumSignal = /curriculum|strand|sub-strand|learning outcome|lesson learning outcome|competency/i.test(content);
      if (content.length >= 800 && hasSubject && hasCurriculumSignal) return content.slice(0, MAX_TEXT_BYTES);
    } catch {
      // Official-reader retrieval is best effort; an unavailable reader must not bypass verification.
    } finally {
      await rm(dir, { recursive: true, force: true });
    }
  }
  return null;
}

async function extractEntry(zipPath: string, entry: string): Promise<string> {
  const extension = entry.toLowerCase().split(".").pop();
  if (extension === "docx") {
    const { stdout } = await execFileAsync("unzip", ["-p", zipPath, entry], { maxBuffer: MAX_TEXT_BYTES, encoding: "buffer" });
    const dir = await mkdtemp(`${tmpdir()}/nexus-docx-`);
    try {
      const docxPath = `${dir}/source.docx`;
      await writeFile(docxPath, stdout as Buffer);
      const { stdout: xml } = await execFileAsync("unzip", ["-p", docxPath, "word/document.xml"], { maxBuffer: MAX_TEXT_BYTES, encoding: "utf8" });
      return decodeXml(String(xml));
    } finally { await rm(dir, { recursive: true, force: true }); }
  }
  if (extension === "pdf") {
    const dir = await mkdtemp(`${tmpdir()}/nexus-pdf-`);
    try {
      const pdfPath = `${dir}/source.pdf`;
      const { stdout } = await execFileAsync("unzip", ["-p", zipPath, entry], { maxBuffer: MAX_TEXT_BYTES, encoding: "buffer" });
      await writeFile(pdfPath, stdout as Buffer);
      const { stdout: text } = await execFileAsync("pdftotext", ["-layout", pdfPath, "-"], { maxBuffer: MAX_TEXT_BYTES });
      return text.replace(/\s+/g, " ").trim();
    } finally { await rm(dir, { recursive: true, force: true }); }
  }
  const { stdout } = await execFileAsync("unzip", ["-p", zipPath, entry], { maxBuffer: MAX_TEXT_BYTES, encoding: "utf8" });
  return String(stdout).replace(/\s+/g, " ").trim();
}

function inferGradeAndSubject(entry: string) {
  const normalized = entry.replace(/[_-]+/g, " ");
  const gradeMatch = normalized.match(/(?:grade|gr)\s*(pp\s*[12]|[1-9]|1[0-2])/i);
  const grade = gradeMatch ? gradeMatch[1].replace(/\s+/g, " ").toUpperCase().replace(/^([0-9])$/, "Grade $1") : "";
  const classified = classify(entry, "", "");
  return { grade: classified.grade ?? grade, subject: classified.learningArea ?? "" };
}

export async function uploadCurriculumArchive(input: { fileName: string; mimeType: string; base64: string }, userId: number) {
  const schoolId = await actorSchoolId(userId);
  const raw = input.base64.replace(/^data:[^;]+;base64,/, "");
  const buffer = Buffer.from(raw, "base64");
  if (!buffer.length || buffer.length > MAX_ARCHIVE_BYTES) throw new Error("CURRICULUM_ARCHIVE_TOO_LARGE");
  if (!input.fileName.toLowerCase().endsWith(".zip") || !["application/zip", "application/x-zip-compressed", "application/octet-stream"].includes(input.mimeType)) throw new Error("CURRICULUM_ARCHIVE_FORMAT_UNSUPPORTED");
  const dir = await mkdtemp(`${tmpdir()}/nexus-curriculum-`);
  const zipPath = `${dir}/curriculum.zip`;
  try {
    await writeFile(zipPath, buffer);
    const { stdout: listing } = await execFileAsync("unzip", ["-Z1", zipPath], { maxBuffer: 2 * 1024 * 1024 });
    const entries = listing.split(/\r?\n/).filter(entry => entry && SUPPORTED.test(entry) && !entry.endsWith("/") && !entry.startsWith("/") && !entry.split("/").includes(".."));
    if (!entries.length) throw new Error("CURRICULUM_ARCHIVE_EMPTY");
    if (entries.length > MAX_ENTRIES) throw new Error("CURRICULUM_ARCHIVE_TOO_MANY_FILES");
    const db = await getDb();
    if (!db) throw new Error("DATABASE_UNAVAILABLE");
    const archiveHash = createHash("sha256").update(buffer).digest("hex");
    const existing = await db.select({ archiveFileName: curriculumCache.archiveFileName, archiveStorageKey: curriculumCache.archiveStorageKey, archiveStorageUrl: curriculumCache.archiveStorageUrl }).from(curriculumCache).where(and(eq(curriculumCache.schoolId, schoolId), eq(curriculumCache.archiveSha256, archiveHash))).limit(1);
    if (existing.length) return { ok: true, alreadyImported: true, archiveFileName: existing[0].archiveFileName, archiveStorageKey: existing[0].archiveStorageKey, archiveStorageUrl: existing[0].archiveStorageUrl, imported: [] };
    const uploaded = await storagePutForSchool(schoolId, `curriculum/${input.fileName}`, buffer, "application/zip");
    const imported: Array<{ fileName: string; grade: string; subject: string; characters: number }> = [];
    for (const entry of entries) {
      const content = (await extractEntry(zipPath, entry)).slice(0, MAX_TEXT_BYTES);
      if (!content) continue;
      const inferred = inferGradeAndSubject(entry);
      const official = sourceFor(inferred.grade, inferred.subject);
      await db.insert(curriculumCache).values({
        schoolId, uploadedByUserId: userId, archiveFileName: input.fileName, archiveStorageKey: uploaded.key, archiveStorageUrl: uploaded.url, archiveSha256: archiveHash, relativePath: entry,
        grade: inferred.grade || null, learningArea: inferred.subject || null, sourceDocument: official?.sourceDocument ?? entry, sourceUrl: official?.sourceUrl ?? KICD_INDEX, readerUrl: official?.readerUrl ?? KICD_JUNIOR, version: `Authorised upload · ${new Date().toISOString().slice(0, 10)}`, section: official?.section ?? entry, contentText: content,
      });
      imported.push({ fileName: entry, grade: inferred.grade, subject: inferred.subject, characters: content.length });
    }
    if (!imported.length) throw new Error("CURRICULUM_ARCHIVE_NO_TEXT");
    await writeAudit(userId, "ai.curriculum_upload", "curriculum_cache", null, { fileName: input.fileName, archiveHash, files: imported.length });
    return { ok: true, archiveFileName: input.fileName, archiveStorageKey: uploaded.key, archiveStorageUrl: uploaded.url, imported };
  } finally { await rm(dir, { recursive: true, force: true }); }
}

export async function listCurriculumCache(userId: number) {
  const schoolId = await actorSchoolId(userId);
  const db = await getDb();
  if (!db) return [];
  return db.select({ id: curriculumCache.id, archiveFileName: curriculumCache.archiveFileName, relativePath: curriculumCache.relativePath, grade: curriculumCache.grade, learningArea: curriculumCache.learningArea, sourceDocument: curriculumCache.sourceDocument, version: curriculumCache.version, archiveStorageUrl: curriculumCache.archiveStorageUrl, createdAt: curriculumCache.createdAt }).from(curriculumCache).where(eq(curriculumCache.schoolId, schoolId)).orderBy(desc(curriculumCache.createdAt)).limit(500);
}

export const driveLearningAreaFor = (subject: string) => canonicalLearningAreaFor(subject);

async function lookupDriveCurriculum(grade: string, subject: string, query: string | undefined, userId: number, schoolId: number): Promise<CurriculumLookup | null> {
  if (missingDriveSettings().length) return null;
  try {
    const result = await getDriveService().retrieve({ userId, schoolId }, { grade, learningArea: driveLearningAreaFor(subject), query });
    if (!result.found || !result.documents.length) return null;
    let passages = result.passages;
    if (!passages.length) {
      const first = result.documents[0];
      const readable = await getDriveService().readDocument({ userId, schoolId }, first.id, 1);
      passages = readable.pages.map(page => ({ documentId: first.id, documentName: readable.name, page: page.number, locator: page.locator, content: page.content }));
    }
    const content = passages.map(page => `[${page.documentName} · ${page.locator}]\n${page.content}`).join("\n\n").slice(0, MAX_TEXT_BYTES);
    if (!content.trim()) return null;
    const first = result.documents[0];
    return {
      status: "verified",
      grade,
      subject,
      sourceDocument: first.name,
      sourceUrl: first.webViewLink ?? KICD_INDEX,
      readerUrl: first.webViewLink ?? KICD_INDEX,
      version: `Google Drive indexed revision ${first.revisionId}`,
      section: `${grade} / ${subject} · school-scoped Google Drive`,
      cacheKey: `drive:${normalizeGrade(grade)}:${normalizeSubject(subject)}`,
      message: `Verified from the school-scoped Google Drive document ${first.name}. ${result.message}`.trim(),
      content,
    };
  } catch (error) {
    // Drive is optional. A disconnected, expired, or temporarily unavailable account must not interrupt the authorised-cache workflow.
    if (!(error instanceof DriveError)) console.warn("[Teaching Documents] Google Drive lookup unavailable; using authorised curriculum cache.", error);
    return null;
  }
}

export async function lookupKicdCurriculum(grade: string, subject: string, userId?: number, query?: string): Promise<CurriculumLookup> {
  const selected = sourceFor(grade, subject) ?? { grade, subject, sourceDocument: "Matching KICD curriculum design", sourceUrl: KICD_INDEX, readerUrl: KICD_JUNIOR, version: "Not resolved", section: `${grade} / ${subject}` };
  const cacheKey = cacheKeyFor(selected.grade, selected.subject);
  if (userId) {
    const schoolId = await actorSchoolId(userId);
    const drive = await lookupDriveCurriculum(selected.grade, selected.subject, query?.trim() || undefined, userId, schoolId);
    if (drive) return drive;
    const db = await getDb();
    if (db) {
      const candidates = await db.select().from(curriculumCache).where(eq(curriculumCache.schoolId, schoolId)).orderBy(desc(curriculumCache.createdAt)).limit(500);
      const rows = candidates.filter(row => normalizeGrade(row.grade ?? "") === normalizeGrade(selected.grade) && normalizeSubject(row.learningArea ?? "") === normalizeSubject(selected.subject)).slice(0, 10);
      if (rows.length) {
        return { status: "verified", ...selected, sourceDocument: rows[0].sourceDocument, sourceUrl: rows[0].sourceUrl, readerUrl: rows[0].readerUrl, version: rows[0].version, section: rows[0].section, cacheKey, content: rows.map(row => row.contentText).join("\n\n"), message: `Verified from ${rows[0].archiveFileName}; indexed content is school-scoped and retained with its curriculum archive.` };
      }
    }
  }
  if (userId) {
    const officialContent = await fetchOfficialReader(selected);
    if (officialContent) {
      return { status: "verified", ...selected, cacheKey, content: officialContent, message: `Verified by automatically reading the official KICD curriculum design for ${selected.grade} ${selected.subject}.` };
    }
  }
  return { status: "upload_required", ...selected, cacheKey, content: null, message: "NEXUS automatically checked the official KICD curriculum reader, but no usable curriculum text was available. Generation remains safely paused until the authorised curriculum design is available; Upload the authorised curriculum design ZIP through the Super Admin library if automatic reading is unavailable." };
}
