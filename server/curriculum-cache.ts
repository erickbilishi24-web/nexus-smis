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
import { validateCurriculumText } from "../shared/curriculum-source";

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
  { grade: "Grade 8", subject: "English", sourceDocument: "Grade 8 English Curriculum Design", sourceUrl: KICD_INDEX, readerUrl: "https://drive.google.com/file/d/1WmQXD4FTiFrInrCQMu1w-cjmPPaLEvw5/preview", version: "KICD online reader · current listing", section: "Grade 8 / English" },
  { grade: "Grade 9", subject: "Mathematics", sourceDocument: "Grade 9 Mathematics Curriculum Design", sourceUrl: KICD_INDEX, readerUrl: "https://drive.google.com/file/d/1HgntYl8nS1zydy8k00KrjEt_zJiMqISL/preview", version: "KICD online reader · current listing", section: "Grade 9 / Mathematics" },
];

export const normalizeSubject = (value: string) => {
  const lower = value.toLowerCase().trim();
  if (/^(cre|christian religious education|christian religious)$/.test(lower)) return "cre";
  if (/^agriculture and nutrition$/.test(lower)) return "agriculture";
  return lower.replace(/[^a-z0-9]/g, "");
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
  return value.replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/\s+/g, " ").trim();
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
  const known = ["Christian Religious Education", "CRE", "English", "Mathematics", "Kiswahili", "Integrated Science", "Social Studies", "Agriculture", "Pre-Technical Studies", "Creative Arts and Sports", "Business Studies", "Biology", "Chemistry", "Physics"];
  const subject = known.find(item => item.length <= 3 ? new RegExp(`\\b${item.toLowerCase()}\\b`).test(normalized.toLowerCase()) : normalized.toLowerCase().includes(item.toLowerCase())) ?? "";
  return { grade, subject };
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
    const skipped: Array<{ fileName: string; reason: string }> = [];
    for (const entry of entries) {
      const content = (await extractEntry(zipPath, entry)).slice(0, MAX_TEXT_BYTES);
      if (!content) continue;
      const check = validateCurriculumText(content);
      if (!check.ok) { skipped.push({ fileName: entry, reason: check.message }); continue; }
      const inferred = inferGradeAndSubject(entry);
      const official = sourceFor(inferred.grade, inferred.subject);
      await db.insert(curriculumCache).values({
        schoolId, uploadedByUserId: userId, archiveFileName: input.fileName, archiveStorageKey: uploaded.key, archiveStorageUrl: uploaded.url, archiveSha256: archiveHash, relativePath: entry,
        grade: inferred.grade || null, learningArea: inferred.subject || null, sourceDocument: official?.sourceDocument ?? entry, sourceUrl: official?.sourceUrl ?? KICD_INDEX, readerUrl: official?.readerUrl ?? KICD_JUNIOR, version: `Authorised upload · ${new Date().toISOString().slice(0, 10)}`, section: official?.section ?? entry, contentText: content,
      });
      imported.push({ fileName: entry, grade: inferred.grade, subject: inferred.subject, characters: content.length });
    }
    if (!imported.length) throw new Error(skipped.length ? "CURRICULUM_ARCHIVE_NO_VALID_TEXT" : "CURRICULUM_ARCHIVE_NO_TEXT");
    await writeAudit(userId, "ai.curriculum_upload", "curriculum_cache", null, { fileName: input.fileName, archiveHash, files: imported.length, skipped: skipped.length });
    return { ok: true, archiveFileName: input.fileName, archiveStorageKey: uploaded.key, archiveStorageUrl: uploaded.url, imported, skipped };
  } finally { await rm(dir, { recursive: true, force: true }); }
}

export async function listCurriculumCache(userId: number) {
  const schoolId = await actorSchoolId(userId);
  const db = await getDb();
  if (!db) return [];
  return db.select({ id: curriculumCache.id, archiveFileName: curriculumCache.archiveFileName, relativePath: curriculumCache.relativePath, grade: curriculumCache.grade, learningArea: curriculumCache.learningArea, sourceDocument: curriculumCache.sourceDocument, version: curriculumCache.version, archiveStorageUrl: curriculumCache.archiveStorageUrl, createdAt: curriculumCache.createdAt }).from(curriculumCache).where(eq(curriculumCache.schoolId, schoolId)).orderBy(desc(curriculumCache.createdAt)).limit(500);
}

export const driveLearningAreaFor = (subject: string) => subject.trim().toLowerCase() === "cre" ? "Christian Religious Education" : subject.trim();

/** A Drive document was found but its text is not usable curriculum content. */
type DriveRejected = { rejected: string };

async function lookupDriveCurriculum(grade: string, subject: string, query: string | undefined, userId: number, schoolId: number): Promise<CurriculumLookup | DriveRejected | null> {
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
    const check = validateCurriculumText(content);
    if (!check.ok) {
      console.warn(`[Teaching Documents] Google Drive document "${first.name}" was found but rejected as a curriculum source (${check.reason}).`);
      return { rejected: `The Google Drive document "${first.name}" was found, but its text is not usable. ${check.message}` };
    }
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
  let rejectedNote = "";
  if (userId) {
    const schoolId = await actorSchoolId(userId);
    const drive = await lookupDriveCurriculum(selected.grade, selected.subject, query?.trim() || undefined, userId, schoolId);
    if (drive && "status" in drive) return drive;
    if (drive) rejectedNote = drive.rejected;
    const db = await getDb();
    if (db) {
      const candidates = await db.select().from(curriculumCache).where(and(eq(curriculumCache.schoolId, schoolId), eq(curriculumCache.grade, selected.grade))).orderBy(desc(curriculumCache.createdAt)).limit(100);
      const rows = candidates.filter(row => normalizeSubject(row.learningArea ?? "") === normalizeSubject(selected.subject)).slice(0, 10);
      // Stored text that is web-page code (for example from an earlier bad import) is ignored, never served as curriculum.
      const usable = rows.filter(row => validateCurriculumText(row.contentText).ok);
      if (usable.length) {
        return { status: "verified", ...selected, sourceDocument: usable[0].sourceDocument, sourceUrl: usable[0].sourceUrl, readerUrl: usable[0].readerUrl, version: usable[0].version, section: usable[0].section, cacheKey, content: usable.map(row => row.contentText).join("\n\n"), message: `Verified from ${usable[0].archiveFileName}; indexed content is school-scoped and retained with its curriculum archive.` };
      }
      if (rows.length && !rejectedNote) {
        const firstCheck = validateCurriculumText(rows[0].contentText);
        rejectedNote = `Stored curriculum text for ${selected.grade} ${selected.subject} was found, but it is not usable. ${firstCheck.ok ? "" : firstCheck.message}`.trim();
      }
    }
  }
  const baseMessage = "The official KICD reader is identified, but its document text is not available for permitted server extraction. Upload the authorised curriculum design ZIP to verify this document before generation.";
  return { status: "upload_required", ...selected, cacheKey, content: null, message: rejectedNote ? `${rejectedNote} Upload the authorised curriculum design ZIP to verify this document before generation.` : baseMessage };
}
