import crypto from "node:crypto";
import { DriveError } from "./errors";

/** 32-byte key, base64 encoded, from GOOGLE_TOKEN_ENCRYPTION_KEY. */
export function parseEncryptionKey(raw: string): Buffer {
  const key = Buffer.from(raw.trim(), "base64");
  if (key.length !== 32) throw new DriveError("DRIVE_NOT_CONFIGURED", "GOOGLE_TOKEN_ENCRYPTION_KEY must be 32 random bytes, base64 encoded.");
  return key;
}

/** AES-256-GCM. `context` binds the ciphertext to one school and user, so a copied row cannot be decrypted elsewhere. */
export function sealToken(plain: string, key: Buffer, context: string): string {
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, iv);
  cipher.setAAD(Buffer.from(context));
  const body = Buffer.concat([cipher.update(plain, "utf8"), cipher.final()]);
  return ["v1", iv, cipher.getAuthTag(), body].map(part => (typeof part === "string" ? part : part.toString("base64url"))).join(".");
}

export function openToken(sealed: string, key: Buffer, context: string): string {
  const [version, iv, tag, body] = sealed.split(".");
  if (version !== "v1" || !iv || !tag || !body) throw new DriveError("DRIVE_RECONNECT_REQUIRED", "Stored Google authorisation is unreadable.");
  try {
    const decipher = crypto.createDecipheriv("aes-256-gcm", key, Buffer.from(iv, "base64url"), { authTagLength: 16 });
    decipher.setAAD(Buffer.from(context));
    decipher.setAuthTag(Buffer.from(tag, "base64url"));
    return Buffer.concat([decipher.update(Buffer.from(body, "base64url")), decipher.final()]).toString("utf8");
  } catch {
    throw new DriveError("DRIVE_RECONNECT_REQUIRED", "Stored Google authorisation cannot be decrypted. Connect Google Drive again.");
  }
}

export type OAuthState = { userId: number; schoolId: number; nonce: string; expiresAt: number };

const sign = (payload: string, secret: string) => crypto.createHmac("sha256", secret).update(`drive-state:${payload}`).digest("base64url");

export function signState(state: OAuthState, secret: string): string {
  if (!secret) throw new DriveError("DRIVE_NOT_CONFIGURED", "JWT_SECRET is not set.");
  const payload = Buffer.from(JSON.stringify(state)).toString("base64url");
  return `${payload}.${sign(payload, secret)}`;
}

export function verifyState(value: string, secret: string, now = Date.now()): OAuthState {
  const [payload, signature] = value.split(".");
  const invalid = new DriveError("DRIVE_STATE_INVALID", "The Google sign-in request is invalid or has expired. Start again.");
  if (!secret || !payload || !signature) throw invalid;
  const expected = Buffer.from(sign(payload, secret));
  const actual = Buffer.from(signature);
  if (expected.length !== actual.length || !crypto.timingSafeEqual(expected, actual)) throw invalid;
  const state = JSON.parse(Buffer.from(payload, "base64url").toString("utf8")) as OAuthState;
  if (state.expiresAt < now) throw invalid;
  return state;
}
