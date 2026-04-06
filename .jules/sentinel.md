## 2024-04-06 - [Critical] Path Traversal in File Upload
**Vulnerability:** Path traversal in `do_import_receipt` endpoint in `fintrack/web/app.py` allowed an attacker to overwrite arbitrary files by submitting malicious filenames (e.g. `../../../etc/passwd`).
**Learning:** The FastAPI `UploadFile.filename` string was directly concatenated to a `dest_dir` using `Path() / ...` without sanitization.
**Prevention:** Always extract only the filename part using `Path(filename).name` (or `os.path.basename`) before using it in file creation paths.
