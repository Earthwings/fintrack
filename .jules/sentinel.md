## 2024-05-18 - [HIGH] XSS Vulnerability in Jinja2 Template Injection
**Vulnerability:** XSS vulnerability in Jinja2 templates via `| safe` filter when injecting JSON into `<script>` tags.
**Learning:** Using `| safe` to inject JSON data allows arbitrary code execution if the data contains unescaped HTML characters. FastAPI/Jinja2 doesn't automatically escape JSON payload correctly when combined with `| safe` in script blocks.
**Prevention:** Always use the `| tojson` Jinja filter when injecting Python data structures into `<script>` tags. It correctly encodes data and escapes unsafe characters.
