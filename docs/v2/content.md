# Content module (V2)

Owns `questions` and `imports`.

* **Verification**: `Question.verification_status/verified_by/verified_at/verification_note/source`; see docs/api/authoring.md.
  Paper summaries read `verification_status` with `getattr`.
* **Bulk operations and duplicate detection**: `apps/questions/bulk.py`, `fingerprint.py` (stored `content_fingerprint`, `has_image`).
* **Storage hygiene**: staging uses `storages["imports"]` (`apps/imports/stagestore.py`); `manage.py cleanup_storage
  [--dry-run] [--older-than-hours 48] [--asset-grace-hours 24]` expires abandoned import jobs, removes stray staged folders and
  orphaned images. Safety: PostgreSQL advisory lock, `SELECT ... FOR UPDATE SKIP LOCKED` per row, references re-checked inside the
  transaction, files deleted after commit, one `AuditLog` entry (`storage.cleanup`) per deletion plus a summary. References checked:
  questions (text, solution, definitions), passage groups, exam and node instructions, published snapshots, staged manifests.
  Not checked (no such references exist yet): learning-module notes; add them to `apps/questions/cleanup.py` if they gain images.
* **ZIP 1.1**: docs/ZIP-FORMAT.md section 13; `versioning.py` holds the explicit 1.0 to 1.1 migration.
* **Tools**: `tools/paperline_zip_validator.py`, `manage.py validate_paper_zip`.
* **Exam engine coupling**: node policies are written into `SectionNode.settings`; `variant_key` into `ExamItem.variant_key`
  (ignored when the field is absent).
