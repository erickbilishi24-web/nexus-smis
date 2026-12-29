import crypto from "node:crypto";
import bcrypt from "bcryptjs";
import { and, eq, or } from "drizzle-orm";
import { getDb } from "./db";
import { sendTransactionalEmail, OFFICIAL_SENDER_EMAIL } from "./email";
import { auditLogs, iamPasswordResets, iamSessions, schoolMemberships, schools, staffProfiles, users, type User } from "../drizzle/schema";
import type { Request, Response } from "express";

export const IAM_COOKIE_NAME = "nexus_iam_session";
const MAX_FAILED_LOGINS = 5;
const SESSION_MAX_AGE_MS = 1000 * 60 * 60 * 24 * 30;
export function shouldLockIamAccount(isSuperAdmin: boolean, failedAttempts: number) { return !isSuperAdmin && failedAttempts >= MAX_FAILED_LOGINS; }
export function isIamSessionExpired(expiresAt: Date, now = new Date()) { return expiresAt.getTime() <= now.getTime(); }
export function isIamSchoolUsable(isSuperAdmin: boolean, schoolStatus: string | null | undefined) { return isSuperAdmin || schoolStatus === "active"; }

export function safeAuthProfile(user: User | null) {
  return user ? {
    id: user.id,
    schoolId: user.schoolId,
    username: user.username,
    name: user.name,
    email: user.email,
    role: user.role,
    loginMethod: user.loginMethod,
    accountStatus: user.accountStatus,
    mustChangePassword: user.mustChangePassword,
    resourceHubManage: user.resourceHubManage,
  } : null;
}

type LoginInput = { identifier: string; password: string; schoolCode?: string };

function cookieOptions() {
  return { httpOnly: true, secure: true, sameSite: "none" as const, path: "/", maxAge: SESSION_MAX_AGE_MS };
}

function tokenHash(token: string) {
  return crypto.createHash("sha256").update(token).digest("hex");
}

function getCookie(req: Request) {
  const value = req.headers.cookie?.split(";").map(part => part.trim()).find(part => part.startsWith(`${IAM_COOKIE_NAME}=`));
  return value ? decodeURIComponent(value.slice(IAM_COOKIE_NAME.length + 1)) : null;
}

async function audit(userId: number | null, action: string, metadata: Record<string, unknown>, req: Request) {
  const db = await getDb();
  if (!db) return;
  const schoolId = userId == null ? null : (await db.select({ schoolId: users.schoolId }).from(users).where(eq(users.id, userId)).limit(1))[0]?.schoolId ?? null;
  await db.insert(auditLogs).values({ schoolId, userId, action, entityType: "iam", entityId: userId == null ? null : String(userId), metadata: JSON.stringify(metadata) });
}

export async function authenticateIamRequest(req: Request) {
  const token = getCookie(req);
  if (!token) return null;
  const db = await getDb();
  if (!db) return null;
  const rows = await db.select({ session: iamSessions, user: users, school: schools, membership: schoolMemberships, staffRole: staffProfiles.role }).from(iamSessions).innerJoin(users, eq(users.id, iamSessions.userId)).leftJoin(schools, eq(schools.id, users.schoolId)).leftJoin(schoolMemberships, and(eq(schoolMemberships.userId, users.id), eq(schoolMemberships.schoolId, users.schoolId), eq(schoolMemberships.status, "active"))).leftJoin(staffProfiles, eq(staffProfiles.userId, users.id)).where(and(eq(iamSessions.sessionHash, tokenHash(token)), eq(iamSessions.status, "active"))).limit(1);
  const row = rows[0];
  if (row && isIamSessionExpired(row.session.expiresAt)) {
    await db.update(iamSessions).set({ status: "expired", logoutAt: new Date() }).where(eq(iamSessions.id, row.session.id));
    return null;
  }
  const isSuperAdmin = row?.staffRole === "super_admin";
  if (!row || row.user.accountStatus !== "active" || row.user.accountLocked || (!isSuperAdmin && row.user.schoolId != null && !row.membership) || !isIamSchoolUsable(isSuperAdmin, row.school?.status)) {
    if (row) await db.update(iamSessions).set({ status: "revoked", logoutAt: new Date() }).where(eq(iamSessions.id, row.session.id));
    return null;
  }
  // The host users table stores only user/admin, while staff_profiles carries
  // the platform-level super_admin role. Normalize Super Admin to host admin
  // for downstream modules such as CBC, without elevating ordinary teachers.
  return isSuperAdmin ? { ...row.user, role: "admin" as const } : row.user;
}

export async function loginWithIam(input: LoginInput, req: Request, res: Response) {
  const db = await getDb();
  if (!db) throw new Error("DATABASE_UNAVAILABLE");
  const identifier = input.identifier.trim().toLowerCase();
  const candidates = await db.select().from(users).where(or(eq(users.username, identifier), eq(users.email, identifier))).limit(3);
  if (candidates.length > 1) {
    await audit(null, "IAM_LOGIN_FAILED", { reason: "ambiguous_login_identifier" }, req);
    throw new Error("DUPLICATE_LOGIN_IDENTIFIER");
  }
  const row = candidates[0];
  if (!row || !row.passwordHash) {
    await audit(null, "IAM_LOGIN_FAILED", { reason: "invalid_credentials" }, req);
    throw new Error("INVALID_CREDENTIALS");
  }
  if (row.accountStatus === "disabled" || row.accountStatus === "pending_activation") throw new Error("ACCOUNT_DISABLED");
  const staff = (await db.select({ role: staffProfiles.role }).from(staffProfiles).where(eq(staffProfiles.userId, row.id)).limit(1))[0];
  const isSuperAdmin = staff?.role === "super_admin";
  if (row.accountLocked && !isSuperAdmin) throw new Error("ACCOUNT_LOCKED");
  const boundSchool = row.schoolId ? (await db.select({ id: schools.id, status: schools.status }).from(schools).where(eq(schools.id, row.schoolId)).limit(1))[0] : null;
  let requestedSchool = boundSchool;
  const memberships = await db.select({ schoolId: schoolMemberships.schoolId }).from(schoolMemberships).where(and(eq(schoolMemberships.userId, row.id), eq(schoolMemberships.status, "active")));
  const authorizedSchoolIds = new Set(memberships.map(membership => membership.schoolId));
  if (row.schoolId != null) authorizedSchoolIds.add(row.schoolId); // Backward-compatible migration path for existing accounts.
  if (input.schoolCode) {
    const requestedCode = input.schoolCode.trim().toUpperCase();
    requestedSchool = (await db.select({ id: schools.id, status: schools.status }).from(schools).where(eq(schools.schoolCode, requestedCode)).limit(1))[0] ?? null;
    if (!requestedSchool || requestedSchool.status !== "active") throw new Error("SCHOOL_NOT_AVAILABLE");
    if (!isSuperAdmin && !authorizedSchoolIds.has(requestedSchool.id)) throw new Error("SCHOOL_MEMBERSHIP_REQUIRED");
  } else if (!isSuperAdmin && row.schoolId == null && authorizedSchoolIds.size === 0) {
    throw new Error("SCHOOL_MEMBERSHIP_REQUIRED");
  }
  if (!isIamSchoolUsable(isSuperAdmin, requestedSchool?.status)) throw new Error("SCHOOL_NOT_AVAILABLE");
  const valid = await bcrypt.compare(input.password, row.passwordHash);
  if (!valid) {
    const failed = row.failedLoginAttempts + 1;
    const shouldLock = shouldLockIamAccount(isSuperAdmin, failed);
    await db.update(users).set({ failedLoginAttempts: isSuperAdmin ? 0 : failed, accountLocked: shouldLock ? 1 : 0, accountStatus: shouldLock ? "locked" : "active" }).where(eq(users.id, row.id));
    await audit(row.id, shouldLock ? "IAM_ACCOUNT_LOCKED" : "IAM_LOGIN_FAILED", { attempts: failed, protectedSuperAdmin: isSuperAdmin }, req);
    throw new Error(shouldLock ? "ACCOUNT_LOCKED" : "INVALID_CREDENTIALS");
  }
  const token = crypto.randomBytes(48).toString("base64url");
  await db.update(users).set({ failedLoginAttempts: 0, accountLocked: 0, lastSignedIn: new Date() }).where(eq(users.id, row.id));
  await db.insert(iamSessions).values({ userId: row.id, sessionHash: tokenHash(token), expiresAt: new Date(Date.now() + SESSION_MAX_AGE_MS), ipAddress: req.ip, userAgent: req.get("user-agent") ?? null });
  res.cookie(IAM_COOKIE_NAME, token, cookieOptions());
  await audit(row.id, "IAM_LOGIN_SUCCESS", {}, req);
  if (isSuperAdmin) {
    const code = crypto.randomInt(100000, 1000000).toString();
    void sendTransactionalEmail({
      to: OFFICIAL_SENDER_EMAIL,
      subject: "NEXUS SMIS Super Admin login notification",
      text: `A Super Admin login was completed for ${row.username}. One-time verification code: ${code}. IP: ${req.ip ?? "unknown"}.`,
    });
  }
  return safeAuthProfile(row);
}

export async function logoutIam(req: Request, res: Response) {
  const token = getCookie(req);
  const db = await getDb();
  if (db && token) await db.update(iamSessions).set({ status: "revoked", logoutAt: new Date() }).where(eq(iamSessions.sessionHash, tokenHash(token)));
  res.clearCookie(IAM_COOKIE_NAME, cookieOptions());
}

export async function changeIamPassword(userId: number, currentPassword: string, newPassword: string, req: Request) {
  const db = await getDb();
  if (!db) throw new Error("DATABASE_UNAVAILABLE");
  const user = (await db.select().from(users).where(eq(users.id, userId)).limit(1))[0];
  if (!user?.passwordHash || !(await bcrypt.compare(currentPassword, user.passwordHash))) throw new Error("INVALID_CURRENT_PASSWORD");
  await db.update(users).set({ passwordHash: await bcrypt.hash(newPassword, 12), mustChangePassword: 0, passwordChangedAt: new Date() }).where(eq(users.id, userId));
  await audit(userId, "IAM_PASSWORD_CHANGED", {}, req);
}

export async function adminResetIamPassword(targetUserId: number, actorUserId: number, req: Request) {
  const db = await getDb();
  if (!db) throw new Error("DATABASE_UNAVAILABLE");
  const target = (await db.select().from(users).where(eq(users.id, targetUserId)).limit(1))[0];
  if (!target) throw new Error("USER_NOT_FOUND");
  const temporaryPassword = `Nexus-${crypto.randomBytes(8).toString("base64url")}`;
  await db.update(users).set({ passwordHash: await bcrypt.hash(temporaryPassword, 12), mustChangePassword: 1, accountLocked: 0, failedLoginAttempts: 0, accountStatus: "active" }).where(eq(users.id, targetUserId));
  await db.update(iamSessions).set({ status: "revoked", logoutAt: new Date() }).where(and(eq(iamSessions.userId, targetUserId), eq(iamSessions.status, "active")));
  await audit(actorUserId, "IAM_ADMIN_PASSWORD_RESET", { targetUserId }, req);
  return { temporaryPassword };
}

export async function requestIamPasswordReset(identifier: string, req: Request) {
  const db = await getDb();
  if (!db) throw new Error("DATABASE_UNAVAILABLE");
  const normalized = identifier.trim().toLowerCase();
  const user = (await db.select().from(users).where(or(eq(users.username, normalized), eq(users.email, normalized))).limit(1))[0];
  // Always return the same public result so usernames cannot be enumerated.
  if (!user || user.accountStatus === "disabled") return { accepted: true } as const;
  const token = crypto.randomBytes(48).toString("base64url");
  await db.insert(iamPasswordResets).values({ userId: user.id, tokenHash: tokenHash(token), expiresAt: new Date(Date.now() + 30 * 60 * 1000) });
  await audit(user.id, "IAM_PASSWORD_RESET_REQUESTED", {}, req);
  // Delivery is intentionally not logged or returned; connect this token to the configured mail/SMS provider.
  return { accepted: true } as const;
}

export async function resetIamPassword(token: string, newPassword: string, req: Request) {
  const db = await getDb();
  if (!db) throw new Error("DATABASE_UNAVAILABLE");
  const reset = (await db.select().from(iamPasswordResets).where(and(eq(iamPasswordResets.tokenHash, tokenHash(token)))).limit(1))[0];
  if (!reset || reset.usedAt || reset.expiresAt.getTime() < Date.now()) throw new Error("INVALID_OR_EXPIRED_RESET");
  await db.update(users).set({ passwordHash: await bcrypt.hash(newPassword, 12), mustChangePassword: 0, passwordChangedAt: new Date(), accountLocked: 0, failedLoginAttempts: 0, accountStatus: "active" }).where(eq(users.id, reset.userId));
  await db.update(iamPasswordResets).set({ usedAt: new Date() }).where(eq(iamPasswordResets.id, reset.id));
  await db.update(iamSessions).set({ status: "revoked", logoutAt: new Date() }).where(and(eq(iamSessions.userId, reset.userId), eq(iamSessions.status, "active")));
  await audit(reset.userId, "IAM_PASSWORD_RESET_COMPLETED", {}, req);
}
