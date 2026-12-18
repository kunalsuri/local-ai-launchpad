---
paths:
  - "launchpad/ui/**"
  - "launchpad/tests/**"
  - "launchpad/tools/ui_sync.py"
---

# Pages and tests (loaded when you touch ui/ or tests/)

- Never edit between `LP-SHARED` markers in a page: change `launchpad/ui/_shared/` and run `python launchpad/tools/ui_sync.py` (rule 15).
  Icons plus words, never emoji, for state.
- The look is specified in `launchpad/ui/DESIGN.md` (greys plus one accent, lime in dark mode and olive in light, for the primary action, current page and focus; one corner scale, two control heights, type roles).
  A page's own CSS uses the `--r-*`, `--h-*`, `--fs-*` and colour tokens, never a raw value (`test_harness.TestDesignSpec`).
- Test a page's state machine with a scenario in the Node harnesses (`launchpad/tests/*_harness.js`), not by grepping the HTML (rule 4).
- Tests must not depend on the machine (rule 2): pin platform, environment and PATH; use `launchpad/tests/fakes.py` and the fake
  llama-server. Run suites with `python launchpad/tests/run.py`, never bare `python -m unittest`.
- A skip needs a written reason of at least 8 characters, and the total is capped (`test_skips_are_few_and_explained`).
  Never skip, delete or loosen a test to get green (rule 17).
