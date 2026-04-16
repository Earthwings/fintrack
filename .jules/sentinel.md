## 2024-05-18 - [CRITICAL] Fix Path Traversal in File Uploads
**Vulnerability:** The application used `UploadFile.filename` directly from FastAPI requests in file operations (`dest_dir / final_filename` where `final_filename` contained `filename`). This allowed path traversal (e.g., uploading a file named `../../../etc/passwd`), potentially leading to arbitrary file write.
**Learning:** `UploadFile.filename` is user-controlled input and must never be trusted. FastAPI does not sanitize this value automatically.
**Prevention:** Always sanitize user-provided filenames using `Path(filename).name` (or `os.path.basename`) before using them in file system operations to ensure they only contain the base filename and no directory path components.
