# NEXUS curriculum library migration

The Teaching Documents workspace accepts one authorised ZIP archive containing KICD curriculum designs. The original archive is stored under the school-scoped storage namespace, and each supported DOCX, PDF, TXT, or Markdown file is indexed in `curriculum_cache` with its school, archive hash, relative path, grade, learning area, source document, KICD URL, reader URL, version, section, and extracted text.

The upload is deliberately school-scoped. A curriculum design uploaded by one school cannot satisfy a lookup made by another school. Re-uploading the same archive hash is idempotent and does not create duplicate indexed records. Generation remains fail-closed when the selected grade and learning area have no matching authorised indexed content.

## Moving to another host

Before migration, an administrator should open Teaching Documents, confirm the indexed file count, and use **Download original ZIP for migration**. Keep the ZIP with the application migration bundle. Export the database normally; the `curriculum_cache` rows must be included because they contain the extracted searchable text and provenance metadata. On the destination host, restore the database, restore the curriculum archive into the configured object storage, and preserve the `archiveStorageKey` and `archiveStorageUrl` values or re-upload the same archive through Teaching Documents after restoring the school records.

Manus source storage is not automatically copied to an unrelated VPS. The application data, database dump, uploaded curriculum ZIP, and storage credentials/configuration must therefore be migrated together. Never place live credentials or private school records in a public source ZIP.
