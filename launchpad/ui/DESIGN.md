# Design: how the pages look

The written spec of the look of the nine pages (setup, barometer, guard, ocr, speech, blind-test, tasks, translation, decisions). It is short on purpose:
every rule here is something a person or an agent has to keep true. **`_shared/design.css` is the source of the values and
wins where this file differs**; `test_harness.TestDesignSpec` fails when the token block below drifts from it, and when a
page's own CSS uses a raw colour, font size or radius instead of a token.

The look is modelled on the llama.cpp chat UI (its `DESIGN.md`, "Llama UI"): calm, neutral, tool-like. It is not copied:
the pages stay single-file, standard library, no build step, no downloaded fonts (system fonts only).

## Editing setup

Edit Home, recommendations, operations, the library and tools in `setup/src/*.js`. The setup page keeps the markup,
styles and wiring. From the repository root, run `.venv/bin/python launchpad/tools/ui_sync.py` after changing those
sources or `_shared/`, then commit the updated HTML alongside the sources. The `--check` option detects drift.
The installed app still serves one self-contained HTML file per page.

## Rules

1. **Greys build the UI; colour is for meaning only.** One accent, lime in dark mode and olive in light mode (`--accent`), and the status colours (`--good`,
   `--warn`, `--bad`) are the only colours. No gradient decoration, no second brand colour. Guard states always include words and retain their status colours. The accent stays apart from the Guard's "All clear" green by hue (lime/olive 77°, `--good` 142°; the old teal was 172°, only 30° away), and a Guard state never rests on colour alone.
2. **The accent marks these things only:** the primary action (`.btn.primary`), the current page in the top
   bar (`--accent-soft` fill, `--accent-text` words), keyboard focus, the decorative waveform on the running model's card (on Home's idle model it is `--border-strong` grey, and on phones it is not drawn), and on Home the "Ready on this computer" label and the filled segments of the load meters. Links use `--accent-text`. Other selected
   states (tabs, segmented choices, list rows) stay a grey fill (`--surface-2` / `--surface-3`) or a 1px `--text` ring.
   Every accent pair clears WCAG AA (4.5:1) in both themes; check a new one before using it.
3. **One corner scale.** Controls, fields and badges 4px (`--r-sm`), menus 6px (`--r`), cards 6px (`--r-lg`), large
   surfaces 8 / 12px (`--r-2xl`, `--r-3xl`). `--r-full` only for pills, avatars, status dots. The top bar uses the control radius.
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
12. **The Guard's verdict is in the top bar** of every page the setup server serves (the Guard pill, `core.js`
    `initGuardPill`), worked out by one function (`guardVerdict`) that the Guard page uses too. It is green ("Guard:
    all clear") only when the guard answered, a model is running and nothing was found. Before the first answer it
    says "checking"; when an answer fails or is still awaited at the next poll it says "no answer". Neither is green.
13. **One navigation bar.** Home, My models, Discover, Labs, Settings and Guard appear in that order. On narrow
    screens the six links wrap into two rows. The guarded pages return to the setup server when it launched them.
    Standalone CLI sessions have no setup server. Home keeps every model visible while one runs. My models manages
    files, comparisons and routing. Labs groups Speech, OCR, Blind Test and Decisions. Settings groups hardware and local software.

## Tokens (light theme)

The dark theme overrides the colour tokens in `design.css`; sizes, radii and type roles are shared. Use a token in a
page's own CSS (`var(--r-sm)`), never its value. This block is checked against `design.css`.

```css
--r-3xl: 12px;
--r-2xl: 8px;
--r-lg: 6px;
--r: 6px;
--r-sm: 4px;
--r-full: 999px;
--h-sm: 36px;
--h-md: 40px;
--fs-caption: 12px;
--fs-sm: 14px;
--fs-body: 16px;
--fs-title: 18px;
--fs-heading: 24px;
--fs-display: 30px;
--bg: #f4f6f1;
--surface: #ffffff;
--surface-2: #eef1e9;
--surface-3: #e3e8db;
--border: #d8dfd1;
--border-strong: #b0b9a6;
--text: #161914;
--text-2: #42483d;
--text-3: #545c4e;
--accent: #496700;
--accent-hover: #395200;
--accent-soft: #e8f2d3;
--accent-text: #496700;
--on-accent: #ffffff;
--good: #166534;
--warn: #854d0e;
--bad: #b91c1c;
```

## Changing the look

Edit `_shared/design.css`, update the block above if a listed token moved, then run `python launchpad/tools/ui_sync.py`
(never edit between `LP-SHARED` markers in a page). A page's own CSS goes outside the markers and uses tokens only.
The button height is also asserted by `launchpad/tests/shared_check.js`; if it changes there too, say why in the commit message.
