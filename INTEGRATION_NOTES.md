# NEXUS CBC Engine v0.6 integration notes

## Module replacement

The previous `modules/nexus-cbc/` copy was replaced with the supplied `NEXUSCBCEnginev0.6NoLogin.zip` package. The v0.6 curriculum library, bundled SQLite curriculum database, document layouts, generation logic, quality checks, draft workflow, internal routes, and school-scoped document behavior are preserved.

The NEXUS AI workspace continues to expose the module as **Professional Documents** through `client/src/components/NexusAIWorkspace.tsx`.

## Authentication boundary

Professional Documents uses the existing NEXUS host login. It has no independent sign-in screen or browser login flow.

The host proxy in `server/_core/index.ts`:

- authenticates the current NEXUS session on every `/cbc-records` request;
- validates that the host account has an assigned school;
- maps the host account to school ID, school name, user ID, display name, and role;
- creates a five-minute HMAC-signed identity; and
- forwards it to the private CBC service in `X-Nexus-Token`.

The v0.6 Flask adapter in `modules/nexus-cbc/nexus_cbc/web.py` accepts only that signed `X-Nexus-Token` when integrated. It does not accept browser passwords, bearer tokens, query-string tokens, unsigned identity headers, or the old `/api/login` and `/api/sso` exchanges. Missing or invalid identity returns HTTP 401.

The v0.6 frontend does not store CBC tokens, use `sessionStorage` for authentication, send bearer credentials, show a module login screen, or provide a CBC logout control. Its API requests use the same-origin `/cbc-records` boundary; the server supplies identity.

## Role and school isolation

Host values are mapped as follows:

- `users.schoolId` → CBC `school_id`
- host school name → CBC `school_name`
- host user ID → CBC user ID
- host display name, falling back to username/email → document teacher name
- host `admin` → CBC `admin`
- all other authenticated host roles → CBC `teacher`

The CBC engine's existing `@need()` and `@need_cur()` checks remain active. Unknown roles never become administrators. CBC document queries remain school-scoped through `g.user.school_id`.

## Runtime

Browser route:

```text
/cbc-records
```

Private CBC service:

```text
NEXUS_CBC_URL=http://127.0.0.1:5050
```

Required shared secret:

```text
NEXUS_SSO_SECRET=<same strong secret in host and CBC service>
```

CBC data configuration:

```text
NEXUS_CBC_DB=/var/lib/nexus-cbc/nexus_cbc.sqlite
NEXUS_CBC_SECRET=<private CBC secret>
NEXUS_CALENDAR_AUTOSYNC=0
NEXUS_EMBED_ORIGINS=https://your-nexus-host.example
```

The development runtime declares the host on port 3000 and the private CBC service on port 5050. The CBC service must remain private and must not be exposed directly to end users. The development signing secret is stored through Webdev secrets, not committed to the repository.

For production, use separate strong secrets as appropriate, persistent private storage for the SQLite database and exports, and LibreOffice on the CBC service host for PDF export.

## Practical verification

The supplied v0.6 bundled curriculum database was copied to a temporary SQLite database for testing. No project database or production data was modified.

Verified successfully:

- 100 curriculum availability entries loaded from the v0.6 bundled library.
- Grade 7 Mathematics was available.
- School settings and timetable allocation were configured in the temporary database.
- A Grade 7 Mathematics Term 1 Scheme of Work generated successfully.
- The Scheme contained 53 curriculum-linked unit rows, five lessons per week, and a half-term break.
- Teacher identity was taken from the signed host identity.
- Status remained `DRAFT – AWAITING TEACHER REVIEW`.
- A weekly Lesson Plan package generated five separate Lesson Plan documents.
- Unauthenticated host `/cbc-records` requests returned HTTP 401.
- Direct CBC `/api/me` requests without signed identity returned HTTP 401.
- Wrongly signed host identity returned HTTP 401.
- Correctly signed host identity returned the expected user and school.
- Integrated `/api/login` and `/api/sso` routes returned 404 because standalone authentication was removed.
- CBC health is now also protected by the signed host identity.
- `pnpm check` passed.
- Host test suite passed: 114 tests across 21 files.
- `pnpm build` passed.
- `git diff --check` passed.

A live authenticated browser interaction could not be captured in this session because the My Browser connector was unavailable. The managed host and private CBC processes are running and the route-level and real generation checks pass, but a user-authenticated browser screenshot remains the only unverified presentation step.

No checkpoint, publication, GitHub push, production migration, or production database modification was performed.
