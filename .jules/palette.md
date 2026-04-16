## 2026-04-06 - [A11y] Filter Forms Accessibility
**Learning:** This app's filter forms heavily use placeholder-only inputs to save space. While visually clean, this causes a consistent accessibility issue for screen readers as inputs lack proper context without `<label>` elements.
**Action:** Any additions or modifications to these forms must include explicit `aria-label` attributes on inputs and selects to ensure screen reader accessibility while maintaining the compact visual design.
