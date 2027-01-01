# Pages and tests: read before you edit `launchpad/ui/`, `launchpad/tests/` or `launchpad/tools/ui_sync.py`

- Never edit between `LP-SHARED` markers in a page: change `launchpad/ui/_shared/` and run `python launchpad/tools/ui_sync.py` (rule 15).
  The values of each design are in `launchpad/ui/designs/console/tokens.css` and `launchpad/ui/designs/studio/tokens.css`.
  Icons plus words, never emoji, for state.
- The look is specified in `DESIGN.md` in the repository root: one set of components and rules, two designs. Check a change in both
  designs, in light and in dark (`test_designs.py`, `launchpad/tests/browser/shared_check.js`).
  A page's own CSS uses the `--r-*`, `--h-*`, `--fs-*` and colour tokens, never a raw value (`test_harness.TestDesignSpec`).
- Test a page's state machine with a scenario in the Node harnesses (`launchpad/tests/pages/*_harness.js`), not by grepping the HTML (rule 4).
- Tests must not depend on the machine (rule 2): pin platform, environment and PATH; use `launchpad/tests/fakes.py` and the fake
  llama-server. Run suites with `python launchpad/tests/run.py`, never bare `python -m unittest`.
- A skip needs a written reason of at least 8 characters, and the total is capped (`test_skips_are_few_and_explained`).
  Never skip, delete or loosen a test to get green (rule 17).
- No React here, on purpose: the pages have no build step and no packages. The parts of Vercel's React guidance that do
  not need React hold: work out a value from the state when you draw, do not store it twice; start requests that do not
  need each other together (`Promise.all`); put the effect of a click in its handler; one listener for a group, not one
  per item; read `localStorage` in a `try` and check the value.
- The pages and the server meet only at `/api/` addresses, called through `api()` in `launchpad/ui/_shared/core.js`
  (`test_designs.TestPageContract`).
