"""Measure, once, every figure the visit's issues quote (row 409, attempt 2).

Reads the two pages as drawn by the second pass and the Spectacular answer.
Prints counts only: no sentence of the visit's text is printed.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

base = Path(sys.argv[1])  # captures/secondpass
payload = Path(sys.argv[2])  # spectacular_run.json
out = []

report = (base / "report_text_as_drawn.txt").read_text(encoding="utf-8")
tab = (base / "spectacular_body_as_drawn.txt").read_text(encoding="utf-8")
data = json.loads(payload.read_text(encoding="utf-8"))
flat = json.dumps(data, ensure_ascii=False)

out.append(f"report as drawn: {len(report)} chars | tab as drawn: {len(tab)} chars | answer: {len(flat)} chars")

# ---- A. the semantic lens
out.append("== A. semantic lens")
for pat in (r"(?i)sémantique", r"(?i)semantic", r"(?i)embedding", r"(?i)\bindex"):
    out.append(f"   {pat:18} report={len(re.findall(pat, report))} tab={len(re.findall(pat, tab))}")
for m in re.finditer(r"(?i)lentille", report):
    out.append("   report 'lentille' ctx: " + repr(report[max(0, m.start() - 60): m.start() + 60]))
for m in re.finditer(r"(?i)lentille", tab):
    out.append("   tab 'lentille' ctx: " + repr(tab[max(0, m.start() - 60): m.start() + 60]))

# ---- B. markup printed as source
out.append("== B. the readable report, markup as source")
ents = re.findall(r"&(?:[a-zA-Z]+|#\d+|#x[0-9a-fA-F]+);", report)
out.append(f"   entities: {len(ents)} {dict(Counter(ents))}")
first = report.find("&quot;")
last = report.rfind("&quot;")
out.append("   before the first entity: " + repr(report[max(0, first - 170): first]))
out.append("   after the last entity: " + repr(report[last: last + 120]))
out.append(f"   <pre>={report.count('<pre>')} </pre>={report.count('</pre>')} <details>={report.count('<details>')} "
           f"<summary>={report.count('<summary>')} backticks={report.count('`')}")
for m in re.finditer(r"<details>\s*<summary>([^<]{0,120})</summary>", report):
    out.append("   details summary: " + repr(m.group(1)))
head = report.find("| Dimension | Valeur | Mobilisation |")
if head < 0:
    out.append("   provenance table head not found")
else:
    seg = report[head:]
    rows = []
    pos = 0
    while True:
        m = re.match(r"\|([^|\n]{0,200})\|([^|\n]{0,200})\|([^|\n]{0,200})\|", seg[pos:])
        if not m:
            break
        rows.append(tuple(c.strip() for c in m.groups()))
        pos += m.end()
    out.append(f"   provenance table: {len(rows)} rows after the head (separator included)")
    names = [r[0] for r in rows[1:]]
    out.append(f"   row names ({len(names)}): {names}")
    out.append(f"   rows whose value is a Python repr: {sum(1 for r in rows if r[1].startswith('{'))} | "
               f"rows with key=value; pairs: {sum(1 for r in rows if re.search(r'[a-z_]+=[a-z]+; ', r[1]))}")
    out.append(f"   rows naming the semantic lens: {sum(1 for n in names if 'semantic' in n.lower() or 'index' in n.lower())}")
    for r in rows:
        if r[0] == "axe_modale":
            out.append("   modal lens row: " + repr(r))
out.append(f"   python dict reprs in the whole report: {len(re.findall(chr(123) + chr(39) + '[a-z_]+', report))}")
out.append(f"   snake_case identifiers in the whole report: {len(re.findall(r'[a-z]+_[a-z_]+', report))} "
           f"({len(set(re.findall(r'[a-z]+_[a-z_]+', report)))} distinct)")
act_tags = len(re.findall(r"\[act[0-9a-z_ ]{2,40}/", report))
out.append(f"   [act… tags: {act_tags}")

# ---- C. the gate's block
out.append("== C. the gate's block (from its verdict to the annex note)")
gi = report.find("Gate lisibilité") - 4
ann = report.find("Traçabilité")
gate = report[gi:ann]
out.append(f"   chars: {len(gate)}")
out.append(f"   issue numbers: {len(re.findall(r'#[0-9]{3,4}', gate))} {sorted(set(re.findall(r'#[0-9]{3,4}', gate)))}")
out.append(f"   criterion codes: {sorted(set(re.findall(r'[a-z]+_[a-z_]{6,}', gate)))}")
out.append(f"   machine names: {re.findall(r'po-2025|ai-01|po-2023', gate)}")
out.append(f"   doubled act labels ('Acte Acte'): {gate.count('Acte Acte')}")
out.append(f"   the criterion that forbids issue numbers, as drawn: "
           + repr(gate[gate.find('Vocabulaire interne'): gate.find('Vocabulaire interne') + 170]))
out.append(f"   issue numbers in the whole report: {len(re.findall(r'#[0-9]{3,4}', report))} "
           f"({len(set(re.findall(r'#[0-9]{3,4}', report)))} distinct) | in the annex after it: "
           f"{len(re.findall(r'#[0-9]{3,4}', report[ann:]))}")
out.append(f"   'Acte dégradé' in the whole report: {report.count('Acte dégradé')}")

# ---- D, E, F. the Spectacular answer
out.append("== D. the Spectacular answer: the machinery's words")
sections = {s["key"]: s for s in data["sections"]}
out.append(f"   sections in the answer: {len(sections)} {list(sections)}")


def section_text(key):
    return json.dumps(sections[key], ensure_ascii=False)


checks = {
    "[quote:": r"\[quote:",
    "[quality=": r"\[quality=",
    "our reading": r"our reading",
    "our reading of it (whole)": r"our reading of it",
    "Reasoning path": r"Reasoning path",
    "(from …)": r"\(from [a-z]+\)",
    "A/F/CA names": r"(?<![A-Za-z])(?:A|F|CA)[0-9]+(?:/(?:A|F|CA)[0-9]+)*(?![A-Za-z])",
    "issue numbers": r"#[0-9]{3,4}",
    "arg_N ids": r"\b(?:arg|fallacy|ca|dung)_[0-9]+\b",
}
for name, pat in checks.items():
    per = {k: len(re.findall(pat, section_text(k))) for k in sections}
    per = {k: v for k, v in per.items() if v}
    out.append(f"   {name:28} total={len(re.findall(pat, flat)):3} per section={per}")

ca = sections["contre_arguments"]["fields"][0]["value"]
lens = [len(it.get("Argument", "")) for it in ca if "Argument" in it]
out.append(f"   contre-arguments: {len(ca)} items | with an Argument field: {len(lens)} | "
           f"Argument of exactly 200 chars: {sum(1 for n in lens if n == 200)} | most common lengths: "
           f"{Counter(lens).most_common(3)} | ends mid-word "
           f"(last char a letter and no final punctuation): {sum(1 for it in ca if it.get('Argument', '').strip()[-1:].isalpha())}")

ex = sections["extraction"]["fields"][0]["value"]
out.append("== E. passages")
passages = [it["Passage"] for it in ex if "Passage" in it]
exactly = [p for p in passages if len(p) == 100]
PUNCT = ".?!;:,»”\")]"
no_punct = sum(1 for p in exactly if not p.strip()[-1:].isspace() and p.strip()[-1] not in PUNCT)
out.append(f"   argument rows: {len(ex)} | with a passage: {len(passages)} | exactly 100 chars: "
           f"{len(exactly)} | of those, ending with no punctuation: {no_punct}")
out.append(f"   passage lengths: {sorted(len(p) for p in passages)}")
out.append(f"   claim passages: {[len(it['Passage']) for it in sections['extraction']['fields'][1]['value'] if 'Passage' in it]}")

out.append("== F. the whole text as an argument")
args = [it["Argument"] for it in ex]
longest = max(args, key=len)
out.append(f"   longest argument: {len(longest)} chars, {len(longest.split())} words | 2nd longest: "
           f"{sorted((len(a) for a in args), reverse=True)[1]} chars")
m = re.search(r"arguments_extraits \| ([0-9]+) \|", report)
out.append(f"   the report's annex counts arguments_extraits = {m.group(1) if m else None} | the tab draws {len(ex)} rows")

# ---- I. language of the long strings
FR = {"le", "la", "les", "de", "des", "une", "un", "et", "est", "que", "qui", "dans", "pour", "ce", "cette", "pas",
      "ne", "sur", "par", "plus", "avec", "il", "elle", "se", "son", "sa", "ses", "leur", "en", "au", "aux", "du"}
EN = {"the", "is", "are", "this", "that", "it", "of", "to", "and", "for", "as", "an", "on", "by", "with", "not",
      "but", "its", "or", "from", "without", "no", "so", "which", "claim", "argument"}


def walk(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from walk(v, f"{path}/{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from walk(v, f"{path}[{i}]")
    elif isinstance(o, str):
        yield path, o


english = []
for path, s in walk(data):
    words = [w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ']+", s)]
    if len(words) < 12:
        continue
    e = sum(1 for w in words if w in EN)
    f = sum(1 for w in words if w in FR)
    if e > 3 * f and e >= 6:
        english.append(path)
out.append("== I. strings of 12 words or more read as English, on the tab")
cnt = Counter()
for p in english:
    parts = p.split("/")
    cnt[f"{parts[2]}/{parts[-1] if not parts[-1].startswith('[') else parts[-2]}"] += 1
out.append(f"   {len(english)} strings {dict(cnt)}")
q = sections["qualite"]["fields"][0]["value"]
out.append(f"   quality items: {len(q)} | with an appréciation: {sum(1 for it in q if it.get('Appréciation'))}")

text = "\n".join(out)
Path(sys.argv[3]).write_text(text, encoding="utf-8")
print(text)
