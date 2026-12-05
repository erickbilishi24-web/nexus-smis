import { parse as parseCookies } from "cookie";
import type { Express, Request, Response } from "express";
import { createContext } from "../_core/context";
import { actorSchoolId, userCan } from "../smis";
import { DriveError } from "./errors";
import { getDriveService } from "./runtime";

const COOKIE = "nexus_drive_oauth";
const PATH = "/api/drive";

const escapeHtml = (value: string) => value.replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);

function page(res: Response, status: number, title: string, message: string) {
  res.status(status).type("html").setHeader("Cache-Control", "no-store");
  res.send(`<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escapeHtml(title)}</title><body style="font-family:system-ui;max-width:32rem;margin:15vh auto;padding:0 1rem"><h1 style="font-size:1.3rem">${escapeHtml(title)}</h1><p>${escapeHtml(message)}</p><p><a href="/">Return to NEXUS</a>, then open NEXUS AI → Drive Library.</p></body>`);
}

/** The same sign-in and permission checks the tRPC AI procedures apply. */
async function actorFrom(req: Request, res: Response) {
  const { user } = await createContext({ req, res } as Parameters<typeof createContext>[0]);
  if (!user) throw new DriveError("UNAUTHORIZED", "Sign in to NEXUS first, then connect Google Drive.");
  if (!(await userCan(user.id, user.role, "ai.access"))) throw new DriveError("FORBIDDEN", "Your account does not have NEXUS AI access.");
  return { userId: user.id, schoolId: await actorSchoolId(user.id) };
}

function fail(res: Response, error: unknown) {
  if (!(error instanceof DriveError)) console.error("[Drive] OAuth route failed", error);
  const status = error instanceof DriveError && error.code === "UNAUTHORIZED" ? 401 : error instanceof DriveError && error.code === "FORBIDDEN" ? 403 : 400;
  page(res, status, "Google Drive was not connected", error instanceof DriveError ? error.message : "Something went wrong. Try again or ask your administrator to check the server log.");
}

export function registerDriveRoutes(app: Express) {
  app.get(`${PATH}/connect`, async (req, res) => {
    try {
      const actor = await actorFrom(req, res);
      const start = getDriveService().startConnect(actor);
      // SameSite=Lax is sent on the top-level redirect back from Google.
      res.cookie(COOKIE, `${start.nonce}.${start.codeVerifier}`, { httpOnly: true, sameSite: "lax", secure: (process.env.GOOGLE_REDIRECT_URI ?? "").startsWith("https:"), path: PATH, maxAge: start.maxAgeMs });
      res.redirect(302, start.url);
    } catch (error) {
      fail(res, error);
    }
  });

  app.get(`${PATH}/callback`, async (req, res) => {
    const [nonce = "", codeVerifier = ""] = (parseCookies(req.headers.cookie ?? "")[COOKIE] ?? "").split(".");
    res.clearCookie(COOKIE, { path: PATH });
    try {
      const actor = await actorFrom(req, res);
      const { code, state, error } = req.query;
      if (error) throw new DriveError("GOOGLE_AUTH_FAILED", "Google sign-in was cancelled or refused.");
      if (typeof code !== "string" || typeof state !== "string" || !nonce) throw new DriveError("DRIVE_STATE_INVALID", "The Google sign-in request is incomplete or has expired. Start again.");
      await getDriveService().finishConnect(actor, { code, state, nonce, codeVerifier });
      page(res, 200, "Google Drive connected", "NEXUS can now read the files you select. Nothing is read until you choose a folder or document.");
    } catch (error) {
      fail(res, error);
    }
  });
}
