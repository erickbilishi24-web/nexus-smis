import { writeAudit } from "../smis";
import { drizzleDriveStore } from "./drizzleStore";
import { DriveError } from "./errors";
import { createGoogleClient } from "./google";
import { parseEncryptionKey } from "./secrets";
import { createDriveService, type DriveService } from "./service";

const REQUIRED = ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI", "GOOGLE_TOKEN_ENCRYPTION_KEY", "JWT_SECRET"] as const;

export const missingDriveSettings = () => REQUIRED.filter(name => !process.env[name]?.trim());

let service: DriveService | null = null;

export function getDriveService(): DriveService {
  if (service) return service;
  const missing = missingDriveSettings();
  if (missing.length) throw new DriveError("DRIVE_NOT_CONFIGURED", `Google Drive is not configured on this server. Missing: ${missing.join(", ")}.`);
  const config = {
    clientId: process.env.GOOGLE_CLIENT_ID!.trim(),
    clientSecret: process.env.GOOGLE_CLIENT_SECRET!.trim(),
    redirectUri: process.env.GOOGLE_REDIRECT_URI!.trim(),
  };
  service = createDriveService({
    store: drizzleDriveStore,
    google: createGoogleClient(config),
    config,
    encryptionKey: parseEncryptionKey(process.env.GOOGLE_TOKEN_ENCRYPTION_KEY!),
    stateSecret: process.env.JWT_SECRET!,
    audit: (userId, action, entityId, metadata) => writeAudit(userId, action, "nexus_drive", entityId || null, metadata),
  });
  return service;
}
