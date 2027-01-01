---
version: alpha
name: Launchpad Console
description: A technical console for running AI models at home. Near-black or pale green-grey surfaces, square corners, monospace labels, and one lime (dark) or olive (light) accent kept for the next action.

# Light theme first, then the dark theme with the prefix "dark-".
colors:
  primary: "#496700"
  accent-hover: "#395200"
  accent-soft: "#e8f2d3"
  accent-text: "#496700"
  on-primary: "#ffffff"
  bg: "#f4f6f1"
  surface: "#ffffff"
  surface-2: "#eef1e9"
  surface-3: "#e3e8db"
  border: "#d8dfd1"
  border-strong: "#b0b9a6"
  text: "#161914"
  text-2: "#42483d"
  text-3: "#545c4e"
  good: "#166534"
  good-soft: "#eaf7ef"
  warn: "#854d0e"
  warn-soft: "#fbf5e4"
  bad: "#b91c1c"
  bad-soft: "#fbeeee"
  dark-primary: "#cbff49"
  dark-accent-hover: "#dcff86"
  dark-accent-soft: "#283517"
  dark-accent-text: "#dcff86"
  dark-on-primary: "#111609"
  dark-bg: "#0b0d0a"
  dark-surface: "#131610"
  dark-surface-2: "#1b2017"
  dark-surface-3: "#252b20"
  dark-border: "#303528"
  dark-border-strong: "#58604c"
  dark-text: "#f2f6ec"
  dark-text-2: "#c1c9b5"
  dark-text-3: "#acb39f"
  dark-good: "#4ade80"
  dark-good-soft: "#10261a"
  dark-warn: "#fbbf24"
  dark-warn-soft: "#2a2110"
  dark-bad: "#f87171"
  dark-bad-soft: "#2c1414"

typography:
  display:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, Ubuntu, Cantarell, 'Noto Sans', 'Helvetica Neue', Arial, sans-serif"
    fontSize: 30px
    fontWeight: 600
    lineHeight: 1.25
  heading:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, Ubuntu, Cantarell, 'Noto Sans', 'Helvetica Neue', Arial, sans-serif"
    fontSize: 24px
    fontWeight: 600
    lineHeight: 1.25
  title:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, Ubuntu, Cantarell, 'Noto Sans', 'Helvetica Neue', Arial, sans-serif"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 1.25
  body:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, Ubuntu, Cantarell, 'Noto Sans', 'Helvetica Neue', Arial, sans-serif"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.55
  ui:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, Ubuntu, Cantarell, 'Noto Sans', 'Helvetica Neue', Arial, sans-serif"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 1.55
  label:
    fontFamily: "ui-monospace, 'SF Mono', 'Cascadia Mono', 'Segoe UI Mono', Menlo, Consolas, 'DejaVu Sans Mono', monospace"
    fontSize: 12px
    fontWeight: 600
    lineHeight: 1.4
  code:
    fontFamily: "ui-monospace, 'SF Mono', 'Cascadia Mono', 'Segoe UI Mono', Menlo, Consolas, 'DejaVu Sans Mono', monospace"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.5

rounded:
  r-sm: 4px
  r: 6px
  r-lg: 6px
  r-2xl: 8px
  r-3xl: 12px
  r-full: 999px

spacing:
  s-1: 4px
  s-2: 8px
  s-3: 12px
  s-4: 16px
  s-5: 24px
  s-6: 32px

components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    typography: "{typography.ui}"
    rounded: "{rounded.r-sm}"
    height: 40px
    padding: 0 16px
  button-primary-hover:
    backgroundColor: "{colors.accent-hover}"
    textColor: "{colors.on-primary}"
  button:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.text}"
    typography: "{typography.ui}"
    rounded: "{rounded.r-sm}"
    height: 40px
    padding: 0 16px
  nav-current:
    backgroundColor: "{colors.accent-soft}"
    textColor: "{colors.accent-text}"
    rounded: "{rounded.r-sm}"
    height: 36px
  card:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.text}"
    rounded: "{rounded.r-lg}"
    padding: 20px
  pill:
    backgroundColor: "{colors.surface-2}"
    textColor: "{colors.text-2}"
    typography: "{typography.label}"
    rounded: "{rounded.r-full}"
  pill-good:
    backgroundColor: "{colors.good-soft}"
    textColor: "{colors.good}"
    rounded: "{rounded.r-full}"
  pill-warn:
    backgroundColor: "{colors.warn-soft}"
    textColor: "{colors.warn}"
    rounded: "{rounded.r-full}"
  pill-bad:
    backgroundColor: "{colors.bad-soft}"
    textColor: "{colors.bad}"
    rounded: "{rounded.r-full}"
  page:
    backgroundColor: "{colors.bg}"
    textColor: "{colors.text}"
  caption:
    textColor: "{colors.text-3}"
    backgroundColor: "{colors.surface-3}"
  dark-button-primary:
    backgroundColor: "{colors.dark-primary}"
    textColor: "{colors.dark-on-primary}"
    typography: "{typography.ui}"
    rounded: "{rounded.r-sm}"
    height: 40px
    padding: 0 16px
  dark-button-primary-hover:
    backgroundColor: "{colors.dark-accent-hover}"
    textColor: "{colors.dark-on-primary}"
  dark-button:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-text}"
    typography: "{typography.ui}"
    rounded: "{rounded.r-sm}"
    height: 40px
    padding: 0 16px
  dark-nav-current:
    backgroundColor: "{colors.dark-accent-soft}"
    textColor: "{colors.dark-accent-text}"
    rounded: "{rounded.r-sm}"
    height: 36px
  dark-card:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-text}"
    rounded: "{rounded.r-lg}"
    padding: 20px
  dark-pill:
    backgroundColor: "{colors.dark-surface-2}"
    textColor: "{colors.dark-text-2}"
    typography: "{typography.label}"
    rounded: "{rounded.r-full}"
  dark-pill-good:
    backgroundColor: "{colors.dark-good-soft}"
    textColor: "{colors.dark-good}"
    rounded: "{rounded.r-full}"
  dark-pill-warn:
    backgroundColor: "{colors.dark-warn-soft}"
    textColor: "{colors.dark-warn}"
    rounded: "{rounded.r-full}"
  dark-pill-bad:
    backgroundColor: "{colors.dark-bad-soft}"
    textColor: "{colors.dark-bad}"
    rounded: "{rounded.r-full}"
  dark-page:
    backgroundColor: "{colors.dark-bg}"
    textColor: "{colors.dark-text}"
  dark-caption:
    textColor: "{colors.dark-text-3}"
    backgroundColor: "{colors.dark-surface-3}"
---

# Launchpad design

**Read this before you make or change a page.** Launchpad has two designs. They share every component and every rule
below; only the values differ. This file describes **Console**, the default, and the rules for both.

| Design | Feels like | Values | Described in |
| --- | --- | --- | --- |
| **Console** (default) | A technical console: square, monospace labels, lime or olive | [tokens.css](launchpad/ui/designs/console/tokens.css) | This file |
| **Studio** | Blue ink on cool paper: round, serif titles, ink blue | [tokens.css](launchpad/ui/designs/studio/tokens.css) | [Studio](launchpad/ui/designs/studio/DESIGN.md) |

The **token files win** where a document differs, and `launchpad/tests/test_designs.py` fails until they agree. To show
the designs, change them or add a third: [designs](launchpad/ui/designs/README.md).

## Overview

Calm, neutral and tool-like, modelled on the llama.cpp chat page. The user wants to know three things: does a model fit,
is it running, is it safe. Everything else is quieter than the answer. The first screen offers one clear next step;
rare options wait behind a disclosure. The pages use each system's own fonts and load nothing from the internet.

The values above are the light theme. The dark theme has the same names with the prefix `dark-`. In CSS a name is a
variable: `surface-2` is `var(--surface-2)`, `primary` is `var(--accent)`, `on-primary` is `var(--on-accent)`.

## Colors

| Role | Names | Use it for |
| --- | --- | --- |
| Accent | `primary`, `accent-hover`, `accent-soft`, `accent-text` | The next action, the current page, keyboard focus, links |
| Surfaces | `bg`, `surface`, `surface-2`, `surface-3` | The page, a card, a control's track or a hover, a chosen row |
| Lines | `border`, `border-strong` | The edge of a card; the edge of a button or a field |
| Words | `text`, `text-2`, `text-3` | The answer, the explanation, the caption |
| Status | `good`, `warn`, `bad`, each with `-soft` | A result, always with an icon and words |

Every pair of words and surface clears WCAG AA (4.5:1) in each design and theme. A test measures it.

## Typography

| Role | Size | Where |
| --- | --- | --- |
| `display` | `--fs-display`, 30px | The question on the first screen |
| `heading` | `--fs-heading`, 24px | The title of a page, in `--font-heading` |
| `title` | `--fs-title`, 18px | The title of a card |
| `body` | `--fs-body`, 16px | Text to read |
| `ui` | `--fs-sm`, 14px | Buttons, tabs, lists, help text |
| `label` | `--fs-caption`, 12px | Short labels, in `--font-label`, `--label-case` and `--label-spacing` |

Weight is 500 or 600 for headings and labels, never 700. Commands, readings and model names in a list
use `--mono`. The large model name on Home is a title: `--font-heading`.

## Layout

- Space comes in six steps, `--s-1` (4px) to `--s-6` (32px).
- The content column is at most 1120px wide. Forms and questions are narrower.
- `.workspace` puts a side panel beside the content. Below 820px the panel goes above it.
- A tool page opens with its title in a card.
- Pages work from 360px. The top bar is one row at 1280px and wraps below 1140px. Nothing scrolls sideways.

## Elevation & Depth

A card is a surface with a 1px border and at most `--shadow-1`. Only a thing that floats, such as the composer, uses
`--shadow-2`. Keyboard focus is a 2px accent outline; a field also gets the soft `--ring`.

## Shapes

Controls, fields and badges use `--r-sm`, menus `--r`, cards `--r-lg`, large surfaces `--r-2xl` and `--r-3xl`. `--r-full`
is only for pills, avatars, dots and bars. Console is nearly square (4 to 12px).

## Components

Use the shared class before you write CSS. See them all, in both designs, in the
[component sheet](launchpad/ui/designs/preview.html) (open it in a browser; it needs no server).

| Class | What it is |
| --- | --- |
| `.btn`, `.btn.primary`, `.btn.danger`, `.btn.small` | Buttons, 40px or 36px high. One primary per view |
| `.card`, `.notice` (`.info`, `.warn`, `.bad`) | A group of content; a message with an icon |
| `.tabs` with `.tab` | Tabs and either-or choices |
| `.pill` (`.good`, `.warn`, `.bad`, `.outline`, `.dot`, `.toggle`) | Status, badge, filter |
| `.cmd` with `.copy-btn` | A command to run, with a Copy button |
| `.workspace`, `.rail`, `.rail-item` | A side panel with views or filters |
| `.page-title`, `.section-title`, `.figure`, `.muted` | The type roles |

Build elements with `h()`, `icon()` and `fill()` from `launchpad/ui/_shared/core.js`. They insert text as text, never as HTML.

## Do's and Don'ts

Comments in the code and the tests cite these rules by number.

1. **Greys build the UI; colour is for meaning only.** One accent and the three status colours are the only colours. No
   gradient decoration, no second brand colour. The accent stays apart from the Guard's "all clear" green.
2. **The accent marks these things only:** the primary action, the current page in the top bar, keyboard focus, links,
   the decorative waveform of the running model, and on Home the "Ready on this computer" label and the load meters. Other
   chosen states (tabs, list rows) are a grey fill or a 1px `--text` ring.
3. **One corner scale**, see Shapes. Never a raw radius.
4. **Two control heights, never smaller:** 40px (`--h-md`) and 36px (`--h-sm`).
5. **Type is set by role, never by a raw size.** Headings and labels are weight 500 to 600.
6. **Depth is quiet.** Never border, shadow and gradient together.
7. **The content is the loudest thing.** The task, the answer or the status carries the weight.
8. **Simple by default, deep on request.** Plain words before jargon.
9. **A page with a prompt uses the composer:** one `--r-2xl` surface, a borderless text box, the run button inside it.
10. **Icons plus words, never emoji**, and never colour alone for a state. On a narrow screen a top bar button may drop
    its word, but it keeps its name and its tooltip.
11. **Every design works in light, dark and auto.** Each colour is a token, so the buttons need nothing per page. A
    component never names a design.
12. **The Guard's verdict is in the top bar** of every page the setup server serves, worked out by one function
    (`guardVerdict`). It is green only when the guard answered, a model is running and nothing was found. Before the
    first answer it says "checking"; when an answer fails or is late it says "no answer". Neither is green.
13. **One navigation bar:** Home, My models, Discover, Labs, Settings, Guard, in that order. The chat pages show it when
    the setup server started them; a terminal session has none.

## Ask an agent for a page

> Read `DESIGN.md`. Make a page for [task] in `launchpad/ui/[name]/index.html`. Use only the shared components and tokens.
> Write the scenario first in `launchpad/tests/pages/`, then the page. Check it in both designs, in light and in dark.
