import crypto from "node:crypto";
import { DriveError, ExtractionError } from "./errors";

/** Read-only. Needed to browse folders and notice new or changed files inside them. */
export const DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly";
export const FOLDER_MIME = "application/vnd.google-apps.folder";
export const MAX_FILE_BYTES = 40 * 1024 * 1024;

export type GoogleConfig = { clientId: string; clientSecret: string; redirectUri: string };

export type DriveFile = {
  id: string;
  name: string;
  mimeType: string;
  modifiedTime?: string;
  md5Checksum?: string;
  size?: string;
  webViewLink?: string;
  trashed?: boolean;
};

export type BrowseLocation = "root" | "sharedWithMe" | "sharedDrives" | (string & {});

type Fetch = typeof fetch;
const API = "https://www.googleapis.com/drive/v3";
const FILE_FIELDS = "id,name,mimeType,modifiedTime,md5Checksum,size,webViewLink,trashed";

export function assertDriveId(id: string): string {
  if (!/^[A-Za-z0-9_-]{1,128}$/.test(id)) throw new DriveError("DRIVE_ID_INVALID", "That Google Drive identifier is not valid.");
  return id;
}

export function buildAuthUrl(config: GoogleConfig, state: string, codeVerifier: string): string {
  const url = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  url.search = new URLSearchParams({
    client_id: config.clientId,
    redirect_uri: config.redirectUri,
    response_type: "code",
    scope: DRIVE_SCOPE,
    access_type: "offline",
    prompt: "consent select_account",
    state,
    code_challenge: crypto.createHash("sha256").update(codeVerifier).digest("base64url"),
    code_challenge_method: "S256",
  }).toString();
  return url.toString();
}

export function createGoogleClient(config: GoogleConfig, fetchImpl: Fetch = fetch) {
  async function tokenRequest(params: Record<string, string>) {
    const response = await fetchImpl("https://oauth2.googleapis.com/token", {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ client_id: config.clientId, client_secret: config.clientSecret, ...params }).toString(),
      signal: AbortSignal.timeout(30_000),
    });
    const body = (await response.json().catch(() => ({}))) as { access_token?: string; refresh_token?: string; scope?: string; error?: string };
    if (!response.ok || !body.access_token) {
      if (body.error === "invalid_grant") throw new DriveError("DRIVE_RECONNECT_REQUIRED", "Google access has expired or was revoked. Connect Google Drive again.");
      throw new DriveError("GOOGLE_AUTH_FAILED", `Google rejected the sign-in (${body.error ?? response.status}).`);
    }
    return body;
  }

  async function get(accessToken: string, path: string, params: Record<string, string>) {
    const url = `${API}${path}?${new URLSearchParams(params)}`;
    const response = await fetchImpl(url, { headers: { authorization: `Bearer ${accessToken}` }, signal: AbortSignal.timeout(90_000) });
    if (response.ok) return response;
    const detail = await response.text().catch(() => "");
    if (detail.includes("exportSizeLimitExceeded")) throw new ExtractionError("This Google file is too large for Google to export. Split it or upload it to Drive as a PDF.");
    if (detail.includes("cannotDownloadFile") || detail.includes("cannotExportFile")) throw new ExtractionError("The file owner has disabled downloading for this file.");
    if (response.status === 401) throw new DriveError("DRIVE_RECONNECT_REQUIRED", "Google access has expired. Connect Google Drive again.");
    if (response.status === 404) throw new DriveError("DRIVE_FILE_NOT_FOUND", "The file or folder no longer exists, or your Google account cannot open it.");
    throw new DriveError("GOOGLE_API_ERROR", `Google Drive returned an error (${response.status}).`);
  }

  async function readLimited(response: Response): Promise<Buffer> {
    const chunks: Uint8Array[] = [];
    let total = 0;
    const reader = response.body?.getReader();
    if (!reader) return Buffer.alloc(0);
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > MAX_FILE_BYTES) {
        await reader.cancel();
        throw new ExtractionError("File is larger than the 40 MB reading limit.");
      }
      chunks.push(value);
    }
    return Buffer.concat(chunks);
  }

  async function listPaged(accessToken: string, q: string): Promise<DriveFile[]> {
    const files: DriveFile[] = [];
    let pageToken = "";
    do {
      const body = (await (await get(accessToken, "/files", {
        q,
        pageSize: "200",
        fields: `nextPageToken,incompleteSearch,files(${FILE_FIELDS})`,
        orderBy: "folder,name_natural",
        supportsAllDrives: "true",
        includeItemsFromAllDrives: "true",
        ...(pageToken ? { pageToken } : {}),
      })).json()) as { files?: DriveFile[]; nextPageToken?: string; incompleteSearch?: boolean };
      if (body.incompleteSearch) throw new DriveError("GOOGLE_API_ERROR", "Google returned an incomplete file list. Try again.");
      files.push(...(body.files ?? []));
      pageToken = body.nextPageToken ?? "";
    } while (pageToken && files.length < 2000);
    if (pageToken) throw new DriveError("DRIVE_FOLDER_TOO_LARGE", "This folder holds more than 2,000 items. Select a smaller folder.");
    return files;
  }

  return {
    async exchangeCode(code: string, codeVerifier: string) {
      const body = await tokenRequest({ grant_type: "authorization_code", code, code_verifier: codeVerifier, redirect_uri: config.redirectUri });
      if (!body.scope?.split(" ").includes(DRIVE_SCOPE)) throw new DriveError("DRIVE_SCOPE_MISSING", "Permission to read Drive files was not granted. Connect again and tick the Drive permission.");
      if (!body.refresh_token) throw new DriveError("GOOGLE_AUTH_FAILED", "Google did not return a long-lived authorisation. Connect again.");
      return { accessToken: body.access_token!, refreshToken: body.refresh_token };
    },
    async accessToken(refreshToken: string) {
      return (await tokenRequest({ grant_type: "refresh_token", refresh_token: refreshToken })).access_token!;
    },
    async revoke(token: string) {
      const response = await fetchImpl("https://oauth2.googleapis.com/revoke", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ token }).toString(),
        signal: AbortSignal.timeout(15_000),
      });
      return response.ok;
    },
    async accountEmail(accessToken: string) {
      const body = (await (await get(accessToken, "/about", { fields: "user(emailAddress)" })).json()) as { user?: { emailAddress?: string } };
      return body.user?.emailAddress ?? "";
    },
    async browse(accessToken: string, location: BrowseLocation): Promise<DriveFile[]> {
      if (location === "sharedWithMe") return listPaged(accessToken, "sharedWithMe = true and trashed = false");
      if (location === "sharedDrives") {
        const body = (await (await get(accessToken, "/drives", { pageSize: "100" })).json()) as { drives?: Array<{ id: string; name: string }> };
        return (body.drives ?? []).map(drive => ({ id: drive.id, name: drive.name, mimeType: FOLDER_MIME }));
      }
      return listPaged(accessToken, `'${assertDriveId(location)}' in parents and trashed = false`);
    },
    async getFile(accessToken: string, id: string): Promise<DriveFile> {
      return (await (await get(accessToken, `/files/${assertDriveId(id)}`, { fields: FILE_FIELDS, supportsAllDrives: "true" })).json()) as DriveFile;
    },
    async download(accessToken: string, id: string) {
      return readLimited(await get(accessToken, `/files/${assertDriveId(id)}`, { alt: "media", supportsAllDrives: "true" }));
    },
    async exportFile(accessToken: string, id: string, mimeType: string) {
      return readLimited(await get(accessToken, `/files/${assertDriveId(id)}/export`, { mimeType }));
    },
  };
}

export type GoogleClient = ReturnType<typeof createGoogleClient>;
