## 2024-05-18 - Missing ARIA Labels on Placeholder-Only Filter Forms
**Learning:** The application's filter forms heavily rely on placeholder attributes to conserve space, but lack proper `<label>` tags or `aria-label` attributes. This makes them inaccessible to screen readers. Adding `aria-label`s to inputs and selects restores accessibility without disrupting the existing compact UI design.
**Action:** Any additions or modifications to filter forms must include `aria-label` attributes on all inputs and selects.
