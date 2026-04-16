## 2025-02-24 - Screen Reader Accessibility in Filter Forms
**Learning:** Filter forms in this application often rely solely on placeholder text or implicit context (like "Suchen..." or "Min. €") to save space, and icon-only links (like ✕ or <i class="lucide-chevron-right"></i>) are common. Screen readers cannot reliably interpret these without explicit labels.
**Action:** Always add `aria-label` attributes to inputs, selects, and links that lack visible `<label>` elements or descriptive text content to ensure full accessibility for all users.
