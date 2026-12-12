# Design: how the pages look

The written spec of the look of the six pages (setup, barometer, guard, ocr, tasks, translation). It is short on purpose:
every rule here is something a person or an agent has to keep true. **`_shared/design.css` is the source of the values and
wins where this file differs**; `test_harness.TestDesignSpec` fails when the token block below drifts from it, and when a
page's own CSS uses a raw colour, font size or radius instead of a token.

The look is modelled on the llama.cpp chat UI (its `DESIGN.md`, "Llama UI"): calm, neutral, tool-like. It is not copied:
the pages stay single-file, standard library, no build step, no downloaded fonts (system fonts only).

## Rules

1. **Greys build the UI; colour is for meaning only.** Status (`--good`, `--warn`, `--bad`), destructive actions and
   focus may use colour. Nothing else does: no brand accent, no tinted selection, no gradient decoration.
2. **The primary action is near-black** (near-white in dark): `--accent` is a button colour, not a brand colour.
   Selected and active states are a grey fill (`--surface-2` / `--surface-3`) or a 1px `--text` ring, never a tint.
3. **One corner scale.** Controls, fields and badges 8px (`--r-sm`), menus 10px (`--r`), cards 14px (`--r-lg`), large
   surfaces 16 / 24px (`--r-2xl`, `--r-3xl`). `--r-full` only for pills, avatars and status dots.
4. **Two control heights, never smaller** (tap targets): 40px (`--h-md`) and 36px (`--h-sm`).
5. **Type is set by role, never by a raw size.** Body 16, most UI text 14, captions 12, headings 18 / 24 / 30. Headings
   and labels are weight 500-600, not 700-800.
6. **Depth is quiet.** A card is a surface with a 1px `--border` and at most `--shadow-1`. A floating thing (the
   composer) may use `--shadow-2`. Never border + shadow + gradient together.
7. **The content is the loudest thing.** The task, the answer or the status carries the weight; everything around it is
   muted (`--text-2`, `--text-3`).
8. **Simple by default, deep on request.** The first screen offers the common path; rarely used options sit behind a
   disclosure. Plain words before jargon.
9. **A page with a prompt uses the composer:** one `--r-2xl` surface, 1px border, a borderless textarea, the run or send
   button inside it at the bottom right (tasks, translation).
10. **Icons plus words, never emoji**, and never colour alone for state.
11. **Light, dark and auto all work.** Every colour is a token, so the theme button needs nothing per page.

## Tokens (light theme)

The dark theme overrides the colour tokens in `design.css`; sizes, radii and type roles are shared. Use a token in a
page's own CSS (`var(--r-sm)`), never its value. This block is checked against `design.css`.

```css
--r-3xl: 24px;
--r-2xl: 16px;
--r-lg: 14px;
--r: 10px;
--r-sm: 8px;
--r-full: 999px;
--h-sm: 36px;
--h-md: 40px;
--fs-caption: 12px;
--fs-sm: 14px;
--fs-body: 16px;
--fs-title: 18px;
--fs-heading: 24px;
--fs-display: 30px;
--bg: #fafafa;
--surface: #ffffff;
--surface-2: #f4f4f5;
--surface-3: #e9e9ec;
--border: #e4e4e7;
--border-strong: #d1d1d6;
--text: #0a0a0b;
--text-2: #52525b;
--text-3: #71717a;
--accent: #18181b;
--accent-hover: #3f3f46;
--accent-soft: #f0f0f2;
--accent-text: #18181b;
--on-accent: #fafafa;
--good: #15803d;
--warn: #a16207;
--bad: #b91c1c;
```

## Changing the look

Edit `_shared/design.css`, update the block above if a listed token moved, then run `python launchpad/tools/ui_sync.py`
(never edit between `LP-SHARED` markers in a page). A page's own CSS goes outside the markers and uses tokens only.
The button height is also asserted by `launchpad/tests/shared_check.js`; if it changes there too, say why in the commit message.
