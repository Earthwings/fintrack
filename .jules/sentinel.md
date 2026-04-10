## 2025-02-13 - [CRITICAL] Fix Path Traversal in File Uploads
**Vulnerability:** User-provided `UploadFile.filename` was used unsanitized in file paths during import and receipt upload, allowing arbitrary file writes via path traversal (e.g., `../../../malicious.pdf`).
**Learning:** FastAPI's `UploadFile.filename` is fully user-controlled and does not strip directory traversal sequences automatically.
**Prevention:** Always sanitize `UploadFile.filename` using `Path(filename).name` before using it in any file system operations.
