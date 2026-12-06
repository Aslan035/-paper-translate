# paper-translate: a faithful paper translator (Claude Code skill)

Translates English academic papers (PDF) into **Traditional Chinese** and produces:

- **A side-by-side PDF**: the original on the left, Chinese on the right, keeping the original layout as far as possible.
- **An HTML review page**: each English paragraph next to its Chinese translation, with questionable segments highlighted, translator's notes and the glossary.

The focus is **fidelity**: the translation should say what the authors meant, with nothing added, nothing dropped and the same strength of claims.

## How fidelity is checked

1. **Read the whole paper first**, then build a glossary and a summary so terminology stays consistent.
2. **Translation rules**: keep hedging (may / suggest / show), copy numbers, citations and figure/table labels exactly, and translate errors in the original as written (with a note) instead of silently fixing them.
3. **Automatic checks**: missing or extra numbers, missing citations, acronyms not kept, suspicious length.
4. **Blind back-translation**: a separate agent that never sees the original translates the Chinese back into English, and the meaning is compared with the source.
5. **Segment-by-segment review**: negation, scope, causation, comparisons and so on are compared; errors are fixed and anything uncertain is flagged for you.

## Requirements

- [Claude Code](https://docs.claude.com/en/docs/claude-code) (Claude does the translating; no separate API key needed)
- Python 3.9+ and PyMuPDF: `pip install pymupdf`
- A CJK font: Microsoft JhengHei (Windows), PingFang (macOS) or Noto Sans CJK (Linux) is found automatically

## Install

With the [skills CLI](https://github.com/vercel-labs/skills):

```bash
npx skills add Aslan035/-paper-translate --skill paper-translate -g -a claude-code
```

Or manually: copy the `skills/paper-translate` folder into `~/.claude/skills/`.

## Usage

In Claude Code:

```
Translate /path/to/paper.pdf with paper-translate
```

By default the outputs are written next to the PDF:

- `<name>_bilingual.pdf`
- `<name>_side_by_side.html`
- `<name>_translate/`: work files (glossary, translations, check report, back-translation)

To change a translation, edit `fixes.json` in the work folder and ask Claude to render again.

### Optional settings (environment variables)

| Variable | Purpose |
|---|---|
| `PT_OUTPUT_ROOT` | Root folder; PDFs under it are organised one folder per paper |
| `PT_FONT` | Path to a CJK font file, if none is found automatically |
| `PT_FONT_BOLD` | Path to a bold CJK font file (optional) |

You can also run the script directly: `python pt.py --out <paper folder> render paper.pdf` (`python pt.py -h` lists all commands).

## Known limitations

- Scanned PDFs have no text layer and need OCR first.
- Formulas, references and text inside images are not translated.
- With complex layouts some segments are shrunk in the PDF; the HTML page always has the full text.
- Rendering takes about 0.5 s per segment, 2–3 minutes for an 11-page paper.
- Machine translation can still be wrong: check the original for anything important.

## License

[GNU AGPL-3.0](LICENSE), because the project depends on [PyMuPDF](https://github.com/pymupdf/PyMuPDF), which is released under AGPL-3.0 (or an Artifex commercial license).
