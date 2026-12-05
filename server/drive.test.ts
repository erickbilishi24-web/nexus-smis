import { PDFDocument, StandardFonts } from "pdf-lib";
import { describe, expect, it } from "vitest";
import { classify } from "./drive/classify";
import { extractPages, MIME } from "./drive/extract";
import { createGoogleClient, DRIVE_SCOPE, FOLDER_MIME } from "./drive/google";
import { openToken, sealToken, signState, verifyState } from "./drive/secrets";
import { createDriveService, type Actor } from "./drive/service";
import type { Connection, DriveDocument, DriveStore, Source } from "./drive/store";

// ---------- file fixtures ----------
async function pdf(pageTexts: string[]) {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (const text of pageTexts) {
    const page = doc.addPage();
    if (text) page.drawText(text, { x: 40, y: 700, size: 12, font });
  }
  return Buffer.from(await doc.save());
}

/** Uncompressed ZIP, enough for the Office reader (CRC is not checked by it). */
function zip(files: Record<string, string>) {
  const locals: Buffer[] = [];
  const central: Buffer[] = [];
  let offset = 0;
  for (const [name, text] of Object.entries(files)) {
    const n = Buffer.from(name);
    const data = Buffer.from(text);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(n.length, 26);
    const entry = Buffer.alloc(46);
    entry.writeUInt32LE(0x02014b50, 0);
    entry.writeUInt32LE(data.length, 20);
    entry.writeUInt32LE(data.length, 24);
    entry.writeUInt16LE(n.length, 28);
    entry.writeUInt32LE(offset, 42);
    locals.push(local, n, data);
    central.push(entry, n);
    offset += 30 + n.length + data.length;
  }
  const directory = Buffer.concat(central);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(central.length / 2, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, directory, end]);
}

// ---------- in-memory store with the same visibility rules ----------
function memoryStore(): DriveStore {
  let next = 1;
  let connections: Connection[] = [];
  let sources: Source[] = [];
  let documents: DriveDocument[] = [];
  let revisions: Array<{ id: number; documentId: number; fingerprint: string; pages: Array<{ number: number; locator: string; content: string }> }> = [];
  const purge = (ids: number[]) => {
    const docIds = documents.filter(d => ids.includes(d.sourceId)).map(d => d.id);
    revisions = revisions.filter(r => !docIds.includes(r.documentId));
    documents = documents.filter(d => !docIds.includes(d.id));
    sources = sources.filter(s => !ids.includes(s.id));
  };
  return {
    async getConnection(schoolId, userId) { return connections.find(c => c.schoolId === schoolId && c.userId === userId) ?? null; },
    async saveConnection(input) {
      const found = connections.find(c => c.schoolId === input.schoolId && c.userId === input.userId);
      if (found) Object.assign(found, input, { status: "active" });
      else connections.push({ ...input, id: next++, status: "active" });
    },
    async setConnectionStatus(id, status) { connections.find(c => c.id === id)!.status = status; },
    async deleteConnection(id) { purge(sources.filter(s => s.connectionId === id).map(s => s.id)); connections = connections.filter(c => c.id !== id); },
    async listSources(connectionId) { return sources.filter(s => s.connectionId === connectionId); },
    async getSource(id) { return sources.find(s => s.id === id) ?? null; },
    async addSource(input) { sources.push({ ...input, id: next++, sharedWithSchool: false, lastSyncedAt: null }); },
    async updateSource(id, patch) { Object.assign(sources.find(s => s.id === id)!, patch); },
    async deleteSource(id) { purge([id]); },
    async listDocuments(sourceId) { return documents.filter(d => d.sourceId === sourceId).map(d => ({ ...d })); },
    async createDocument(input) {
      const doc: DriveDocument = { ...input, id: next++, fingerprint: null, status: "pending", statusDetail: null, grade: null, learningArea: null, manualClassification: false, currentRevisionId: null, pageCount: 0, removed: false };
      documents.push(doc);
      return { ...doc };
    },
    async updateDocument(id, patch) { Object.assign(documents.find(d => d.id === id)!, patch); },
    async saveRevision(documentId, revision) {
      let found = revisions.find(r => r.documentId === documentId && r.fingerprint === revision.fingerprint);
      if (!found) { found = { id: next++, documentId, fingerprint: revision.fingerprint, pages: revision.pages }; revisions.push(found); }
      return { id: found.id, pageCount: found.pages.length };
    },
    async visibleDocuments(schoolId, userId) {
      return documents.filter(d => d.schoolId === schoolId && !d.removed && (d.ownerUserId === userId || sources.find(s => s.id === d.sourceId)!.sharedWithSchool));
    },
    async searchPages(ids, terms, limit) {
      return revisions.filter(r => ids.includes(r.id)).flatMap(r => r.pages.map(p => ({ ...p, revisionId: r.id }))).filter(p => terms.every(t => p.content.toLowerCase().includes(t))).slice(0, limit);
    },
    async getPages(revisionId, from, limit) {
      return (revisions.find(r => r.id === revisionId)?.pages ?? []).filter(p => p.number >= from).slice(0, limit).map(p => ({ ...p, revisionId }));
    },
  };
}

// ---------- fake Google HTTP endpoints ----------
type FakeFile = { id: string; name: string; mimeType: string; parent: string; bytes?: Buffer; version: number; failing?: boolean };
function fakeGoogle(files: FakeFile[]) {
  const log: string[] = [];
  const state = { revoked: false, email: "teacher@example.org" };
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  const meta = (f: FakeFile) => ({ id: f.id, name: f.name, mimeType: f.mimeType, modifiedTime: `2026-01-0${f.version}T00:00:00Z`, md5Checksum: f.bytes && !f.mimeType.startsWith("application/vnd.google-apps") ? `md5-${f.id}-${f.version}` : undefined, size: String(f.bytes?.length ?? 0), trashed: false });
  const fetchImpl = (async (input: any, init?: any) => {
    const url = new URL(String(input));
    log.push(url.pathname + url.search);
    if (url.pathname === "/token") {
      if (state.revoked) return json({ error: "invalid_grant" }, 400);
      return json({ access_token: "access", refresh_token: "refresh-secret", scope: DRIVE_SCOPE });
    }
    if (url.pathname === "/revoke") return json({});
    if (init?.headers?.authorization !== "Bearer access") return json({}, 401);
    const path = url.pathname.replace("/drive/v3", "");
    if (path === "/about") return json({ user: { emailAddress: state.email } });
    if (path === "/files") {
      const parent = /^'([^']+)' in parents/.exec(url.searchParams.get("q")!)?.[1];
      return json({ files: files.filter(f => f.parent === parent).map(meta) });
    }
    const [, , id, action] = path.split("/");
    const file = files.find(f => f.id === id);
    if (!file) return json({}, 404);
    if (action === "export" || url.searchParams.get("alt") === "media") {
      if (file.failing) return json({}, 500);
      return new Response(new Uint8Array(file.bytes!));
    }
    return json(meta(file));
  }) as typeof fetch;
  return { fetchImpl, log, state, downloads: () => log.filter(l => l.includes("alt=media") || l.includes("/export")).length };
}

async function setup() {
  const files: FakeFile[] = [
    { id: "folder1", name: "KICD designs", mimeType: FOLDER_MIME, parent: "root", version: 1 },
    { id: "pdf1", name: "Grade-7-English-Design.pdf", mimeType: MIME.pdf, parent: "folder1", version: 1, bytes: await pdf(["English Grade 7 curriculum design", "Strand 1.0 Listening and Speaking: polite language"]) },
    { id: "gdoc1", name: "Grade 8 Mathematics", mimeType: MIME.googleDoc, parent: "folder1", version: 1, bytes: await pdf(["Numbers and place value for learners"]) },
    { id: "img1", name: "photo.png", mimeType: "image/png", parent: "folder1", version: 1, bytes: Buffer.from("x") },
  ];
  const google = fakeGoogle(files);
  const config = { clientId: "id", clientSecret: "secret", redirectUri: "https://school.example/api/drive/callback" };
  const store = memoryStore();
  const service = createDriveService({ store, google: createGoogleClient(config, google.fetchImpl), config, encryptionKey: Buffer.alloc(32, 7), stateSecret: "state-secret", audit: async () => {} });
  const connect = async (actor: Actor) => {
    const start = service.startConnect(actor);
    await service.finishConnect(actor, { code: "code", state: new URL(start.url).searchParams.get("state")!, nonce: start.nonce, codeVerifier: start.codeVerifier });
  };
  return { files, google, store, service, connect };
}

const teacher: Actor = { userId: 10, schoolId: 1 };
const colleague: Actor = { userId: 11, schoolId: 1 };
const outsider: Actor = { userId: 20, schoolId: 2 };

async function synced() {
  const context = await setup();
  await context.connect(teacher);
  const source = await context.service.addSource(teacher, "folder1");
  const result = await context.service.sync(teacher, source.id);
  return { ...context, source, result };
}

describe("Drive security", () => {
  it("binds encrypted tokens to their school and user", () => {
    const key = Buffer.alloc(32, 1);
    const sealed = sealToken("refresh", key, "school:1:user:10");
    expect(sealed.includes("refresh")).toBe(false);
    expect(openToken(sealed, key, "school:1:user:10")).toBe("refresh");
    expect(() => openToken(sealed, key, "school:2:user:10")).toThrow("cannot be decrypted");
  });

  it("rejects tampered or expired OAuth state", () => {
    const state = signState({ userId: 1, schoolId: 1, nonce: "n", expiresAt: 1000 }, "s");
    expect(verifyState(state, "s", 999).userId).toBe(1);
    expect(() => verifyState(state, "s", 1001)).toThrow("expired");
    expect(() => verifyState(state, "other", 999)).toThrow("invalid");
    expect(() => verifyState(`x${state}`, "s", 999)).toThrow("invalid");
  });

  it("refuses a sign-in finished by another user, school or browser", async () => {
    const { service } = await setup();
    const start = service.startConnect(teacher);
    const input = { code: "c", state: new URL(start.url).searchParams.get("state")!, nonce: start.nonce, codeVerifier: start.codeVerifier };
    await expect(service.finishConnect(colleague, input)).rejects.toThrow("different session");
    await expect(service.finishConnect({ userId: 10, schoolId: 2 }, input)).rejects.toThrow("different session");
    await expect(service.finishConnect(teacher, { ...input, nonce: "wrong" })).rejects.toThrow("different session");
    expect(new URL(start.url).searchParams.get("scope")).toBe(DRIVE_SCOPE);
  });

  it("keeps documents private to the owner until shared, and never crosses schools", async () => {
    const { service, connect, source } = await synced();
    const documentId = (await service.documents(teacher))[0].id;
    await connect(colleague);
    expect(await service.documents(colleague)).toHaveLength(0);
    await expect(service.readDocument(colleague, documentId, 1)).rejects.toThrow("not available");
    await expect(service.sync(colleague, source.id)).rejects.toThrow("not available");
    await expect(service.removeSource(colleague, source.id)).rejects.toThrow("not available");
    await expect(service.setSharing(colleague, source.id, true)).rejects.toThrow("not available");

    await service.setSharing(teacher, source.id, true);
    expect((await service.documents(colleague)).length > 0).toBe(true);
    await expect(service.setClassification(colleague, documentId, "Grade 9", "English")).rejects.toThrow("owner");
    expect(await service.documents(outsider)).toHaveLength(0);
    await expect(service.readDocument(outsider, documentId, 1)).rejects.toThrow("not available");
    expect((await service.retrieve(outsider, { grade: "Grade 7", learningArea: "English" })).found).toBe(false);
    // The same person switched to another school sees nothing from the first one.
    expect(await service.documents({ userId: 10, schoolId: 2 })).toHaveLength(0);
  });

  it("does not allow query injection through a folder id", async () => {
    const { service } = await synced();
    await expect(service.browse(teacher, "x' or name contains 'a")).rejects.toThrow("not valid");
  });
});

describe("Drive reading and synchronisation", () => {
  it("reads PDF and Google Docs files and cites the page", async () => {
    const { service, result } = await synced();
    expect(result).toMatchObject({ total: 3, indexed: 2, unsupported: 1, remaining: 0 });
    const found = await service.retrieve(teacher, { grade: "Grade 7", learningArea: "English", query: "listening speaking" });
    expect(found.found).toBe(true);
    expect(found.passages[0]).toMatchObject({ documentName: "Grade-7-English-Design.pdf", page: 2, locator: "PDF page 2" });
    expect((await service.retrieve(teacher, { grade: "Grade 8", learningArea: "Mathematics" })).documents).toHaveLength(1);
  });

  it("reports missing content instead of inventing it", async () => {
    const { service } = await synced();
    const missing = await service.retrieve(teacher, { grade: "Grade 9", learningArea: "Biology" });
    expect(missing.found).toBe(false);
    expect(missing.passages).toHaveLength(0);
    expect(missing.message).toContain("No readable Grade 9 Biology document");
  });

  it("reuses unchanged files and picks up updates and deletions", async () => {
    const { service, google, files, source } = await synced();
    const before = google.downloads();
    expect(await service.sync(teacher, source.id)).toMatchObject({ indexed: 0, unchanged: 2 });
    expect(google.downloads()).toBe(before);

    const file = files.find(f => f.id === "pdf1")!;
    file.version = 2;
    file.bytes = await pdf(["Revised design: oral narratives"]);
    expect(await service.sync(teacher, source.id)).toMatchObject({ indexed: 1, unchanged: 1 });
    const found = await service.retrieve(teacher, { grade: "Grade 7", learningArea: "English", query: "narratives" });
    expect(found.passages).toHaveLength(1);
    expect((await service.retrieve(teacher, { grade: "Grade 7", learningArea: "English", query: "polite" })).passages).toHaveLength(0);

    files.splice(files.indexOf(file), 1);
    expect(await service.sync(teacher, source.id)).toMatchObject({ removed: 1 });
    expect((await service.retrieve(teacher, { grade: "Grade 7", learningArea: "English" })).found).toBe(false);
  });

  it("reads in batches and retries a failed download later without blocking others", async () => {
    const { service, connect, files } = await setup();
    await connect(teacher);
    const source = await service.addSource(teacher, "folder1");
    files.find(f => f.id === "pdf1")!.failing = true;
    const first = await service.sync(teacher, source.id, { batchSize: 1 });
    expect(first).toMatchObject({ indexed: 0, remaining: 1 });
    expect(first.errors).toHaveLength(1);
    const second = await service.sync(teacher, source.id, { batchSize: 1, skip: ["pdf1"] });
    expect(second).toMatchObject({ indexed: 1, remaining: 0 });
    files.find(f => f.id === "pdf1")!.failing = false;
    expect(await service.sync(teacher, source.id)).toMatchObject({ indexed: 1 });
  });

  it("marks damaged and scanned files without presenting text", async () => {
    const { service, files, source } = await synced();
    files.push({ id: "bad", name: "broken.pdf", mimeType: MIME.pdf, parent: "folder1", version: 1, bytes: Buffer.from("not a pdf") });
    files.push({ id: "scan", name: "scan.pdf", mimeType: MIME.pdf, parent: "folder1", version: 1, bytes: await pdf([""]) });
    await service.sync(teacher, source.id);
    const documents = await service.documents(teacher);
    expect(documents.find(d => d.name === "broken.pdf")!.status).toBe("failed");
    expect(documents.find(d => d.name === "scan.pdf")!.status).toBe("no_text");
  });

  it("flags revoked access and purges indexed text on disconnect", async () => {
    const { service, google } = await synced();
    google.state.revoked = true;
    await expect(service.browse(teacher, "root")).rejects.toThrow("Connect Google Drive again");
    expect((await service.status(teacher)).needsReconnect).toBe(true);
    await service.disconnect(teacher);
    expect((await service.status(teacher)).connected).toBe(false);
    expect(await service.documents(teacher)).toHaveLength(0);
  });

  it("drops the old account's content when a different Google account connects", async () => {
    const { service, google, connect } = await synced();
    google.state.email = "other@example.org";
    await connect(teacher);
    expect(await service.documents(teacher)).toHaveLength(0);
  });
});

describe("Office extraction and classification", () => {
  it("reads Word paragraphs and tables in order", async () => {
    const xml = "<w:document><w:body><w:p><w:r><w:t>Scheme &amp; plan</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>Strand</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Reading</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>";
    const pages = await extractPages("docx", zip({ "word/document.xml": xml }));
    expect(pages[0].locator).toBe("Word section 1");
    expect(pages[0].content).toContain("Scheme & plan");
    expect(pages[0].content).toContain("Strand | Reading |");
  });

  it("reads Excel sheets with row references", async () => {
    const pages = await extractPages("xlsx", zip({
      "xl/workbook.xml": '<workbook><sheets><sheet name="Term 1" sheetId="1" r:id="rId1"/></sheets></workbook>',
      "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
      "xl/sharedStrings.xml": "<sst><si><t>Strand</t></si></sst>",
      "xl/worksheets/sheet1.xml": '<worksheet><sheetData><row r="3"><c r="A3" t="s"><v>0</v></c><c r="B3" s="1"/><c r="C3"><v>12</v></c></row></sheetData></worksheet>',
    }));
    expect(pages[0]).toMatchObject({ locator: "Term 1, rows 3-3", content: "Strand | 12" });
  });

  it("classifies real-world file names and refuses to guess", () => {
    expect(classify("GRADE 5 CURRICULUM DESIGNS- ENGLISH.pdf", "", "")).toEqual({ grade: "Grade 5", learningArea: "English" });
    expect(classify("Arabic-Grade-7-Design-Formatted-April-2024.pdf", "", "")).toEqual({ grade: "Grade 7", learningArea: "Arabic" });
    expect(classify("CRE-Grade-8.pdf", "", "")).toEqual({ grade: "Grade 8", learningArea: "Christian Religious Education" });
    expect(classify("GRADE 6 PHYSICAL HEALTH EDUCATION.pdf", "", "")).toEqual({ grade: "Grade 6", learningArea: "Physical Education" });
    expect(classify("design.pdf", "Drive/Grade 9/Integrated Science", "")).toEqual({ grade: "Grade 9", learningArea: "Integrated Science" });
    expect(classify("Grade 7 and Grade 8 English.pdf", "Grade 7", "")).toEqual({ grade: null, learningArea: "English" });
    expect(classify("CSL.pdf", "", "")).toEqual({ grade: null, learningArea: null });
  });
});
