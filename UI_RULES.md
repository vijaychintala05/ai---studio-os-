# UI rules for StudioOS screens

Short rules for anyone (or any AI) building or changing a screen. `AGENTS.md` still comes first; this adds the visual rules.

1. **Tokens only.** Colours, spacing, radius, easing and durations come from `tokens.css`
   (`--space-*`, `--radius-chip|control|card|sheet|pill`, `--ease-*`, `--dur-*`). No hex values in screen CSS.
2. **Three themes.** Every change is checked in Light, Dark and Sunlight.
3. **No inline styles, scripts or `onclick`.** Use classes and `addEventListener` (strict CSP, `style-src 'self'`).
   Anything animated by value uses classes or data attributes.
4. **Parts before pages.** Look for an existing helper (`homeSegs`, `homeStage`, `hm-bar`, `mwStatusIcon`, `notify` with its
   optional action, `ovOpen`, and from `uikit.js` `uiDigits`, `uiSkeleton`) before writing a new one. One source of truth for each fact.
5. **Pictures before paragraphs.** Prefer a bar, pip row, status icon or meter over a sentence, with a text label for access.
6. **Focus and touch.** Visible focus ring, 44 px touch targets, full keyboard use, `aria-live` for changing counts.
7. **Motion answers an action.** Reduced motion respected. No decorative loops, sounds or background effects.
8. **Plain words.** One name per screen. Buttons say what happens ("Approve", not "Submit").
9. **AI proposes, a person approves.** A screen never writes except through the approval flow.
10. **Before finishing:** screenshots (desktop and 390 px) in all three themes, empty and error states, and
    `#mainContent [style]:not([style=""])` empty.
