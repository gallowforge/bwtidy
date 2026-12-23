# bwtidy: the README's look

**The idea.** bwtidy has no screen. What it produces is text in a terminal, so the README shows that text and nothing drawn on top of it.

**One picture.** The README opens with a single image: the full `audit` report on the invented sample vault, as a plain terminal window. Every other session in the README is a fenced `console` block with real output, which a reader can select, search and copy.

**The window.** Flat fill, a one-pixel border in GitHub's border colour, corners rounded by 10 px, nothing outside the window: no shadow, no title bar, no background. The image is 1680 px wide and shown at 840, so the border and the text stay sharp on a dense display.

**Themes.** Two files, chosen by the reader's GitHub theme through `<picture>`.

| | Dark | Light |
| --- | --- | --- |
| Window | `#0d1117` | `#ffffff` |
| Border | `#30363d` | `#d0d7de` |
| Text | `#e6edf3` | `#1f2328` |
| Prompt sign | `#8b949e` | `#656d76` |

**Type.** One monospace face at one size (15 px on a 21 px line at display size), one text colour. Only the `$` of the prompt is dimmed, because it is not part of the output. Ligatures are off, so `--demo` shows the two hyphens that were typed.

**Truth.** The picture is drawn from a run made at the moment it is generated: `docs/readme/src/hero.py` runs `python3 bwtidy.py --demo audit` in an empty folder and draws exactly the lines it printed. Nothing is added, removed or reworded. If the report changes, the picture is redrawn, never edited.

**Social preview.** `social.png` (1280 x 640) is the name, the one-line promise and the first section of the same run, in the dark colours.

**Rebuild.** `make hero`. It needs Pillow and a monospace TrueType font: JetBrains Mono when fontconfig finds it, otherwise DejaVu Sans Mono, or the file named in `BWTIDY_HERO_FONT`.
