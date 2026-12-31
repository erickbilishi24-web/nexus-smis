import "dotenv/config";
import crypto from "crypto";
import express from "express";
import { createServer } from "http";
import net from "net";
import { createExpressMiddleware } from "@trpc/server/adapters/express";
import { registerOAuthRoutes } from "./oauth";
import { registerStorageProxy } from "./storageProxy";
import { appRouter } from "../routers";
import { createContext } from "./context";
import { getDb } from "../db";
import { and, eq, isNull, or } from "drizzle-orm";
import { grades, schoolSettings, schools, subjects, timetableRequirements } from "../../drizzle/schema";
import { registerDriveRoutes } from "../drive/routes";
import { serveStatic, setupVite } from "./vite";

const arcadeAssetCache = new Map<string, Promise<{ contentType: string; body: Buffer }>>();

function signCbcSso(payload: Record<string, unknown>, secret: string) {
  const body = Buffer.from(JSON.stringify(payload)).toString("base64url");
  const signature = crypto.createHmac("sha256", secret).update(body).digest("base64url");
  return `${body}.${signature}`;
}

function collectRequestBody(req: express.Request) {
  return new Promise<Buffer>((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on("data", chunk => chunks.push(Buffer.from(chunk)));
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });
}

function timetableName(value: unknown) {
  return String(value || "").toLowerCase().replace(/&/g, " and ").replace(/[^a-z0-9]+/g, " ").trim().replace(/\s+/g, " ");
}

function timetableAliases(value: unknown) {
  const name = timetableName(value);
  const aliases = new Set([name]);
  const groups = [
    ["biology"], ["ict", "ict skills", "information and communication technology"],
    ["kiswahili", "kiswahili lugha"], ["cre", "christian religious education"],
    ["mathematics", "maths", "math"], ["physical education", "pe"],
  ];
  for (const group of groups) if (group.includes(name)) group.forEach(item => aliases.add(timetableName(item)));
  return aliases;
}

async function resolveHostTimetableAllocation(db: Awaited<ReturnType<typeof getDb>>, schoolId: number, gradeValue: unknown, areaValue: unknown) {
  if (!db || !String(gradeValue || "").trim() || !String(areaValue || "").trim()) return null;
  const settings = (await db.select({ academicYear: schoolSettings.academicYear }).from(schoolSettings).where(eq(schoolSettings.schoolId, schoolId)).limit(1))[0];
  if (!settings) return null;
  const requestedGrade = timetableName(gradeValue).replace(/^grade\s+/, "");
  const gradeRows = await db.select({ id: grades.id, name: grades.name }).from(grades).where(eq(grades.schoolId, schoolId));
  const grade = gradeRows.find(row => timetableName(row.name).replace(/^grade\s+/, "") === requestedGrade);
  if (!grade) return null;
  const names = timetableAliases(areaValue);
  const subjectRows = await db.select({ id: subjects.id, name: subjects.name }).from(subjects).where(or(eq(subjects.schoolId, schoolId), isNull(subjects.schoolId)));
  const subject = subjectRows.find(row => names.has(timetableName(row.name)));
  if (!subject) return null;
  const requirement = (await db.select({ periodsPerWeek: timetableRequirements.periodsPerWeek }).from(timetableRequirements).where(and(
    eq(timetableRequirements.schoolId, schoolId), eq(timetableRequirements.gradeId, grade.id),
    eq(timetableRequirements.subjectId, subject.id), eq(timetableRequirements.academicYear, Number(settings.academicYear)),
  )).limit(1))[0];
  if (!requirement || requirement.periodsPerWeek < 1) return null;
  return { grade: String(gradeValue), learning_area: String(areaValue), lessons_per_week: requirement.periodsPerWeek, source: "timetable" };
}

function isPortAvailable(port: number): Promise<boolean> {
  return new Promise(resolve => {
    const server = net.createServer();
    server.listen(port, () => {
      server.close(() => resolve(true));
    });
    server.on("error", () => resolve(false));
  });
}

async function findAvailablePort(startPort: number = 3000): Promise<number> {
  for (let port = startPort; port < startPort + 20; port++) {
    if (await isPortAvailable(port)) {
      return port;
    }
  }
  throw new Error(`No available port found starting from ${startPort}`);
}

async function startServer() {
  const app = express();
  const server = createServer(app);
  registerStorageProxy(app);
  registerOAuthRoutes(app);
  registerDriveRoutes(app);
  app.get("/_app/health", async (_req, res) => {
    const serviceUrl = (process.env.NEXUS_CBC_URL || "http://127.0.0.1:5050").replace(/\/$/, "");
    try {
      await fetch(`${serviceUrl}/api/health`, { signal: AbortSignal.timeout(1500) });
      return res.status(200).json({ ok: true, service: "nexus", cbc: "reachable" });
    } catch {
      return res.status(503).json({ ok: false, service: "nexus", cbc: "unavailable" });
    }
  });
  const proxyCbc = async (req: express.Request, res: express.Response) => {
    const context = await createContext({ req, res, info: undefined as never });
    const user = context.user;
    const secret = process.env.NEXUS_SSO_SECRET?.trim();
    const serviceUrl = (process.env.NEXUS_CBC_URL || "http://127.0.0.1:5050").replace(/\/$/, "");
    if (!user || !user.schoolId) return res.status(401).send("NEXUS login required");
    if (!secret) return res.status(503).send("CBC SSO is not configured");
    const db = await getDb();
    if (!db) return res.status(503).send("School directory is unavailable");
    const school = (await db.select({ name: schools.schoolName }).from(schools).where(eq(schools.id, user.schoolId)).limit(1))[0];
    if (!school) return res.status(403).send("No active school workspace is assigned to this account");
    const body = ["GET", "HEAD"].includes(req.method) ? undefined : await collectRequestBody(req);
    let requestData: Record<string, unknown> = {};
    if (body?.length) {
      try { requestData = JSON.parse(body.toString("utf8")); } catch { requestData = {}; }
    }
    const suffix = req.path.replace(/^\/cbc-records/, "") || "/";
    const gradeValue = req.query.grade || requestData.grade;
    const areaValue = req.query.learning_area || requestData.learning_area;
    const timetableAllocation = suffix === "/api/allocation" || suffix === "/api/scheme" || suffix === "/api/scheme/preview"
      ? await resolveHostTimetableAllocation(db, Number(user.schoolId), gradeValue, areaValue) : null;
    const role = user.role === "admin" ? "admin" : "teacher";
    const identity = signCbcSso({
      school_id: String(user.schoolId),
      school_name: school.name,
      user_id: String(user.id),
      name: user.name || user.username || user.email || `User ${user.id}`,
      role,
      timetable_allocation: timetableAllocation,
      exp: Math.floor(Date.now() / 1000) + 300,
    }, secret);
    const headers = new Headers();
    const contentType = req.headers["content-type"];
    if (contentType) headers.set("content-type", Array.isArray(contentType) ? contentType[0] : contentType);
    headers.set("x-nexus-token", identity);
    const query = req.originalUrl.includes("?") ? req.originalUrl.slice(req.originalUrl.indexOf("?")) : "";
    let upstream: Response;
    try {
      upstream = await fetch(`${serviceUrl}${suffix}${query}`, { method: req.method, headers, body: body as unknown as BodyInit | undefined, redirect: "manual" });
    } catch {
      return res.status(503).send("CBC service unavailable");
    }
    const responseType = upstream.headers.get("content-type") || "application/octet-stream";
    res.status(upstream.status).setHeader("Content-Type", responseType);
    if (suffix === "/" && responseType.includes("text/html")) {
      let html = await upstream.text();
      html = html.replaceAll('href="/static/', 'href="/cbc-records/static/').replaceAll('src="/static/', 'src="/cbc-records/static/');
      return res.send(html);
    }
    return res.send(Buffer.from(await upstream.arrayBuffer()));
  };
  app.all("/cbc-records", proxyCbc);
  app.all("/cbc-records/*", proxyCbc);
  // Proxy the public PrinceJS build into the app's origin so the arcade touch
  // controls can send keyboard events into the game iframe. Cross-origin
  // postMessage calls alone are ignored by PrinceJS because it has no listener.
  app.get("/arcade-prince/*", async (req, res) => {
    try {
      const requestedPath = String((req.params as Record<string, string>)["0"] || "");
      const upstreamUrl = `https://princejs.com/${requestedPath}`;
      let cached = arcadeAssetCache.get(requestedPath);
      if (!cached) {
        cached = (async () => {
          const upstream = await fetch(upstreamUrl);
          if (!upstream.ok) throw new Error(`Arcade upstream ${upstream.status}`);
          return {
            contentType: upstream.headers.get("content-type") || "application/octet-stream",
            body: Buffer.from(await upstream.arrayBuffer()),
          };
        })();
        arcadeAssetCache.set(requestedPath, cached);
      }
      let asset: { contentType: string; body: Buffer };
      try {
        asset = await cached;
      } catch (error) {
        arcadeAssetCache.delete(requestedPath);
        throw error;
      }
      const contentType = asset.contentType;
      res.setHeader("Content-Type", contentType);
      res.setHeader("Cache-Control", "public, max-age=86400, stale-while-revalidate=604800");
      if (contentType.includes("text/html")) {
        let html = asset.body.toString("utf8");
        const bridge = `<script>
          (() => {
            const codes = { ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39, Shift: 16, Enter: 13, Space: 32, Escape: 27 };
            window.addEventListener('message', event => {
              if (!event.data || event.data.type !== 'nexus-arcade-key') return;
              const key = String(event.data.key || '');
              const code = codes[key] || 0;
              if (!code) return;
              const type = event.data.action === 'up' ? 'keyup' : 'keydown';
              const init = { key, code: key, keyCode: code, which: code, bubbles: true, cancelable: true };
              document.dispatchEvent(new KeyboardEvent(type, init));
              window.dispatchEvent(new KeyboardEvent(type, init));
              const canvas = document.querySelector('canvas');
              if (canvas) canvas.dispatchEvent(new KeyboardEvent(type, init));
            });
          })();
        </script>`;
        html = html.replace("</head>", `${bridge}</head>`);
        res.send(html);
      } else {
        res.send(asset.body);
      }
    } catch {
      res.status(502).send("Arcade relay unavailable");
    }
  });
  // tRPC API
  app.use(
    "/api/trpc",
    createExpressMiddleware({
      router: appRouter,
      createContext,
    })
  );
  // development mode uses Vite, production mode uses static files
  if (process.env.NODE_ENV === "development") {
    await setupVite(app, server);
  } else {
    serveStatic(app);
  }

  const preferredPort = parseInt(process.env.PORT || "3000");
  const port = await findAvailablePort(preferredPort);

  if (port !== preferredPort) {
    console.log(`Port ${preferredPort} is busy, using port ${port} instead`);
  }

  // Bind externally so managed container health checks and reverse proxies can reach the app.
  const host = process.env.HOST || "0.0.0.0";
  server.listen(port, host, () => {
    console.log(`Server running on http://${host === "0.0.0.0" ? "<host-lan-ip>" : host}:${port}/`);
  });
}

startServer().catch(console.error);
