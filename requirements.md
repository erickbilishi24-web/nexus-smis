# NEXUS Teaching Documents Requirements

## Purpose

Professional Document Studio previously produced systematic CBC teaching documents from structured school inputs, with Teaching Documents placed inside Professional Document Studio alongside Amal AI. That Teaching Documents submodule is now retired at the user's direction and is no longer part of the user-facing NEXUS workspace.

## Historical workflow

- The retired workflow selected document type, grade/class, learning area, term, academic year, responsible teacher, class roll, and document-specific planning details.
- The retired workflow used dropdowns for bounded choices such as document type, grade, learning area, term, year, weeks, half-term week, lessons per week, times, venue, assessment format, record week, and journal focus.
- The retired workflow opened a review summary before generation and persisted editable drafts through My AI Documents.

## Historical curriculum grounding

- The retired workflow used school-scoped Google Drive, authorised school curriculum cache, and official KICD retrieval for curriculum grounding.
- The retired curriculum ZIP upload, lookup, teachable-unit processing, and verification paths are no longer active.

## Retirement decision

- Professional Document Studio now contains only the retained Amal AI workspace.
- The Teaching Documents frontend, curriculum upload HTTP endpoints, curriculum lookup tRPC procedures, teachable-unit services, and module-only paper-preview styles have been deleted.
- Existing authentication, tenant isolation, Drive Library, AI School Assistant, My AI Documents browsing, AI Activity, and AI Settings remain in place.
- Historical curriculum migrations and database records are retained untouched for audit/rollback history; no destructive database migration was applied.

## Security and delivery

- Preserve existing school/user tenant isolation and permission checks.
- Do not publish, push to GitHub, replace the production database, or add a standalone server/database unless explicitly requested.
- Keep unrelated NEXUS modules and existing platform functionality unchanged.
