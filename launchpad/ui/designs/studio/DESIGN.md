---
version: alpha
name: Launchpad Studio
description: Blue ink on cool paper. Round corners, serif page titles, plain sentence-case labels, and one ink-blue accent. Calm enough for a talk, a class or a first visit.

# Light theme first, then the dark theme with the prefix "dark-".
colors:
  primary: "#2340c8"
  accent-hover: "#1a31a0"
  accent-soft: "#dfe5fc"
  accent-text: "#2340c8"
  on-primary: "#ffffff"
  bg: "#eef1f8"
  surface: "#ffffff"
  surface-2: "#f1f4fb"
  surface-3: "#e0e6f4"
  border: "#d5dcec"
  border-strong: "#a3aecb"
  text: "#131a35"
  text-2: "#3c4668"
  text-3: "#515b7c"
  good: "#14613a"
  good-soft: "#e2f5ea"
  warn: "#7c4708"
  warn-soft: "#fcf1da"
  bad: "#b01c2e"
  bad-soft: "#fdeaec"
  dark-primary: "#aebdff"
  dark-accent-hover: "#c9d3ff"
  dark-accent-soft: "#2b3870"
  dark-accent-text: "#c3ceff"
  dark-on-primary: "#10152b"
  dark-bg: "#10152b"
  dark-surface: "#181f3b"
  dark-surface-2: "#202849"
  dark-surface-3: "#2b3459"
  dark-border: "#303a61"
  dark-border-strong: "#5c6895"
  dark-text: "#eff2fc"
  dark-text-2: "#c5cce6"
  dark-text-3: "#aeb7d6"
  dark-good: "#6fe0a0"
  dark-good-soft: "#16352f"
  dark-warn: "#f7c65a"
  dark-warn-soft: "#372f26"
  dark-bad: "#ff9aa2"
  dark-bad-soft: "#3d2136"

typography:
  display:
    fontFamily: "Charter, 'Bitstream Charter', 'Sitka Text', Cambria, 'Noto Serif', 'DejaVu Serif', Georgia, serif"
    fontSize: 30px
    fontWeight: 600
    lineHeight: 1.25
  heading:
    fontFamily: "Charter, 'Bitstream Charter', 'Sitka Text', Cambria, 'Noto Serif', 'DejaVu Serif', Georgia, serif"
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
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, Ubuntu, Cantarell, 'Noto Sans', 'Helvetica Neue', Arial, sans-serif"
    fontSize: 12px
    fontWeight: 600
    lineHeight: 1.4
  code:
    fontFamily: "ui-monospace, 'SF Mono', 'Cascadia Mono', 'Segoe UI Mono', Menlo, Consolas, 'DejaVu Sans Mono', monospace"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.5

rounded:
  r-sm: 10px
  r: 12px
  r-lg: 16px
  r-2xl: 20px
  r-3xl: 24px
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

# Studio

The second design of Launchpad. The rules and the components are the same as Console's: read the
[main DESIGN.md](../../../../DESIGN.md) first. This page says what is different, and why. The
[token file](tokens.css) wins where they differ.

## Overview

Ink on paper: a notebook for someone who meets local AI for the first time. Deep blue takes the place of black, pages are
cool paper white, and titles look printed. It is made for a projector, a class or a demo to people who do not work in a
terminal. Use Console when the audience does.

## Colors

One accent, ink blue (`primary`), on white cards over cool paper (`bg`). The words are blue-black, never pure black. Dark
mode is a night-blue page with a pale blue accent; it is not grey. Blue stays far from the green, amber and red of the
status colours, so a Guard state is never mistaken for an action.

## Typography

Page titles and the large model name on Home use a serif that the system already has (`--font-heading`: Charter, Sitka or
Cambria). Everything else is the system's UI font. Labels are in sentence case with normal spacing: no capitals, no
monospace. Commands, readings and model names in a list stay monospace, because a person copies or compares them.

## Layout

The same grid, steps and control heights as Console. A page never moves when the design changes, apart from the width
of words.

## Elevation & Depth

White cards on tinted paper show their own edge, so shadows stay faint. Shadows are blue-black, not grey.

## Shapes

Round: 10px for controls, 16px for cards, 20 and 24px for large surfaces. The steps keep a control inside a card looking
nested, not equal.

## Components

Nothing is added. A component that needs a special case for Studio is a wrong token: fix the token, or make a new one in
both files.

## Do's and Don'ts

- Do keep the serif for one title: the page title, or the large model name on Home. A second serif line makes the page look like an article.
- Do let white space separate groups before you add a line.
- Don't use the accent for decoration. One blue button per view.
- Don't put capitals or wide letter spacing back into labels.
