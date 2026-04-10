## 2024-06-25 - Accessibility of Placeholder-only Filters
**Learning:** Filter bars that rely entirely on placeholders and omit visible labels (to save vertical screen space) are inaccessible to screen reader users because the placeholder text alone is not reliably read as the field's name/purpose.
**Action:** Always add `aria-label` attributes (in the app's primary language, here German) to any input or select element that lacks a dedicated `<label>` element.
