import crypto from "node:crypto";
import { classify, GRADES, LEARNING_AREAS } from "./classify";
import { DriveError, ExtractionError } from "./errors";
import { extractPages, PARSER_VERSION, readPlan } from "./extract";
import { assertDriveId, buildAuthUrl, FOLDER_MIME, MAX_FILE_BYTES, type BrowseLocation, type DriveFile, type GoogleClient, type GoogleConfig } from "./google";
import { openToken, sealToken, signState, verifyState } from "./secrets";
import type { Connection, DriveDocument, DriveStore, Source } from "./store";

export type Actor = { userId: number; schoolId: number };
export type DriveDeps = {
  store: DriveStore;
  google: GoogleClient;
  config: GoogleConfig;
  encryptionKey: Buffer;
  stateSecret: string;
  audit: (userId: number, action: string, entityId: string, metadata: Record<string, unknown>) => Promise<void>;
  extract?: typeof extractPages;
  now?: () => number;
};

const MAX_FILES = 500;
const MAX_DEPTH = 8;
const STATE_TTL_MS = 10 * 60 * 1000;
const tokenContext = (actor: Actor) => `school:${actor.schoolId}:user:${actor.userId}`;

export function createDriveService(deps: DriveDeps) {
  const { store, google } = deps;
  const extract = deps.extract ?? extractPages;
  const now = deps.now ?? Date.now;

  async function requireConnection(actor: Actor): Promise<Connection> {
    const connection = await store.getConnection(actor.schoolId, actor.userId);
    if (!connection) throw new DriveError("DRIVE_NOT_CONNECTED", "Connect your Google Drive first.");
    return connection;
  }

  async function withToken<T>(actor: Actor, run: (token: string, connection: Connection) => Promise<T>): Promise<T> {
    const connection = await requireConnection(actor);
    try {
      const token = await google.accessToken(openToken(connection.sealedRefreshToken, deps.encryptionKey, tokenContext(actor)));
      if (connection.status !== "active") await store.setConnectionStatus(connection.id, "active");
      return await run(token, connection);
    } catch (error) {
      if (error instanceof DriveError && error.code === "DRIVE_RECONNECT_REQUIRED") await store.setConnectionStatus(connection.id, "reconnect_required");
      throw error;
    }
  }

  /** Only the owner, acting in the school where it was added, may manage a source. */
  async function ownSource(actor: Actor, sourceId: number): Promise<Source> {
    const source = await store.getSource(sourceId);
    if (!source || source.userId !== actor.userId || source.schoolId !== actor.schoolId) throw new DriveError("DRIVE_SOURCE_NOT_FOUND", "That Drive folder or file is not available to you.");
    return source;
  }

  async function visibleDocument(actor: Actor, documentId: number): Promise<DriveDocument> {
    const document = (await store.visibleDocuments(actor.schoolId, actor.userId)).find(item => item.id === documentId);
    if (!document) throw new DriveError("DRIVE_DOCUMENT_NOT_FOUND", "That document is not available to you.");
    return document;
  }

  /** Every readable file below a source. `complete` is false when limits stopped the walk. */
  async function listSourceFiles(token: string, source: Source) {
    const files: Array<{ file: DriveFile; path: string }> = [];
    let complete = true;
    if (source.kind === "file") {
      try {
        const file = await google.getFile(token, source.driveFileId);
        if (!file.trashed) files.push({ file, path: "" });
      } catch (error) {
        if (!(error instanceof DriveError && error.code === "DRIVE_FILE_NOT_FOUND")) throw error;
      }
      return { files, complete };
    }
    // A missing root folder removes its documents; any other error aborts without removing anything.
    try {
      const root = await google.getFile(token, source.driveFileId);
      if (root.trashed) return { files, complete };
    } catch (error) {
      if (error instanceof DriveError && error.code === "DRIVE_FILE_NOT_FOUND") return { files, complete };
      throw error;
    }
    const queue = [{ id: source.driveFileId, path: source.name, depth: 0 }];
    const seen = new Set<string>();
    while (queue.length) {
      const folder = queue.shift()!;
      if (seen.has(folder.id)) continue;
      seen.add(folder.id);
      for (const file of await google.browse(token, folder.id)) {
        if (file.mimeType === FOLDER_MIME) {
          if (folder.depth < MAX_DEPTH) queue.push({ id: file.id, path: `${folder.path}/${file.name}`, depth: folder.depth + 1 });
          else complete = false;
        } else if (files.length < MAX_FILES) files.push({ file, path: folder.path });
        else complete = false;
      }
    }
    return { files, complete };
  }

  async function indexFile(token: string, document: DriveDocument, file: DriveFile, fingerprint: string) {
    const plan = readPlan(file.mimeType)!;
    try {
      if (Number(file.size ?? 0) > MAX_FILE_BYTES) throw new ExtractionError("File is larger than the 40 MB reading limit.");
      const bytes = plan.exportAs ? await google.exportFile(token, file.id, plan.exportAs) : await google.download(token, file.id);
      const pages = await extract(plan.format, bytes);
      const revision = await store.saveRevision(document.id, { fingerprint, name: file.name, driveModifiedAt: file.modifiedTime ?? null, pages });
      const blank = pages.filter(page => page.content.length <= 20).length;
      const hasText = pages.length > blank;
      const found = classify(file.name, document.folderPath, pages.slice(0, 2).map(page => page.content).join("\n"));
      await store.updateDocument(document.id, {
        fingerprint,
        currentRevisionId: revision.id,
        pageCount: revision.pageCount,
        status: hasText ? "indexed" : "no_text",
        statusDetail: !hasText ? "No readable text. This looks like a scanned document and needs OCR." : blank ? `${blank} page(s) have little or no readable text (scans or images) and cannot be searched.` : null,
        ...(document.manualClassification ? {} : found),
      });
      return true;
    } catch (error) {
      if (!(error instanceof ExtractionError)) throw error;
      // The new version is unreadable, so the older text must not be presented as current.
      await store.updateDocument(document.id, { fingerprint, currentRevisionId: null, pageCount: 0, status: "failed", statusDetail: error.message });
      return false;
    }
  }

  return {
    async status(actor: Actor) {
      const connection = await store.getConnection(actor.schoolId, actor.userId);
      if (!connection) return { connected: false as const, needsReconnect: false, googleEmail: null, sources: [] };
      return {
        connected: true as const,
        needsReconnect: connection.status !== "active",
        googleEmail: connection.googleEmail,
        sources: (await store.listSources(connection.id)).map(({ id, name, kind, sharedWithSchool, lastSyncedAt }) => ({ id, name, kind, sharedWithSchool, lastSyncedAt })),
      };
    },

    /** Returns the Google consent URL plus the verifier the callback route keeps in an httpOnly cookie. */
    startConnect(actor: Actor) {
      const nonce = crypto.randomBytes(24).toString("base64url");
      const codeVerifier = crypto.randomBytes(48).toString("base64url");
      const state = signState({ ...actor, nonce, expiresAt: now() + STATE_TTL_MS }, deps.stateSecret);
      return { url: buildAuthUrl(deps.config, state, codeVerifier), nonce, codeVerifier, maxAgeMs: STATE_TTL_MS };
    },

    async finishConnect(actor: Actor, input: { code: string; state: string; nonce: string; codeVerifier: string }) {
      const state = verifyState(input.state, deps.stateSecret, now());
      if (state.userId !== actor.userId || state.schoolId !== actor.schoolId || state.nonce !== input.nonce) {
        throw new DriveError("DRIVE_STATE_INVALID", "The Google sign-in was started by a different session or school. Start again.");
      }
      const tokens = await google.exchangeCode(input.code, input.codeVerifier);
      const googleEmail = await google.accountEmail(tokens.accessToken);
      const previous = await store.getConnection(actor.schoolId, actor.userId);
      // Switching Google accounts must not leave the old account's content searchable.
      if (previous && previous.googleEmail !== googleEmail) await store.deleteConnection(previous.id);
      await store.saveConnection({ ...actor, googleEmail, sealedRefreshToken: sealToken(tokens.refreshToken, deps.encryptionKey, tokenContext(actor)) });
      await deps.audit(actor.userId, "ai.drive.connected", "", { googleEmail });
    },

    /** Revokes access and deletes the stored token and all text indexed from this account for this school. */
    async disconnect(actor: Actor) {
      const connection = await requireConnection(actor);
      let revoked = false;
      try {
        revoked = await google.revoke(openToken(connection.sealedRefreshToken, deps.encryptionKey, tokenContext(actor)));
      } catch {
        revoked = false;
      }
      await store.deleteConnection(connection.id);
      await deps.audit(actor.userId, "ai.drive.disconnected", String(connection.id), { revoked });
      return { revoked };
    },

    async browse(actor: Actor, location: BrowseLocation) {
      return withToken(actor, async token =>
        (await google.browse(token, location)).map(file => ({
          id: file.id,
          name: file.name,
          isFolder: file.mimeType === FOLDER_MIME,
          readable: file.mimeType === FOLDER_MIME || readPlan(file.mimeType) !== null,
          modifiedTime: file.modifiedTime ?? null,
        })),
      );
    },

    async addSource(actor: Actor, driveFileId: string) {
      assertDriveId(driveFileId);
      return withToken(actor, async (token, connection) => {
        const file = await google.getFile(token, driveFileId);
        const kind = file.mimeType === FOLDER_MIME ? "folder" : "file";
        if (kind === "file" && !readPlan(file.mimeType)) throw new DriveError("DRIVE_FILE_UNSUPPORTED", "Select a PDF, Word (.docx), Excel (.xlsx), Google Doc or Google Sheet.");
        if (!(await store.listSources(connection.id)).some(source => source.driveFileId === driveFileId)) {
          await store.addSource({ ...actor, connectionId: connection.id, driveFileId, name: file.name, kind });
          await deps.audit(actor.userId, "ai.drive.source_added", driveFileId, { name: file.name, kind });
        }
        return (await store.listSources(connection.id)).find(source => source.driveFileId === driveFileId)!;
      });
    },

    async removeSource(actor: Actor, sourceId: number) {
      await ownSource(actor, sourceId);
      await store.deleteSource(sourceId);
      await deps.audit(actor.userId, "ai.drive.source_removed", String(sourceId), {});
    },

    async setSharing(actor: Actor, sourceId: number, sharedWithSchool: boolean) {
      await ownSource(actor, sourceId);
      await store.updateSource(sourceId, { sharedWithSchool });
      await deps.audit(actor.userId, "ai.drive.sharing_changed", String(sourceId), { sharedWithSchool });
    },

    /**
     * Reads up to `batchSize` new or changed files; unchanged files are not downloaded again.
     * Call repeatedly while `remaining` > 0, passing back ids that errored in `skip`.
     */
    async sync(actor: Actor, sourceId: number, options: { batchSize?: number; skip?: string[] } = {}) {
      const source = await ownSource(actor, sourceId);
      return withToken(actor, async token => {
        const { files, complete } = await listSourceFiles(token, source);
        const known = new Map((await store.listDocuments(source.id)).map(document => [document.driveFileId, document]));
        const skip = new Set(options.skip ?? []);
        const result = { total: files.length, indexed: 0, unchanged: 0, remaining: 0, unsupported: 0, removed: 0, truncated: !complete, errors: [] as Array<{ fileId: string; name: string; message: string }> };
        let budget = Math.min(Math.max(options.batchSize ?? 5, 1), 20);

        for (const { file, path } of files) {
          const webViewLink = file.webViewLink ?? null;
          const driveModifiedAt = file.modifiedTime ?? null;
          let document = known.get(file.id);
          if (!document) document = await store.createDocument({ sourceId: source.id, schoolId: source.schoolId, ownerUserId: source.userId, driveFileId: file.id, name: file.name, folderPath: path, mimeType: file.mimeType, webViewLink, driveModifiedAt });
          else if (document.removed || document.name !== file.name || document.folderPath !== path) {
            await store.updateDocument(document.id, { name: file.name, folderPath: path, webViewLink, removed: false });
            document = { ...document, name: file.name, folderPath: path, removed: false };
          }
          if (!readPlan(file.mimeType)) {
            result.unsupported++;
            if (document.status !== "unsupported") await store.updateDocument(document.id, { status: "unsupported", statusDetail: "This file type cannot be read. Use PDF, .docx, .xlsx or Google Docs/Sheets.", currentRevisionId: null, pageCount: 0 });
            continue;
          }
          const fingerprint = `v${PARSER_VERSION}:${file.md5Checksum ?? file.modifiedTime ?? "unknown"}`;
          if (document.fingerprint === fingerprint) { result.unchanged++; continue; }
          if (skip.has(file.id)) continue;
          if (budget === 0) { result.remaining++; continue; }
          budget--;
          try {
            if (await indexFile(token, { ...document, driveModifiedAt }, file, fingerprint)) result.indexed++;
            await store.updateDocument(document.id, { driveModifiedAt, mimeType: file.mimeType });
          } catch (error) {
            if (error instanceof DriveError && error.code === "DRIVE_RECONNECT_REQUIRED") throw error;
            const message = error instanceof DriveError ? error.message : "Could not read this file. It will be retried on the next sync.";
            if (!(error instanceof DriveError)) console.error("[Drive] sync failed for a file", error);
            result.errors.push({ fileId: file.id, name: file.name, message });
          }
        }

        if (complete) {
          const present = new Set(files.map(item => item.file.id));
          for (const document of Array.from(known.values())) {
            if (!present.has(document.driveFileId) && !document.removed) {
              await store.updateDocument(document.id, { removed: true });
              result.removed++;
            }
          }
        }
        await store.updateSource(source.id, { lastSyncedAt: new Date(now()) });
        await deps.audit(actor.userId, "ai.drive.synced", String(source.id), { indexed: result.indexed, removed: result.removed, errors: result.errors.length, remaining: result.remaining });
        return result;
      });
    },

    async documents(actor: Actor) {
      return (await store.visibleDocuments(actor.schoolId, actor.userId)).map(({ fingerprint: _f, schoolId: _s, ownerUserId, ...document }) => ({ ...document, mine: ownerUserId === actor.userId }));
    },

    async setClassification(actor: Actor, documentId: number, grade: string | null, learningArea: string | null) {
      const document = await visibleDocument(actor, documentId);
      if (document.ownerUserId !== actor.userId) throw new DriveError("DRIVE_DOCUMENT_NOT_FOUND", "Only the document owner can change its grade or learning area.");
      if (grade && !GRADES.includes(grade)) throw new DriveError("DRIVE_CLASSIFICATION_INVALID", "Unknown grade.");
      if (learningArea && !LEARNING_AREAS.includes(learningArea)) throw new DriveError("DRIVE_CLASSIFICATION_INVALID", "Unknown learning area.");
      await store.updateDocument(documentId, { grade, learningArea, manualClassification: true });
      await deps.audit(actor.userId, "ai.drive.classified", String(documentId), { grade, learningArea });
    },

    /** Source text for one grade and learning area, with file and page references. Says so when nothing is found. */
    async retrieve(actor: Actor, input: { grade: string; learningArea: string; query?: string }) {
      const matches = (await store.visibleDocuments(actor.schoolId, actor.userId)).filter(d => d.status === "indexed" && d.currentRevisionId && d.grade === input.grade && d.learningArea === input.learningArea);
      // The same Drive file can be reached through two selected folders; cite it once.
      const documents = Array.from(new Map(matches.map(d => [d.driveFileId, d])).values());
      const describe = (d: DriveDocument) => ({ id: d.id, name: d.name, webViewLink: d.webViewLink, driveModifiedAt: d.driveModifiedAt, revisionId: d.currentRevisionId!, pageCount: d.pageCount });
      if (!documents.length) {
        return { found: false as const, message: `No readable ${input.grade} ${input.learningArea} document was found in the connected Drive folders. Nothing has been generated or assumed.`, documents: [], passages: [] };
      }
      const terms = (input.query ?? "").toLowerCase().split(/\s+/).filter(Boolean).slice(0, 8);
      const byRevision = new Map(documents.map(d => [d.currentRevisionId!, d]));
      const hits = terms.length ? await store.searchPages(Array.from(byRevision.keys()), terms, 20) : [];
      const warnings: string[] = [];
      if (documents.length > 1) warnings.push("More than one document matches. Check which curriculum design edition is current before using any of them.");
      if (terms.length && !hits.length) warnings.push("The matching documents do not contain all of those words on any single page.");
      return {
        found: true as const,
        message: warnings.join(" "),
        documents: documents.map(describe),
        passages: hits.map(hit => ({ documentId: byRevision.get(hit.revisionId)!.id, documentName: byRevision.get(hit.revisionId)!.name, page: hit.number, locator: hit.locator, content: hit.content })),
      };
    },

    /** Every indexed page of a document, in order, for building structured records. Reads in batches and stops at the page count. */
    async readAllPages(actor: Actor, documentId: number, maxPages = 400) {
      const document = await visibleDocument(actor, documentId);
      if (!document.currentRevisionId) return { name: document.name, revisionId: null, pages: [] as Array<{ number: number; locator: string; content: string }> };
      const pages: Array<{ number: number; locator: string; content: string }> = [];
      const limit = Math.min(document.pageCount || maxPages, maxPages);
      for (let from = 1; from <= limit; from += 50) {
        const batch = await store.getPages(document.currentRevisionId, from, Math.min(50, limit - from + 1));
        if (!batch.length) break;
        for (const { number, locator, content } of batch) pages.push({ number, locator, content });
      }
      return { name: document.name, revisionId: document.currentRevisionId, pages };
    },

    async readDocument(actor: Actor, documentId: number, fromPage: number) {
      const document = await visibleDocument(actor, documentId);
      const pages = document.currentRevisionId ? await store.getPages(document.currentRevisionId, fromPage, 5) : [];
      return { name: document.name, pageCount: document.pageCount, webViewLink: document.webViewLink, pages: pages.map(({ number, locator, content }) => ({ number, locator, content })) };
    },
  };
}

export type DriveService = ReturnType<typeof createDriveService>;
