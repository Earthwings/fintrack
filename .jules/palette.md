## 2025-02-23 - [Accessibility] ARIA labels for icon-only elements
**Learning:** Screen readers cannot infer the purpose of navigation links or buttons that only contain icons (like `&laquo;`, `&raquo;`, `✕`, or `chevron-right`). Without an accessible name, they might be read as "link" or skipped entirely.
**Action:** Always ensure that icon-only interactive elements (like the pagination arrows and filter reset buttons) have an `aria-label` attribute describing their function. This improves keyboard accessibility and screen reader support without changing the visual design.
