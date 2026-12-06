---
name: paper-translate
description: Faithfully translate an English academic paper (PDF) into Traditional Chinese, producing a side-by-side bilingual PDF that keeps the original layout and an HTML page with paragraph-by-paragraph comparison (questionable segments highlighted). The workflow uses a glossary, automatic number/citation/acronym checks, blind back-translation and a meaning review so the translation matches what the authors meant. Use when the user asks to translate a paper, article or PDF into Chinese, or says "論文翻譯", "翻譯這篇", "bilingual" or "side-by-side translation".
---

# paper-translate (fidelity first)

Claude does the translation itself (no external API). `scripts/pt.py` extracts segments, runs checks and renders the outputs.
Script: `scripts/pt.py` inside this skill folder (usually `~/.claude/skills/paper-translate/scripts/pt.py`; written `pt` below, run it as `python <full path>`).
Talk to the user in the language they use.

**Where files go**
- Default: work files in `<name>_translate/` next to the PDF; outputs `<name>_bilingual.pdf` and `<name>_side_by_side.html` next to the PDF.
- One folder per paper: pass the global option `pt --out <paper folder> <subcommand> <pdf>` (`--out` goes before the subcommand, on every call). Outputs go to that folder, work files to `<paper folder>/_work/`.
- Or set the env var `PT_OUTPUT_ROOT=<root>`: any PDF under that root uses its own folder as the paper folder. Suggested habit: create `<FirstAuthorYear>_<short title>` under the root and copy the PDF into it first.
- If the user has said where outputs should go, follow that.

Requirements: Python 3.9+, `pymupdf` (`pip install pymupdf` if missing), a CJK font.
The script looks for Microsoft JhengHei (Windows), PingFang (macOS) and Noto Sans CJK (Linux); otherwise set `PT_FONT=<font file>` (and optionally `PT_FONT_BOLD`).

## Steps

### 1. Extract segments
`pt extract <pdf>` → `segments.json`. Each segment has an id (e.g. `p3-002`), page, bbox and kind (heading / body / caption).
Segments left untranslated get a `keep` reason (url or email, formula, references, no text).
Check the counts. If the PDF is scanned (almost no text), stop and tell the user it needs OCR first.
Read any `WARNING` lines: a long segment kept as a formula may be a real paragraph.

### 2. Read the whole paper, then write a glossary and a summary
Read every segment in `segments.json` before translating anything. Write two files in the work folder:
- `glossary.json`: `[{"en": "window level", "zh": "窗位", "note": "display parameter, not 視窗等級"}]`
  Include technical terms, the meaning of ambiguous words in this paper, and easy-to-mistranslate phrases (e.g. daily practice = 日常臨床實務).
- `summary.md`: 5–10 lines covering the research question, methods, main results and terminology conventions. This is the background for any subagents.
After writing the glossary, list the most important renderings for the user and invite comments (do not stop and wait).

### 3. Translate
`pt batches <pdf> 25` writes the segments to translate as text batches of 25 (`batches/batch_01.txt`, ...).
Write each batch's result to `translations/batch_01.json`:
```json
{"p3-000": {"zh": "日常臨床實務中……"},
 "p4-002": {"zh": "……", "note": "sensitivity here is the statistical measure", "flag": false}}
```
- Fewer than about 150 segments: translate them yourself in the main conversation to keep the full context.
- Longer papers: send each batch to a subagent in parallel. Give it the paths of `summary.md` and `glossary.json`, the full translation rules below, and the JSON file to write.

**Translation rules (faithful first, fluent second)**
1. Add nothing, drop nothing, do not rewrite. Translate every claim, qualifier and exception. Put any explanation the original does not contain in `note`, not in `zh`.
2. Keep hedging strength: may/might = 可能; suggest = 顯示、暗示; indicate = 指出; show/demonstrate = 顯示、證明; prove = 證實. Never turn speculation into a conclusion or a conclusion into speculation.
3. Keep logical relations: cause and effect, contrast, concession (however, although, whereas), scope (all / some / most / only), negation. Never swap subject and object.
4. Copy numbers, units, percentages, statistics (p, CI, ±), citation numbers [3] and figure/table labels (Fig 2, Table 1) exactly. No conversion, no rounding.
5. Keep acronyms in English: first occurrence as 卷積神經網路（CNN）, afterwards CNN alone.
6. Keep names of people, institutions, journals, instruments, software and datasets in the original.
7. Use the glossary for every term. For terms not in it, use the usual Taiwanese academic rendering (資料, 網路, 影像, 演算法, 軟體).
8. Sentences split across pages or columns (segment starts in lowercase, or the previous one is unfinished): read the neighbours for meaning, but translate only this segment's own words.
9. If the original is ambiguous, has a typo or seems wrong: translate it as written, do not correct it, explain in `note` and set `"flag": true`.
10. Translate headings, table cells and captions too. Author names and running journal headers may stay in the original (set `zh` to the original text).

### 4. Merge and automatic checks
`pt merge <pdf>` (lists missing segments; translate them) → `pt check <pdf>`.
Checks: numbers missing or added, citations missing, acronyms not kept, suspicious length (possible omission or addition). Results go to `report.json`.

### 5. Blind back-translation
`pt backsrc <pdf>` writes `back_input.json`, which contains only the Chinese.
Give a subagent (or, without subagents, a fresh conversation) only the path of `back_input.json`, with this instruction: "Translate each Chinese segment back into English faithfully. Do not polish or add anything. Do not read segments.json or any source text in the same folder. Write `{id: english}` to back.json."
The back-translator never sees the original, so any difference between the back-translation and the source shows where the Chinese itself conveys a different meaning.

### 6. Meaning review, segment by segment
`pt review <pdf>` prints EN (source) / ZH (translation) / BACK (back-translation) for each segment.
Compare the **meaning** of EN and BACK, not the wording. Look at:
negation, quantity and scope, hedging strength, direction of causation, what is compared with what, who did what, conditions and exceptions, and dropped clauses.
Also resolve every item in `report.json`.
For long papers, split the review output and give it to a subagent with strong reasoning; ask it to report only problem segments and suggested fixes.

Write the results to `fixes.json` (it overrides the original translations):
```json
{"p6-003": {"zh": "corrected translation", "note": "the original translation dropped 'except'"},
 "p1-015": {"verified": "date reformatted for Chinese; all numbers present"},
 "p8-001": {"flag": true, "note": "'it' is ambiguous in the source: the CNN or the dataset"}}
```
- Clearly mistranslated → give a new `zh` (optionally with `note`).
- False positive from the automatic check → put the reason in `verified` (the yellow highlight goes away and the reason is shown).
- Cannot tell what the authors meant → `flag: true` with a `note` for the user (stays highlighted).
Corrected segments need no new back-translation, but compare them with the source again yourself.

### 7. Output
`pt merge <pdf>` → `pt check <pdf>` → `pt render <pdf>`.
Rendering takes about 0.5 s per segment (2–3 minutes for an 11-page paper): give the shell call a timeout of 300000 ms or run it in the background.
render lists segments whose text had to be shrunk a lot to fit; the full translation is always in the HTML page.
Tell the user where the PDF and HTML are (or send them if the environment has a file-sending tool) and report: total segments, how many were corrected, how many remain flagged (ids and reasons), and the key glossary choices.

## Notes
- Tables are split into one segment per cell (purely numeric cells are kept automatically); translate headers and row labels cell by cell.
- Re-running extract after translation has started can change segment ids: back up the old `segments.json`, map old translations to new ids by source text, then translate what is missing.
- When comparing back-translations, watch the scope of modifiers: e.g. whether "for each category" applies to all metrics or only some. The translation must not be more specific or stronger than the source.

## Known limitations
- Scanned PDFs have no text layer and need OCR first.
- Formulas and references are not translated; neither is text inside images (e.g. a flowchart that is a picture).
- Two-column papers work, but with very complex layouts some segments are shrunk in the PDF; the HTML page is the reference.
