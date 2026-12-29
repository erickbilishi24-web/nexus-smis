# NEXUS Teaching Documents Architecture

## Existing integration before retirement

The former feature was a native React workspace in `client/src/components/NexusAIWorkspace.tsx`, rendered under the Professional Document Studio tab beside Amal AI. It used the existing tRPC client and did not introduce a standalone Python server, SQLite database, duplicate authentication system, or separate document module.

The former frontend collected structured selections, opened a confirmation review, called curriculum lookup procedures, rendered document layouts, and saved editable drafts through `smis.ai.saveDocument`. The same school-scoped session and permissions used by the rest of NEXUS applied.

## Retirement state

Professional Document Studio now contains only the retained Amal AI workspace. The Teaching Documents frontend and its navigation tab are removed from NEXUS AI.

The retired curriculum upload HTTP endpoints, curriculum lookup tRPC procedures, teachable-unit services, module-only paper-preview styles, and document-creation mutation were deleted. Historical curriculum migration files and database records are retained for audit and rollback history; no destructive database migration was applied.

The remaining NEXUS AI tabs continue to use the existing authenticated school-scoped tRPC client, Drive integration, activity records, and My AI Documents read model. No standalone Python server, SQLite database, duplicate authentication system, or replacement document module is used.

## Runtime and delivery

The migrated Webdev runtime continues to run the existing `pnpm dev` command on port 3000. TypeScript host diagnostics remain enabled. The project keeps the existing React, Express, tRPC, Drizzle, MySQL/TiDB, authentication, Drive, storage, and school-tenant architecture.

No production publication, GitHub push, schema replacement, or database reset is part of this change.
