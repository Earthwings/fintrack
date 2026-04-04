## 2024-05-24 - Fix XSS Vulnerability in Jinja Templates
**Vulnerability:** XSS vulnerability in templates due to injecting `json.dumps()` data with `| safe` instead of using `| tojson`.
**Learning:** `| safe` disables escaping and trusts the input completely, which allows breaking out of `<script>` tags if the JSON contains `</script>`.
**Prevention:** Use Jinja2's native `| tojson` filter when embedding dynamic data in `<script>` tags to automatically escape unsafe HTML characters (e.g., `<` -> `\u003c`).
