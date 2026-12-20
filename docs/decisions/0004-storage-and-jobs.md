# 4. Signed URLs for files; a jobs table without file contents

Date: 2026-12-20 · Status: accepted

**Decision.** `Storage` is an interface; `LocalStorage` signs upload and download URLs with HMAC-SHA256 (method,
key and expiry are all signed). Supabase Storage can implement the same interface. Jobs use SQLAlchemy Core so
`A11Y_DATABASE_URL` can be SQLite (tests, local) or Supabase Postgres. RQ on Redis runs the pipeline.
**Consequences.** No file bytes or extracted text in the database or logs; per-job details live in a report
object that is deleted with the file.
