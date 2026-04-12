
## 2024-05-24 - Accessibility issues with placeholder-only filter forms
**Learning:** Many views in this application rely on filter forms using only `placeholder` attributes or context rather than explicit labels to save space. Without proper associated `<label>` tags, screen readers cannot effectively communicate the purpose of these inputs.
**Action:** When working on complex filter sidebars or bars across this application, always explicitly add descriptive `aria-label` tags (in German, matching the app's `lang="de"`) to all `input` and `select` elements to maintain an accessible interface.
