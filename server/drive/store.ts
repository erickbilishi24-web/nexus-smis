import type { ExtractedPage } from "./extract";

export type Connection = { id: number; schoolId: number; userId: number; googleEmail: string; sealedRefreshToken: string; status: "active" | "reconnect_required" };
export type Source = { id: number; connectionId: number; schoolId: number; userId: number; driveFileId: string; name: string; kind: "folder" | "file"; sharedWithSchool: boolean; lastSyncedAt: Date | null };
export type DocumentStatus = "pending" | "indexed" | "no_text" | "failed" | "unsupported";
export type DriveDocument = {
  id: number;
  sourceId: number;
  schoolId: number;
  ownerUserId: number;
  driveFileId: string;
  name: string;
  folderPath: string;
  mimeType: string;
  webViewLink: string | null;
  driveModifiedAt: string | null;
  fingerprint: string | null;
  status: DocumentStatus;
  statusDetail: string | null;
  grade: string | null;
  learningArea: string | null;
  manualClassification: boolean;
  currentRevisionId: number | null;
  pageCount: number;
  removed: boolean;
};
export type NewDocument = Pick<DriveDocument, "sourceId" | "schoolId" | "ownerUserId" | "driveFileId" | "name" | "folderPath" | "mimeType" | "webViewLink" | "driveModifiedAt">;
export type NewRevision = { fingerprint: string; name: string; driveModifiedAt: string | null; pages: ExtractedPage[] };
export type PageHit = ExtractedPage & { revisionId: number };

/** Persistence used by the Drive service. Deleting a connection or source also deletes everything indexed under it. */
export interface DriveStore {
  getConnection(schoolId: number, userId: number): Promise<Connection | null>;
  saveConnection(input: Omit<Connection, "id" | "status">): Promise<void>;
  setConnectionStatus(id: number, status: Connection["status"]): Promise<void>;
  deleteConnection(id: number): Promise<void>;

  listSources(connectionId: number): Promise<Source[]>;
  getSource(id: number): Promise<Source | null>;
  addSource(input: Omit<Source, "id" | "lastSyncedAt" | "sharedWithSchool">): Promise<void>;
  updateSource(id: number, patch: Partial<Pick<Source, "sharedWithSchool" | "lastSyncedAt">>): Promise<void>;
  deleteSource(id: number): Promise<void>;

  listDocuments(sourceId: number): Promise<DriveDocument[]>;
  createDocument(input: NewDocument): Promise<DriveDocument>;
  updateDocument(id: number, patch: Partial<DriveDocument>): Promise<void>;
  /** Stores a revision once per fingerprint and returns its id and page count. Earlier revisions are kept. */
  saveRevision(documentId: number, revision: NewRevision): Promise<{ id: number; pageCount: number }>;

  /** Documents in this school that the user owns, or that an eligible owner shared with the school. */
  visibleDocuments(schoolId: number, userId: number): Promise<DriveDocument[]>;
  /** Pages containing every term (case-insensitive). */
  searchPages(revisionIds: number[], terms: string[], limit: number): Promise<PageHit[]>;
  getPages(revisionId: number, fromPage: number, limit: number): Promise<PageHit[]>;
}
