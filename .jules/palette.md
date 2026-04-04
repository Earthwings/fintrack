## 2025-04-04 - [Accessibility] Placeholder-reliant Filter Forms
**Learning:** Found a recurring pattern in the app's components (`review.html`, `transactions.html`) where filter forms rely exclusively on placeholders (no `<label>` elements) to save visual space. This causes accessibility issues as screen readers won't announce the input's purpose.
**Action:** When adding or modifying inline filter bars in this design system, ensure all inputs and selects include `aria-label` to provide context for screen readers without compromising the compact visual design.
