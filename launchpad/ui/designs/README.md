# Designs

Launchpad has two designs. A design is a set of values. The components use only the names, so a design changes the look
of every page and no page knows which one is on.

| Design | For | Rules and values |
| --- | --- | --- |
| **Console** (default) | People who like a terminal | [DESIGN.md](../../../DESIGN.md), [tokens.css](console/tokens.css) |
| **Studio** | A talk, a class, a first visit | [DESIGN.md](studio/DESIGN.md), [tokens.css](studio/tokens.css) |

## Show them

- **On any page:** press the design button in the top bar (**Console** or **Studio**). The theme button beside it
  changes light and dark. The choice stays for the next visit.
- **With a link:** add `?design=studio&theme=dark` to the address of an open page. `design` is `console` or `studio`.
  `theme` is `light`, `dark` or `system`.
- **With nothing installed:** open [preview.html](preview.html) in a browser. It shows every part in both designs.

## Change a value

1. Edit the `tokens.css` of the design. Each value is written once, for light and for dark.
2. Write the same value at the top of its `DESIGN.md`. Agents read that file.
3. Run these commands. The first copies the values into the pages. The second checks the names, the contrast (WCAG AA) and both files.

```bash
python launchpad/tools/ui_sync.py
python launchpad/tests/run.py -k test_designs
```

## Add a design

1. Copy the `studio` folder and give it a short name. Change the values in `tokens.css`. Keep every name.
2. Change its `DESIGN.md`: say what the design is for and what is different.
3. Add the name to `DESIGNS` in `launchpad/ui/_shared/core.js`.
4. Add it to the lists in `launchpad/tests/test_designs.py` and `launchpad/tests/browser/shared_check.js`.
5. Make its two pictures with `python launchpad/tools/docs-media/capture.py --only designs`
   ([what it needs](../../tools/docs-media/README.md)). Show them in the project README, with the link `?design=<name>`.
6. Run the two commands above. No component changes.

You can ask a coding agent to do this. Give it an example from
[awesome-design-md](https://github.com/VoltAgent/awesome-design-md), a collection of such files, and say: *"Read DESIGN.md
and launchpad/ui/designs/README.md. Add a design named paper, inspired by this file."* Take the idea, not another
company's brand, logo or fonts.

## Where the idea comes from

The `DESIGN.md` format (tokens at the top, then fixed sections) is Google's
[design.md](https://github.com/google-labs-code/design.md). The collection above showed how to use it for agents. Both designs here
are our own: no values were copied from the collection.
