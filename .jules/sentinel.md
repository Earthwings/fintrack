## 2026-04-07 - [Path Traversal in File Uploads]
**Vulnerability:** User-provided filename used directly in file system operations.
**Learning:** `UploadFile.filename` can contain path traversal characters (like `../`), leading to arbitrary file writes. This is a critical risk in Python applications that handle file uploads.
**Prevention:** Always sanitize filenames using `Path(filename).name` before saving files to the filesystem.
