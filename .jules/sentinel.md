## 2025-04-12 - [CRITICAL] Path Traversal in UploadFile
**Vulnerability:** FastAPIs `UploadFile.filename` retains the path given by the user, leading to a path traversal vulnerability when saving files to disk.
**Learning:** `UploadFile.filename` isn't safe and allows directory traversal characters like `../`.
**Prevention:** Always sanitize filenames from uploads with `Path(filename).name` before using them.
