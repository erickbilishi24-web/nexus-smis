import { and, asc, eq, inArray, like, ne, or, sql } from "drizzle-orm";
import { nexusDriveConnections as connections, nexusDriveDocuments as documents, nexusDrivePages as pages, nexusDriveRevisions as revisions, nexusDriveSources as sources, schoolMemberships, users } from "../../drizzle/schema";
import { requireDb } from "../smis";
import type { Connection, DriveDocument, DriveStore, Source } from "./store";

const escapeLike = (term: string) => term.replace(/[\\%_]/g, "\\$&");
const toSource = (row: typeof sources.$inferSelect): Source => row;
const toDocument = (row: typeof documents.$inferSelect): DriveDocument => {
  const { updatedAt: _u, createdAt: _c, ...rest } = row;
  return rest;
};

async function purgeSources(sourceIds: number[]) {
  if (!sourceIds.length) return;
  const db = await requireDb();
  await db.transaction(async tx => {
    const docIds = (await tx.select({ id: documents.id }).from(documents).where(inArray(documents.sourceId, sourceIds))).map(row => row.id);
    if (docIds.length) {
      const revisionIds = (await tx.select({ id: revisions.id }).from(revisions).where(inArray(revisions.documentId, docIds))).map(row => row.id);
      if (revisionIds.length) await tx.delete(pages).where(inArray(pages.revisionId, revisionIds));
      await tx.delete(revisions).where(inArray(revisions.documentId, docIds));
      await tx.delete(documents).where(inArray(documents.id, docIds));
    }
    await tx.delete(sources).where(inArray(sources.id, sourceIds));
  });
}

export const drizzleDriveStore: DriveStore = {
  async getConnection(schoolId, userId) {
    const db = await requireDb();
    const row = (await db.select().from(connections).where(and(eq(connections.schoolId, schoolId), eq(connections.userId, userId))).limit(1))[0];
    return (row as Connection | undefined) ?? null;
  },
  async saveConnection(input) {
    const db = await requireDb();
    await db.insert(connections).values({ ...input, status: "active" }).onDuplicateKeyUpdate({ set: { googleEmail: input.googleEmail, sealedRefreshToken: input.sealedRefreshToken, status: "active" } });
  },
  async setConnectionStatus(id, status) {
    const db = await requireDb();
    await db.update(connections).set({ status }).where(eq(connections.id, id));
  },
  async deleteConnection(id) {
    const db = await requireDb();
    await purgeSources((await db.select({ id: sources.id }).from(sources).where(eq(sources.connectionId, id))).map(row => row.id));
    await db.delete(connections).where(eq(connections.id, id));
  },

  async listSources(connectionId) {
    const db = await requireDb();
    return (await db.select().from(sources).where(eq(sources.connectionId, connectionId)).orderBy(asc(sources.id))).map(toSource);
  },
  async getSource(id) {
    const db = await requireDb();
    const row = (await db.select().from(sources).where(eq(sources.id, id)).limit(1))[0];
    return row ? toSource(row) : null;
  },
  async addSource(input) {
    const db = await requireDb();
    await db.insert(sources).values(input).onDuplicateKeyUpdate({ set: { name: input.name } });
  },
  async updateSource(id, patch) {
    const db = await requireDb();
    await db.update(sources).set(patch).where(eq(sources.id, id));
  },
  async deleteSource(id) {
    await purgeSources([id]);
  },

  async listDocuments(sourceId) {
    const db = await requireDb();
    return (await db.select().from(documents).where(eq(documents.sourceId, sourceId))).map(toDocument);
  },
  async createDocument(input) {
    const db = await requireDb();
    await db.insert(documents).values(input).onDuplicateKeyUpdate({ set: { name: input.name } });
    const row = (await db.select().from(documents).where(and(eq(documents.sourceId, input.sourceId), eq(documents.driveFileId, input.driveFileId))).limit(1))[0];
    return toDocument(row);
  },
  async updateDocument(id, patch) {
    const db = await requireDb();
    const { id: _ignored, ...changes } = patch;
    await db.update(documents).set(changes).where(eq(documents.id, id));
  },
  async saveRevision(documentId, revision) {
    const db = await requireDb();
    return db.transaction(async tx => {
      const find = async () => (await tx.select().from(revisions).where(and(eq(revisions.documentId, documentId), eq(revisions.fingerprint, revision.fingerprint))).limit(1))[0];
      const existing = await find();
      if (existing) return { id: existing.id, pageCount: existing.pageCount };
      await tx.insert(revisions).values({ documentId, fingerprint: revision.fingerprint, name: revision.name, driveModifiedAt: revision.driveModifiedAt, pageCount: revision.pages.length });
      const created = await find();
      for (let at = 0; at < revision.pages.length; at += 25) {
        await tx.insert(pages).values(revision.pages.slice(at, at + 25).map(page => ({ revisionId: created.id, pageNumber: page.number, locator: page.locator, content: page.content })));
      }
      return { id: created.id, pageCount: revision.pages.length };
    });
  },

  async visibleDocuments(schoolId, userId) {
    const db = await requireDb();
    const rows = await db
      .select({ document: documents })
      .from(documents)
      .innerJoin(sources, eq(sources.id, documents.sourceId))
      .innerJoin(users, eq(users.id, documents.ownerUserId))
      .leftJoin(schoolMemberships, and(eq(schoolMemberships.userId, documents.ownerUserId), eq(schoolMemberships.schoolId, documents.schoolId)))
      .where(and(
        eq(documents.schoolId, schoolId),
        eq(sources.schoolId, schoolId),
        eq(documents.removed, false),
        or(
          eq(documents.ownerUserId, userId),
          and(
            eq(sources.sharedWithSchool, true),
            eq(users.accountStatus, "active"),
            // Shared content disappears when the owner's membership of this school is suspended or revoked.
            or(sql`${schoolMemberships.status} is null`, ne(schoolMemberships.status, "suspended")),
            or(sql`${schoolMemberships.status} is null`, ne(schoolMemberships.status, "revoked")),
          ),
        ),
      ))
      .orderBy(asc(documents.name));
    return rows.map(row => toDocument(row.document));
  },
  async searchPages(revisionIds, terms, limit) {
    if (!revisionIds.length || !terms.length) return [];
    const db = await requireDb();
    const rows = await db.select().from(pages)
      .where(and(inArray(pages.revisionId, revisionIds), ...terms.map(term => like(sql`lower(${pages.content})`, `%${escapeLike(term)}%`))))
      .orderBy(asc(pages.revisionId), asc(pages.pageNumber))
      .limit(limit);
    return rows.map(row => ({ revisionId: row.revisionId, number: row.pageNumber, locator: row.locator, content: row.content }));
  },
  async getPages(revisionId, fromPage, limit) {
    const db = await requireDb();
    const rows = await db.select().from(pages)
      .where(and(eq(pages.revisionId, revisionId), sql`${pages.pageNumber} >= ${fromPage}`))
      .orderBy(asc(pages.pageNumber))
      .limit(limit);
    return rows.map(row => ({ revisionId, number: row.pageNumber, locator: row.locator, content: row.content }));
  },
};
