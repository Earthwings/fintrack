
## 2024-05-18 - Missing ARIA labels in compact forms
**Learning:** This app heavily uses compact, placeholder-only filter forms (e.g., in transactions and review pages) to save visual space. While visually clean, this pattern leaves screen reader users without context for input fields and dropdowns.
**Action:** Always verify that compact forms using placeholders instead of `<label>` tags include explicit `aria-label` attributes on `<input>` and `<select>` elements.
