## 2025-02-15 - Refactored XSS vulnerabilities from json.dumps() with | safe to use | tojson
**Vulnerability:** XSS vulnerability through usage of `json.dumps()` in Python layer injected directly into `<script>` tags using Jinja2 `| safe` filter.
**Learning:** `| safe` tells Jinja2 not to escape special HTML characters. Using `json.dumps()` creates valid JSON, but when rendered into a `<script>` tag via `| safe`, an attacker can include data like `</script><script>alert("XSS")</script>` that breaks out of the script block.
**Prevention:** Always use Jinja2's native `| tojson` filter when embedding JSON data into HTML or Javascript contexts. It safely escapes characters specifically for JSON within `<script>` tags, mitigating XSS risks.
