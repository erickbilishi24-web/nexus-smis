import { ExtractionError } from "./errors";
import { openZip } from "./zip";

/** Bump when extraction output changes, so unchanged Drive files are re-read once. */
export const PARSER_VERSION = 1;

export const MIME = {
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  googleDoc: "application/vnd.google-apps.document",
  googleSheet: "application/vnd.google-apps.spreadsheet",
} as const;

/** `locator` is what a teacher cites: a PDF page, a Word section, or a sheet row range. */
export type ExtractedPage = { number: number; locator: string; content: string };
export type Format = "pdf" | "docx" | "xlsx";

/** How to obtain readable bytes for a Drive MIME type; null means unsupported. */
export function readPlan(mimeType: string): { format: Format; exportAs?: string } | null {
  if (mimeType === MIME.pdf) return { format: "pdf" };
  if (mimeType === MIME.docx) return { format: "docx" };
  if (mimeType === MIME.xlsx) return { format: "xlsx" };
  // Google Docs are exported as PDF so that they have citable page numbers.
  if (mimeType === MIME.googleDoc) return { format: "pdf", exportAs: MIME.pdf };
  if (mimeType === MIME.googleSheet) return { format: "xlsx", exportAs: MIME.xlsx };
  return null;
}

const MAX_PAGES = 1500;
const MAX_CHUNK = 6000;

const tidy = (text: string) => text.replace(/\u0000/g, "").replace(/[ \t]+/g, " ").replace(/ *\n */g, "\n").replace(/\n{3,}/g, "\n\n").trim();

async function extractPdf(buffer: Buffer): Promise<ExtractedPage[]> {
  const pdfjs: any = await import("pdfjs-dist/legacy/build/pdf.mjs");
  const task = pdfjs.getDocument({ data: new Uint8Array(buffer), useSystemFonts: false, isEvalSupported: false, verbosity: 0 });
  try {
    const doc = await task.promise;
    if (doc.numPages > MAX_PAGES) throw new ExtractionError(`PDF has more than ${MAX_PAGES} pages.`);
    const pages: ExtractedPage[] = [];
    for (let number = 1; number <= doc.numPages; number++) {
      const page = await doc.getPage(number);
      const { items } = await page.getTextContent();
      const text = items.map((item: any) => ("str" in item ? item.str + (item.hasEOL ? "\n" : "") : "")).join("");
      pages.push({ number, locator: `PDF page ${number}`, content: tidy(text) });
      page.cleanup();
    }
    return pages;
  } catch (error) {
    if (error instanceof ExtractionError) throw error;
    if ((error as Error)?.name === "PasswordException") throw new ExtractionError("PDF is password protected.");
    if ((error as Error)?.name === "InvalidPDFException") throw new ExtractionError("PDF is damaged and cannot be opened.");
    throw error;
  } finally {
    await task.destroy();
  }
}

const decodeXml = (value: string) =>
  value.replace(/&(#x[0-9a-fA-F]+|#\d+|amp|lt|gt|quot|apos);/g, (whole, entity: string) => {
    if (entity[0] !== "#") return ({ amp: "&", lt: "<", gt: ">", quot: '"', apos: "'" } as Record<string, string>)[entity];
    const code = entity[1] === "x" ? parseInt(entity.slice(2), 16) : parseInt(entity.slice(1), 10);
    return code <= 0x10ffff ? String.fromCodePoint(code) : whole;
  });

/** Word text in reading order. Table cells are separated with " | " and rows stay on one line. */
function wordText(xml: string): string {
  let out = "";
  let inCell = 0;
  const token = /<w:t(?:\s[^>]*)?>([^<]*)<\/w:t>|<w:tab\/>|<w:br\b[^>]*\/>|<\/w:p>|<w:tc[ >]|<\/w:tc>|<\/w:tr>/g;
  for (let match = token.exec(xml); match; match = token.exec(xml)) {
    const [whole, text] = match;
    if (text !== undefined) out += decodeXml(text);
    else if (whole === "<w:tab/>") out += " ";
    else if (whole.startsWith("<w:br")) out += inCell ? " " : "\n";
    else if (whole === "</w:p>") out += inCell ? " " : "\n";
    else if (whole.startsWith("<w:tc")) inCell++;
    else if (whole === "</w:tc>") { inCell--; out += " | "; }
    else out += "\n";
  }
  return tidy(out);
}

/** Splits at line boundaries, hard-splitting only a line longer than the chunk limit. */
function chunkLines(lines: string[]) {
  const chunks: Array<{ first: number; last: number; content: string }> = [];
  let current: string[] = [];
  let size = 0;
  let first = 0;
  const flush = (last: number) => {
    if (current.join("").trim()) chunks.push({ first, last, content: current.join("\n").trim() });
    current = [];
    size = 0;
  };
  lines.forEach((line, i) => {
    for (let at = 0; at === 0 || at < line.length; at += MAX_CHUNK) {
      const part = line.slice(at, at + MAX_CHUNK);
      if (size + part.length > MAX_CHUNK && current.length) flush(i);
      if (!current.length) first = i;
      current.push(part);
      size += part.length + 1;
    }
  });
  flush(lines.length - 1);
  return chunks;
}

function extractDocx(buffer: Buffer): ExtractedPage[] {
  const xml = openZip(buffer).read("word/document.xml");
  if (xml === null) throw new ExtractionError("Not a Word (.docx) document.");
  // Word files have no fixed pages, so we cite numbered sections instead of inventing page numbers.
  return chunkLines(wordText(xml).split("\n")).map((chunk, i) => ({ number: i + 1, locator: `Word section ${i + 1}`, content: chunk.content }));
}

const attr = (tag: string, name: string) => new RegExp(`\\s${name}="([^"]*)"`).exec(tag)?.[1];
const richText = (xml: string) => Array.from(xml.replace(/<rPh\b[\s\S]*?<\/rPh>/g, "").matchAll(/<t(?:\s[^>]*)?>([^<]*)<\/t>/g), m => decodeXml(m[1])).join("");

function extractXlsx(buffer: Buffer): ExtractedPage[] {
  const zip = openZip(buffer);
  const workbook = zip.read("xl/workbook.xml");
  const rels = zip.read("xl/_rels/workbook.xml.rels");
  if (!workbook || !rels) throw new ExtractionError("Not an Excel (.xlsx) workbook.");
  const shared = Array.from((zip.read("xl/sharedStrings.xml") ?? "").matchAll(/<si>([\s\S]*?)<\/si>/g), m => richText(m[1]));
  const targets = new Map(Array.from(rels.matchAll(/<Relationship\b[^>]*>/g), m => [attr(m[0], "Id"), attr(m[0], "Target")]));
  const pages: ExtractedPage[] = [];
  for (const sheet of Array.from(workbook.matchAll(/<sheet\b[^>]*>/g))) {
    const name = decodeXml(attr(sheet[0], "name") ?? "Sheet");
    const target = targets.get(attr(sheet[0], "r:id")) ?? "";
    const xml = zip.read(target.startsWith("/") ? target.slice(1) : `xl/${target}`) ?? "";
    const rows: Array<{ number: string; text: string }> = [];
    for (const row of Array.from(xml.matchAll(/<row\b([^>]*?)(?:\/>|>([\s\S]*?)<\/row>)/g))) {
      const cells: string[] = [];
      for (const cell of Array.from((row[2] ?? "").matchAll(/<c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g))) {
        const body = cell[2] ?? "";
        const type = attr(cell[1], "t");
        const raw = /<v>([^<]*)<\/v>/.exec(body)?.[1];
        const value = type === "s" ? shared[Number(raw)] ?? "" : type === "inlineStr" ? richText(body) : decodeXml(raw ?? "");
        if (value.trim()) cells.push(value.trim());
      }
      if (cells.length) rows.push({ number: attr(row[1], "r") ?? String(rows.length + 1), text: cells.join(" | ") });
    }
    // One line per row, so chunk indexes map back to row numbers.
    for (const chunk of chunkLines(rows.map(row => row.text.replace(/\s*\n\s*/g, " ")))) {
      pages.push({ number: pages.length + 1, locator: `${name.slice(0, 80)}, rows ${rows[chunk.first].number}-${rows[chunk.last].number}`, content: chunk.content });
      if (pages.length > MAX_PAGES) throw new ExtractionError("Workbook is too large to read.");
    }
  }
  return pages;
}

export async function extractPages(format: Format, buffer: Buffer): Promise<ExtractedPage[]> {
  if (format === "pdf") return extractPdf(buffer);
  return format === "docx" ? extractDocx(buffer) : extractXlsx(buffer);
}
