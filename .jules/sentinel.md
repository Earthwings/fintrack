## 2025-04-08 - Path Traversal in File Uploads
**Vulnerability:** Path traversal vulnerability via un-sanitized user input in file paths when uploading files (`UploadFile.filename`).
**Learning:** Using `file.filename` directly in an upload endpoint presents a severe path traversal risk, since users can provide path segments like `../` to manipulate the destination path or write outside the intended directory.
**Prevention:** Always use `Path(file.filename).name` (or `werkzeug.utils.secure_filename`) to sanitize user-provided file names before writing them to the file system.