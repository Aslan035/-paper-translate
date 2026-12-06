# -*- coding: utf-8 -*-
"""Helper script for the paper-translate skill (the translation itself is done by the AI agent).

Usage:
  python pt.py extract  <paper.pdf>          extract segments -> <work>/segments.json
  python pt.py batches  <paper.pdf> [N]      split segments to translate into text batches of N
  python pt.py merge    <paper.pdf>          merge translations/*.json (+ fixes.json) -> translations.json
  python pt.py backsrc  <paper.pdf>          write Chinese-only back_input.json for blind back-translation
  python pt.py check    <paper.pdf>          check numbers, citations, acronyms, length -> report.json
  python pt.py review   <paper.pdf> [ids...] print EN / ZH / BACK for each segment
  python pt.py render   <paper.pdf>          write the side-by-side PDF and the HTML review page

Output location:
  Default: work files in <paper>_translate/, outputs next to the PDF.
  --out <dir> (before the subcommand): outputs go to <dir>, work files to <dir>/_work/.
  PT_OUTPUT_ROOT env var: PDFs anywhere under this folder use their own folder as --out.
Fonts: set PT_FONT / PT_FONT_BOLD to a CJK font file; otherwise Microsoft JhengHei,
PingFang or Noto Sans CJK is searched for automatically.
"""
import sys
import os
import re
import json
import html
import glob
import argparse
from pathlib import Path

import pymupdf

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

# CJK fonts: PT_FONT / PT_FONT_BOLD override; otherwise the first existing candidate is used
FONT_CANDIDATES = [
    (r"C:\Windows\Fonts\msjh.ttc", r"C:\Windows\Fonts\msjhbd.ttc"),            # Windows: Microsoft JhengHei
    ("/System/Library/Fonts/PingFang.ttc", None),                                   # macOS: PingFang
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", None),                           # macOS fallback
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
     "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),                       # Debian / Ubuntu
    ("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
     "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc"),                     # Fedora
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
     "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc"),                            # Arch
]


def find_fonts():
    """Return (regular, bold) font paths; bold falls back to regular."""
    env = os.environ.get("PT_FONT")
    if env:
        cands = [(env, os.environ.get("PT_FONT_BOLD"))]
    else:
        cands = FONT_CANDIDATES
    for reg, bold in cands:
        if Path(reg).is_file():
            return Path(reg), Path(bold) if bold and Path(bold).is_file() else Path(reg)
    sys.exit("No CJK font found. Install Noto Sans CJK or set PT_FONT=<path to a font file>.")


# ---------- common ----------
# Optional: with PT_OUTPUT_ROOT set, a PDF anywhere under that folder is treated as
# living in its own paper folder (outputs there, work files in <folder>/_work/).
ROOT = Path(os.environ["PT_OUTPUT_ROOT"]).expanduser() if os.environ.get("PT_OUTPUT_ROOT") else None
OUT = None  # paper folder given by the global --out option


def paper_dir(pdf):
    """Paper folder: --out if given; the folder of a PDF under PT_OUTPUT_ROOT; else None (outputs next to the PDF)."""
    p = Path(pdf).resolve()
    if OUT:
        d = Path(OUT).resolve()
    elif ROOT and ROOT.resolve() in p.parents:
        d = p.parent
    else:
        return None
    d.mkdir(parents=True, exist_ok=True)
    return d


def out_path(pdf, suffix):
    p = Path(pdf).resolve()
    return (paper_dir(p) or p.parent) / (p.stem + suffix)


def wd(pdf):
    p = Path(pdf).resolve()
    base = paper_dir(p)
    d = base / "_work" if base else p.with_name(p.stem + "_translate")
    d.mkdir(exist_ok=True)
    return d


def load(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def dump(obj, path):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- extract ----------
def line_text(l):
    return "".join(s["text"] for s in l["spans"])


def line_size(l):
    return max((s["size"] for s in l["spans"] if s["text"].strip()), default=0)


def line_font(l):
    spans = [s for s in l["spans"] if s["text"].strip()]
    return spans[0]["font"].split("-")[0] if spans else ""


def line_math(l):
    """Number of characters in this line set in a math font."""
    return sum(len(s["text"].strip()) for s in l["spans"]
               if re.search(r"Math|Symbol|CMSY|CMMI|CMEX|MT-Extra", s["font"]))


def line_bold(l):
    spans = [s for s in l["spans"] if s["text"].strip()]
    return bool(spans) and all((s["flags"] & 16) or "Bold" in s["font"] for s in spans)


def join_lines(lines):
    out = ""
    for t in lines:
        t = t.strip()
        if not t:
            continue
        if not out:
            out = t
        elif re.search(r"[a-z]-$", out) and re.match(r"[a-z]", t):
            out = out[:-1] + t          # de-hyphenate: commu- nications -> communications
        elif out.endswith(("-", "/")):
            out += t
        else:
            out += " " + t
    return re.sub(r"\s+", " ", out).strip()


def auto_keep(t):
    s = t.strip()
    if len(s) < 2:
        return "too short"
    if not re.search(r"[A-Za-z]{2,}", s):
        return "no text"
    if re.fullmatch(r"(a1+\s*)+", s):
        return "hidden marker"
    if re.fullmatch(r"\*?\s*\S+@\S+", s) or re.fullmatch(r"(https?://|doi:|www\.)\S+", s):
        return "url or email"
    return None


def cmd_extract(a):
    doc = pymupdf.open(a.pdf)
    segs = []
    in_refs = False
    for pno, page in enumerate(doc):
        n = 0
        for b in page.get_text("dict", sort=False)["blocks"]:
            if b["type"] != 0:
                continue
            groups, cur, prev = [], None, None
            # Table: two lines in the same row side by side -> one segment per cell, so a row is not squashed together
            lbs = [l["bbox"] for l in b["lines"] if line_text(l).strip()]
            tabular = any(q[1] < p[3] - 1 and p[1] < q[3] - 1 and (q[0] > p[2] + 3 or p[0] > q[2] + 3)
                          for i, p in enumerate(lbs) for q in lbs[i + 1:])
            for l in b["lines"]:
                t = line_text(l)
                if not t.strip():
                    continue
                sz, bd, bb = line_size(l), line_bold(l), l["bbox"]
                new = cur is None or tabular
                if cur is not None and not tabular:
                    if abs(sz - cur["size"]) > 0.6 or bd != cur["bold"]:
                        new = True                      # size or weight changed: split heading from body
                    elif bd and line_font(l) != cur["font"]:
                        new = True                      # two adjacent headings of different levels
                    elif prev is not None:
                        lh = max(prev[3] - prev[1], 1)
                        prev_txt = cur["lines"][-1].rstrip()
                        if bb[1] - prev[3] > 0.6 * lh:   # paragraph gap
                            new = True
                        elif bb[0] > cur["x0"] + 6 and re.search(r"[.:?!)\]]$", prev_txt):
                            new = True                  # first-line indent starts a new paragraph
                if new:
                    cur = {"size": sz, "bold": bd, "font": line_font(l), "math": 0, "x0": bb[0], "lines": [], "rect": pymupdf.Rect(bb)}
                    groups.append(cur)
                cur["lines"].append(t)
                cur["math"] += line_math(l)
                cur["rect"] |= pymupdf.Rect(bb)
                prev = bb
            for g in groups:
                text = join_lines(g["lines"])
                if not text:
                    continue
                kind = "body"
                if re.match(r"(Fig|Figure|Table|S\d+ (Fig|Table))\.? ?\d", text):
                    kind = "caption"
                elif (g["bold"] or g["size"] >= 11.5) and len(text.split()) <= 20:
                    kind = "heading"
                seg = {
                    "id": f"p{pno + 1}-{n:03d}",
                    "page": pno,
                    "bbox": [round(x, 2) for x in g["rect"]],
                    "size": round(g["size"], 1),
                    "bold": g["bold"],
                    "kind": kind,
                    "text": text,
                }
                if kind == "heading" and re.fullmatch(r"(References|Bibliography|Literature Cited|參考文獻)", text, re.I):
                    in_refs = True
                    seg["kind"] = "heading"
                k = auto_keep(text)
                words = len(re.findall(r"[A-Za-z]{3,}", text))
                if g["math"] and (g["math"] >= 0.05 * len(text) or words < 6):
                    k = "formula"
                elif in_refs and not re.fullmatch(r"References|Bibliography|Literature Cited", text, re.I)                         and not re.search(r"\d+ / \d+$|^PLOS ONE$", text):
                    k = "references"
                if k:
                    seg["keep"] = k
                segs.append(seg)
                n += 1
    d = wd(a.pdf)
    dump(segs, d / "segments.json")
    for s in segs:
        if s.get("keep") in ("formula", "no text") and len(s["text"].split()) > 20:
            print(f"WARNING: {s['id']} has {len(s['text'].split())} words but is kept as '{s['keep']}' (not translated); please check: {s['text'][:60]}")
    todo = [s for s in segs if "keep" not in s]
    print(f"{len(segs)} segments: {len(todo)} to translate, {len(segs) - len(todo)} kept as-is")
    print(f"Output: {d / 'segments.json'}")


# ---------- batches ----------
def cmd_batches(a):
    d = wd(a.pdf)
    segs = [s for s in load(d / "segments.json") if "keep" not in s]
    bdir = d / "batches"
    bdir.mkdir(exist_ok=True)
    for f in bdir.glob("*.txt"):
        f.unlink()
    n = a.n
    for i in range(0, len(segs), n):
        part = segs[i:i + n]
        lines = [f"### {s['id']} [{s['kind']}]\n{s['text']}\n" for s in part]
        (bdir / f"batch_{i // n + 1:02d}.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"{(len(segs) + n - 1) // n} batches written to {bdir}")


# ---------- merge ----------
def all_translations(d):
    tr = {}
    for f in sorted(glob.glob(str(d / "translations" / "*.json"))):
        for k, v in load(f, {}).items():
            tr[k] = v if isinstance(v, dict) else {"zh": v}
    fixes = load(d / "fixes.json", {})
    for k, v in fixes.items():           # reviewed fixes override the original translation
        base = tr.get(k, {})
        base.update(v if isinstance(v, dict) else {"zh": v})
        tr[k] = base
    return tr


def cmd_merge(a):
    d = wd(a.pdf)
    tr = all_translations(d)
    dump(tr, d / "translations.json")
    segs = [s for s in load(d / "segments.json") if "keep" not in s]
    miss = [s["id"] for s in segs if s["id"] not in tr]
    print(f"Merged {len(tr)} segments; missing {len(miss)}" + (f": {', '.join(miss)}" if miss else ""))


def cmd_backsrc(a):
    d = wd(a.pdf)
    tr = load(d / "translations.json", {})
    dump({k: v["zh"] for k, v in tr.items()}, d / "back_input.json")
    print(f"Back-translation input: {d / 'back_input.json'} (Chinese only, no source text)")


# ---------- check ----------
NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
CITE_RE = re.compile(r"\[(\d[\d,\s–-]*)\]")
ACR_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,}(?:-[A-Z0-9]+)?\b")
FW = str.maketrans("０１２３４５６７８９．，", "0123456789.,")


MONTHS = {m: str(i + 1) for i, m in enumerate(
    "January February March April May June July August September October November December".split())}


def nums(t):
    t = t.translate(FW)
    out = {MONTHS[m] for m in re.findall(r"\b(" + "|".join(MONTHS) + r")\b", t)}
    for m in NUM_RE.findall(t):
        m = m.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+", m) else m
        out.add(m)
    return out


def cites(t):
    out = set()
    for m in CITE_RE.findall(t.translate(FW)):
        for part in re.split(r"[,\s]+", m):
            if part:
                out.add(part)
    return out


def cmd_check(a):
    d = wd(a.pdf)
    segs = load(d / "segments.json")
    tr = load(d / "translations.json", {})
    report = {}
    for s in segs:
        if "keep" in s:
            continue
        src, issues = s["text"], []
        t = tr.get(s["id"])
        if not t or not t.get("zh", "").strip():
            report[s["id"]] = ["Missing: no translation"]
            continue
        zh = t["zh"]
        miss_n = {n for n in nums(src) - nums(zh) if not (len(n) == 1 and n in "0123456789" and n in zh)}
        if miss_n:
            issues.append("Numbers missing: " + ", ".join(sorted(miss_n)))
        extra_n = nums(zh) - nums(src)
        if extra_n:
            issues.append("Numbers not in source: " + ", ".join(sorted(extra_n)))
        miss_c = cites(src) - cites(zh)
        if miss_c:
            issues.append("Citations missing: " + ", ".join(sorted(miss_c)))
        allcaps = src.upper() == src          # all-caps segments (e.g. RESEARCH ARTICLE) skip the acronym check
        miss_a = set() if allcaps else {x for x in ACR_RE.findall(src) if x not in zh}
        if miss_a:
            issues.append("Acronyms not kept: " + ", ".join(sorted(miss_a)))
        # count only words that need translating; English kept in the translation (names, models) is ignored
        words = sum(1 for w in src.split()
                    if re.search(r"[A-Za-z]", w) and w.strip(".,;:()[]") not in zh)
        han = len(re.findall(r"[\u4e00-\u9fff]", zh))
        if words >= 15 and han < 0.9 * words:
            issues.append(f"Translation may be too short ({words} source words to translate, {han} Chinese characters): check for omissions")
        if words >= 15 and han > 4 * words:
            issues.append(f"Translation may be too long ({words} source words to translate, {han} Chinese characters): check for additions")
        if t.get("verified"):
            issues = []                 # automatic issues were reviewed; the reason is stored in "verified"
        if t.get("flag"):
            issues.append("Reviewer note: " + t.get("note", ""))
        if issues:
            report[s["id"]] = issues
    dump(report, d / "report.json")
    total = len([s for s in segs if "keep" not in s])
    print(f"Checked {total} segments, {len(report)} with issues")
    for k, v in report.items():
        print(f"- {k}: " + "; ".join(v))


# ---------- review ----------
def cmd_review(a):
    d = wd(a.pdf)
    segs = {s["id"]: s for s in load(d / "segments.json")}
    tr = load(d / "translations.json", {})
    back = load(d / "back.json", {})
    ids = a.ids or [k for k in tr]
    for i in ids:
        s = segs.get(i)
        if not s:
            continue
        print(f"### {i}\nEN: {s['text']}\nZH: {tr.get(i, {}).get('zh', '')}\nBACK: {back.get(i, '')}\n")


# ---------- render ----------
def esc(t):
    return html.escape(t).replace("\n", "<br>")


def cmd_render(a):
    d = wd(a.pdf)
    pdf = Path(a.pdf).resolve()
    segs = load(d / "segments.json")
    tr = load(d / "translations.json", {})
    report = load(d / "report.json", {})
    glossary = load(d / "glossary.json", [])

    src = pymupdf.open(pdf)
    mod = pymupdf.open(pdf)
    font_reg, font_bold = find_fonts()
    arch = pymupdf.Archive()
    for d in {font_reg.parent, font_bold.parent}:
        arch.add(str(d))
    css_base = (
        f"@font-face {{font-family: zh; src: url({font_reg.name});}}"
        f"@font-face {{font-family: zh; src: url({font_bold.name}); font-weight: bold;}}"
        "* {font-family: zh; margin: 0; padding: 0;}"
    )
    squeezed = []
    for pno, page in enumerate(mod):
        # translation identical to source (JPEG, CNN, journal name): keep the original glyphs
        items = [s for s in segs if s["page"] == pno and "keep" not in s
                 and tr.get(s["id"], {}).get("zh") and tr[s["id"]]["zh"].strip() != s["text"].strip()]
        for s in items:
            page.add_redact_annot(pymupdf.Rect(s["bbox"]) + (0.4, 0.4, -0.4, -0.4))
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        for s in items:
            r = pymupdf.Rect(s["bbox"])
            r.y1 += s["size"] * 0.45          # Chinese needs more line height: extend the box downward
            fs = max(s["size"] * 0.92, 5)
            zh = tr[s["id"]]["zh"]
            if len(zh) <= 20:                 # short cells / labels: widen a little on both sides so the text is not shrunk too much
                need = sum(1.0 if ord(c) > 255 else 0.55 for c in zh) * fs + 2
                if need > r.width:
                    grow = min((need - r.width) / 2, 40)
                    r.x0 -= grow
                    r.x1 += grow
            weight = "bold" if s["bold"] or s["kind"] == "heading" else "normal"
            css = css_base + f"body {{font-size: {fs:.1f}px; line-height: 1.22; font-weight: {weight};}}"
            spare, scale = page.insert_htmlbox(r, esc(tr[s["id"]]["zh"]), css=css, archive=arch, scale_low=0)
            if scale < 0.75:
                squeezed.append(f"{s['id']} ({scale:.0%})")
    mod.subset_fonts()
    mod = pymupdf.open("pdf", mod.tobytes(garbage=3, deflate=True))

    out = pymupdf.open()
    for pno in range(len(src)):
        W, H = src[pno].rect.width, src[pno].rect.height
        np_ = out.new_page(width=2 * W, height=H)
        np_.show_pdf_page(pymupdf.Rect(0, 0, W, H), src, pno)
        np_.show_pdf_page(pymupdf.Rect(W, 0, 2 * W, H), mod, pno)
        np_.draw_line((W, 0), (W, H), color=(0.8, 0.8, 0.8), width=0.5)
    out_pdf = out_path(pdf, "_bilingual.pdf")
    out.save(out_pdf, garbage=3, deflate=True)
    print(f"PDF: {out_pdf}")
    if squeezed:
        print("Segments shrunk to fit (full text is in the HTML page): " + ", ".join(squeezed))

    # ---- HTML page ----
    rows = []
    for s in segs:
        t = tr.get(s["id"], {})
        if "keep" in s:
            continue
        iss = report.get(s["id"], [])
        note = t.get("note", "")
        cls = "flag" if iss else ""
        side = ""
        if iss:
            side += "<ul class=iss>" + "".join(f"<li>{esc(x)}</li>" for x in iss) + "</ul>"
        if note and not t.get("flag"):
            side += f"<div class=note>Note: {esc(note)}</div>"
        if t.get("verified"):
            side += f"<div class=note>Verified: {esc(t['verified'])}</div>"
        rows.append(
            f"<tr class='{cls} k-{s['kind']}' data-flag='{1 if iss else 0}'>"
            f"<td class=id>p{s['page'] + 1}<br><small>{s['id']}</small></td>"
            f"<td class=en>{esc(s['text'])}</td>"
            f"<td class=zh>{esc(t.get('zh', '(not translated)'))}{side}</td></tr>"
        )
    gl = "".join(
        f"<tr><td>{esc(g.get('en', ''))}</td><td>{esc(g.get('zh', ''))}</td><td>{esc(g.get('note', ''))}</td></tr>"
        for g in glossary
    )
    nflag = sum(1 for s in segs if s["id"] in report)
    page_html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>{esc(pdf.stem)}: side-by-side translation</title><style>
body{{font-family:"Microsoft JhengHei","PingFang TC","Noto Sans CJK TC","Noto Sans TC",sans-serif;margin:0;background:#f6f6f4;color:#222}}
header{{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:10px 20px;z-index:2}}
h1{{font-size:18px;margin:0 0 6px}} main{{padding:16px 20px;max-width:1400px;margin:auto}}
table{{border-collapse:collapse;width:100%;background:#fff}}
td{{border-bottom:1px solid #eee;padding:8px 10px;vertical-align:top;line-height:1.6}}
td.id{{width:60px;color:#888;font-size:12px}} td.en{{width:46%;font-family:Georgia,serif;font-size:15px}}
td.zh{{font-size:15px}} tr.k-heading td.en,tr.k-heading td.zh{{font-weight:bold}}
tr.flag td{{background:#fff7d1}} ul.iss{{margin:6px 0 0;padding-left:18px;color:#8a5a00;font-size:13px}}
.note{{margin-top:6px;color:#456;font-size:13px}} details{{margin:12px 0;background:#fff;padding:8px 12px}}
body.only tr[data-flag='0']{{display:none}}
</style></head><body><header><h1>{esc(pdf.stem)}: side-by-side translation</h1>
{len(rows)} segments, <b>{nflag}</b> flagged (yellow).
<label><input type=checkbox onchange="document.body.classList.toggle('only',this.checked)"> Show flagged only</label>
</header><main>
<details><summary>Glossary ({len(glossary)} terms)</summary><table>{gl}</table></details>
<table>{''.join(rows)}</table></main></body></html>"""
    out_html = out_path(pdf, "_side_by_side.html")
    out_html.write_text(page_html, encoding="utf-8")
    print(f"HTML: {out_html}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="paper folder: outputs go here, work files in its _work/ subfolder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ["extract", "merge", "backsrc", "check", "render"]:
        sub.add_parser(name).add_argument("pdf")
    b = sub.add_parser("batches")
    b.add_argument("pdf")
    b.add_argument("n", nargs="?", type=int, default=25)
    r = sub.add_parser("review")
    r.add_argument("pdf")
    r.add_argument("ids", nargs="*")
    a = ap.parse_args()
    global OUT
    OUT = a.out
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()
