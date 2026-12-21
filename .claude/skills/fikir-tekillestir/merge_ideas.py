"""workspace/agentic_reviews altındaki yeni `*-review.md` fikirlerini tekilleştirir.

Varsayılan kuru çalışma; dosyaları değiştirmek için ikinci argüman olarak `apply` verilir.
Kullanım: python merge_ideas.py <agentic_reviews dizini> [apply]
- Keşif fikirleri (açıklama sonunda JSON var): (öntext, source, tab, changes) aynıysa tek dosyada
  birleşir, sütunlar `columns` listesine girer.
- JSON'suz (ai-generated) fikirler: yalnızca başlık+açıklama birebir aynıysa birleşir.
- `*-adet*.md` dosyalarına dokunulmaz.
"""
import collections
import json
import re
import sys
from pathlib import Path

d = Path(sys.argv[1])
apply = len(sys.argv) > 2 and sys.argv[2] == "apply"
D = re.compile(r"(<!-- nora-idea-description:begin -->\n)(.*?)(\n<!-- nora-idea-description:end -->)", re.S)
groups = collections.OrderedDict()
for f in sorted(d.glob("*-review.md")):
    text = f.read_text(encoding="utf-8")
    m = D.search(text)
    if not m:
        print("ATLANDI (açıklama bölümü yok):", f.name)
        continue
    desc = m.group(2).strip()
    j = re.search(r"\{.*\}$", desc, re.S)
    p = None
    if j:
        try:
            p = json.loads(j.group(0))
            key = (desc[:j.start()].strip(), p["source"], p["tab"], tuple(p["changes"]))
        except (ValueError, KeyError, TypeError):
            p = None
    if p is None:
        title = re.search(r"^# (.+)$", text, re.M).group(1).strip()
        key = ("raw", " ".join(title.split()).casefold(), " ".join(desc.split()).casefold())
    groups.setdefault(key, []).append((f, text, p))

names = collections.Counter()
plan = []
for key, items in groups.items():
    f0, t0 = items[0][0], items[0][1]
    n = len(items)
    date = re.match(r"\d{4}-\d{2}-\d{2}", f0.name).group(0)
    base = f"{date}-{n:03d}-adet"
    names[base] += 1
    new = base + ("" if names[base] == 1 else f"-{names[base]}") + ".md"
    out = t0
    if key[0] != "raw":
        cols = [{k: v for k, v in p.items() if k not in ("source", "tab", "changes")} for _, _, p in items]
        merged = {"source": key[1], "tab": key[2], "changes": list(key[3]), "count": n, "columns": cols}
        desc = key[0] + " " + json.dumps(merged, ensure_ascii=False)
        out = D.sub(lambda m: m.group(1) + desc + m.group(3), t0, count=1)
    if n > 1 or key[0] != "raw":
        out = out.replace(f0.stem, new[:-3])
    plan.append((items, new, out))

print("dosya", sum(len(i) for i, _, _ in plan), "->", len(plan))
for items, new, _ in plan:
    print(len(items), "x", ", ".join(it[0].name for it in items)[:110], "->", new)
if apply:
    for items, new, out in plan:
        for it in items:
            it[0].unlink()
        (d / new).write_text(out, encoding="utf-8", newline="\n")
    print("uygulandı")
