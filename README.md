# paper-translate: a faithful paper translator (agent skill)

Translates English academic papers (PDF) into **Traditional Chinese** and produces:

- **A side-by-side PDF**: the original on the left, Chinese on the right, keeping the original layout as far as possible.
- **An HTML review page**: each English paragraph next to its Chinese translation, with questionable segments highlighted, translator's notes and the glossary.

It is an [Agent Skill](https://agentskills.io), so it works with coding agents that support the shared skill format, such as Claude Code, Codex and Gemini CLI.

The focus is **fidelity**: the translation should say what the authors meant, with nothing added, nothing dropped and the same strength of claims.

## How fidelity is checked

1. **Read the whole paper first**, then build a glossary and a summary so terminology stays consistent.
2. **Translation rules**: keep hedging (may / suggest / show), copy numbers, citations and figure/table labels exactly, and translate errors in the original as written (with a note) instead of silently fixing them.
3. **Automatic checks**: missing or extra numbers, missing citations, acronyms not kept, suspicious length.
4. **Blind back-translation**: a separate agent that never sees the original translates the Chinese back into English, and the meaning is compared with the source.
5. **Segment-by-segment review**: negation, scope, causation, comparisons and so on are compared; errors are fixed and anything uncertain is flagged for you.

## Requirements

- A coding agent that supports Agent Skills and can read/write files and run Python, e.g. Claude Code, Codex or Gemini CLI.
  The agent's own model does the translating; no separate translation API is needed.
  Chat-only web apps (ChatGPT or Gemini in the browser) cannot run the script and are not supported.
- Python 3.9+ and PyMuPDF: `pip install pymupdf`
- A CJK font: Microsoft JhengHei (Windows), PingFang (macOS) or Noto Sans CJK (Linux) is found automatically

## Install

With the [skills CLI](https://github.com/vercel-labs/skills):

```bash
# Claude Code
npx skills add Aslan035/-paper-translate --skill paper-translate -g -a claude-code
# Codex
npx skills add Aslan035/-paper-translate --skill paper-translate -g -a codex
# Gemini CLI
npx skills add Aslan035/-paper-translate --skill paper-translate -g -a gemini-cli
```

Run `npx skills add Aslan035/-paper-translate` without `-a` to pick from the agents installed on your machine.

Or manually: copy the `skills/paper-translate` folder into your agent's skills folder,
e.g. `~/.claude/skills/` (Claude Code), `~/.agents/skills/` (Codex) or `~/.gemini/skills/` (Gemini CLI).

## Usage

In your agent:

```
Translate /path/to/paper.pdf with paper-translate
```

By default the outputs are written next to the PDF:

- `<name>_bilingual.pdf`
- `<name>_side_by_side.html`
- `<name>_translate/`: work files (glossary, translations, check report, back-translation)

To change a translation, edit `fixes.json` in the work folder and ask the agent to render again.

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
- Translation quality depends on the model behind your agent.
- So far tested only with Claude Code; reports from other agents are welcome.

## License

[GNU AGPL-3.0](LICENSE), because the project depends on [PyMuPDF](https://github.com/pymupdf/PyMuPDF), which is released under AGPL-3.0 (or an Artifex commercial license).
