# NEXUS AI and Google Drive

## Where things stand

| Milestone | Status |
| --- | --- |
| 1. Connect Drive, choose folders or files, read, sync, search with page references | Code written. Core logic tested against a simulated Google Drive. **Not yet run against Google, MySQL or the full application build.** |
| 2. Curriculum structure: verify and correct strands, sub-strands, lessons, outcomes | Not started. Needs `nexus_curriculum.db` and the source PDFs. |
| 3. Schemes of work and lesson plans from retrieved text | Not started |
| 4. Records of work, assignments, assessments, resources | Not started |
| 5. Editing, saving, Word/Excel download | Not started |

## What the audit and source code show

- The app is React + tRPC + MySQL (Drizzle), multi-school. The AI permission is `ai.access`.
- Before this change NEXUS had no Drive code. The Document Studio tab links to the external Amal service; the older generator in `NexusAIWorkspace.tsx` is not shown and does not use curriculum content (it also hard-codes one school name).
- Audit: 11,142 page records and 328 structured records. All page records lack a printed page number, so citations use the PDF page.
- Audit: learning-area names are inconsistent (`ENGLISH`, `English`, `GRADE 5 CURRICULUM DESIGNS- ENGLISH`). The new classifier maps file names to one name per area.

## Plan for the remaining milestones

2. Import the page records as a read-only school-independent library, rebuild structured records from page text, and put each one through teacher review (unverified / verified). Keep official wording; never fill gaps.
3. Generate schemes of work with exactly: WK, LSN, Strand, Sub-strand, Lesson Learning Outcome, Learning Experiences, Key Inquiry Question, Learning Resources, Assessment, Refl. Official fields are copied from verified records; suggestions are labelled as AI-generated. Lesson plans follow the same rule. This needs a working language model key (`BUILT_IN_FORGE_API_*` is the current client).
4. Records of work are entered by the teacher; nothing is marked taught automatically.
5. Editable drafts, then .docx and .xlsx export.

## How milestone 1 works

- Scope: `drive.readonly` only. NEXUS cannot change or delete Drive files.
- Each connection belongs to one user in one school. Indexed text is private to that user unless they tick **Share with my school's AI users**. Other schools never see it.
- Refresh tokens are encrypted (AES-256-GCM, bound to school and user).
- Formats: PDF (page numbers), Google Docs (exported to PDF; page numbers are those of the export), .docx (numbered sections, since Word has no fixed pages), .xlsx and Google Sheets (sheet and row numbers). Not supported: .doc, .xls, OCR of scans.
- Sync is manual (the Sync button). Changed files are re-read, unchanged ones are not downloaded, deleted ones drop out. Older versions are kept in the database.
- Disconnecting, or connecting a different Google account, deletes what was indexed.
- Limits: 500 files and 8 folder levels per selection, 40 MB per file. Google also limits how large a file it will export from Docs or Sheets.
- Grade and learning area are read from the file name, folder names, then the opening text. If unclear they stay blank for the owner to set.
- Search matches words on a page. It is not semantic search.
- If one person connects the same Google account in two schools, disconnecting one revokes Google access for both.

## Setup

1. **Back up** the database and the application folder.
2. Apply the code, then add the PDF reader (needs Node 22.13 or newer):
   `pnpm add pdfjs-dist@6.2.108`
3. In Google Cloud Console: create a project, enable **Google Drive API**, configure the OAuth consent screen with scope `.../auth/drive.readonly`, and create an **OAuth client ID** of type *Web application*.
4. Add the authorised redirect URI, for example `https://your-nexus-domain/api/drive/callback`. For a single computer, `http://localhost:3000/api/drive/callback`. Google does not accept plain-HTTP LAN addresses such as `http://192.168.x.x`.
5. Set on the server:
   - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`
   - `GOOGLE_TOKEN_ENCRYPTION_KEY`: output of `node -e "console.log(require('crypto').randomBytes(32).toString('base64'))"`
   - `JWT_SECRET` (already used by NEXUS; must be set)
6. Create the five new tables: `pnpm drizzle-kit generate`, then **read the new SQL file**. It should only create `nexus_drive_*` tables and indexes. If it alters or drops anything else, stop. Then `pnpm drizzle-kit migrate`.
7. The database must store `utf8mb4`, or Arabic and Chinese text will fail to save.
8. `pnpm check && pnpm test && pnpm build`, then restart.

### Google's rules to plan for

- While the consent screen is External and in *Testing*, authorisations expire after 7 days and only listed test users can connect.
- `drive.readonly` is a **restricted** scope. Offering it publicly requires Google's verification, and storing the data on a server brings a security assessment. Apps limited to one Google Workspace organisation can be marked Internal.
- The lighter alternative is the `drive.file` scope with Google's file picker. It covers files the user picks one by one, so folder browsing and automatic detection of new files would be lost.

References: https://developers.google.com/workspace/drive/api/guides/api-specific-auth and https://developers.google.com/identity/protocols/oauth2

## Acceptance test (run on the deployed app)

| # | Check | Result |
| --- | --- | --- |
| 1 | NEXUS AI → Drive Library → Connect Google Drive shows your Google email | |
| 2 | Browse to a curriculum folder and press Add | |
| 3 | Press Sync; each file shows a status | |
| 4 | View text of a real KICD PDF and compare three pages with the original | |
| 5 | Retrieve Grade 7 English; file name and page number are correct | |
| 6 | Retrieve a grade/area you do not have; NEXUS says none was found | |
| 7 | Edit a Google Doc, Sync, and see the new text | |
| 8 | A second teacher cannot see your documents until you share them | |
| 9 | A user in another school never sees them | |
| 10 | A user without NEXUS AI permission cannot open `/api/drive/connect` | |
| 11 | All of the above with Colab closed | |
