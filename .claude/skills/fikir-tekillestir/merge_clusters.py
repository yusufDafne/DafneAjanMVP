"""Anlamca yakın fikirleri tek dosyada birleştirir (kümeleme kararı Claude/operatörde, bu araç yalnızca uygular).

Kullanım: python merge_clusters.py <agentic_reviews dizini> <manifest.json> [apply]
Manifest: {"clusters": [{"title": str, "description": str, "source": str, "members": [dosya adı kökü, ...]}]}
- Üye dosyalar silinir, tek `YYYY-MM-DD-<adet>-adet[-N].md` yazılır; adet = üyelerin toplam sayısı
  (önceki `-adet` dosyalarındaki `"count"` dahil).
- Durum: tüm üyeler REVIEWED ise REVIEWED, aksi halde OPEN. Üyelerin dolu değerlendirme metinleri
  "Önceki değerlendirmeler" olarak korunur (tekrarlar tek sayılır).
- Üye başlıkları açıklamaya "Birleşen fikirler" olarak eklenir.
"""
import hashlib
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

d, manifest = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
apply = len(sys.argv) > 3 and sys.argv[3] == "apply"
META = re.compile(r"^<!-- nora-idea: (.+) -->\n")
SECTION = lambda t, a, b: re.search(re.escape(a) + r"\n(.*?)\n" + re.escape(b), t, re.S).group(1)
D0, D1 = "<!-- nora-idea-description:begin -->", "<!-- nora-idea-description:end -->"
R0, R1 = "<!-- nora-idea-review:begin -->", "<!-- nora-idea-review:end -->"
EMPTY = "_Henüz değerlendirilmedi._"
today = date.today().isoformat()
seen, built = set(), []
for c in manifest["clusters"]:
    members = []
    for stem in c["members"]:
        assert stem not in seen, f"üye birden fazla kümede: {stem}"
        seen.add(stem)
        t = (d / f"{stem}.md").read_text(encoding="utf-8")
        members.append((stem, t, json.loads(META.match(t).group(1)),
                        re.search(r"^# (.+)$", t, re.M).group(1).strip(), SECTION(t, D0, D1), SECTION(t, R0, R1)))
    count = 0
    for _, _, _, _, desc, _ in members:
        j = re.search(r"\{.*\}$", desc, re.S)
        n = 1
        if j:
            try:
                n = int(json.loads(j.group(0)).get("count", 1))
            except (ValueError, TypeError):
                pass
        count += n
    titles = list(dict.fromkeys(m[3] for m in members))
    reviews = list(dict.fromkeys(m[5].strip() for m in members if m[5].strip() != EMPTY))
    all_reviewed = all(m[2]["status"] == "REVIEWED" for m in members)
    last = max((m[2] for m in members if m[2].get("last_reviewed_at")), key=lambda x: x["last_reviewed_at"], default=None)
    description = c["description"].strip() + "\n\nBirleşen fikirler (" + str(len(members)) + "):\n" + "\n".join("- " + x for x in titles)
    built.append({"c": c, "members": members, "count": count, "status": "REVIEWED" if all_reviewed else "OPEN",
                  "description": description, "reviews": reviews, "last": last})

names = {p.stem for p in d.glob("*.md")} - seen
out = []
for b in built:
    base = f"{today}-{b['count']:03d}-adet"
    n, stem = 1, base
    while stem in names:
        n += 1
        stem = f"{base}-{n}"
    names.add(stem)
    now = time.time()
    last = b["last"] or {}
    meta = {"id": stem, "status": b["status"], "source": b["c"]["source"], "generation_model": None,
            "created_at": min(m[2]["created_at"] for m in b["members"]), "updated_at": now,
            "fingerprint": hashlib.sha256(b["c"]["title"].casefold().encode()).hexdigest()[:24],
            "last_review_date": last.get("last_review_date") if b["status"] == "REVIEWED" else None,
            "last_reviewed_at": last.get("last_reviewed_at") if b["status"] == "REVIEWED" else None,
            "last_review_status": last.get("last_review_status") if b["status"] == "REVIEWED" else None,
            "review_model": last.get("review_model") if b["status"] == "REVIEWED" else None,
            "review_attempt_count": 0, "review_error_type": None}
    review = "\n\n---\n\n".join(b["reviews"]) if b["reviews"] else EMPTY
    if b["reviews"] and b["status"] == "OPEN":
        review = "**Önceki değerlendirmeler (birleşen fikirlerden):**\n\n" + review
    text = (f"<!-- nora-idea: {json.dumps(meta, ensure_ascii=False, sort_keys=True, separators=(',', ':'))} -->\n"
            f"# {b['c']['title']}\n\n**ID:** `{stem}` · **Durum:** {b['status']} · **Kaynak:** {b['c']['source']}\n\n"
            f"## Fikir\n\n{D0}\n{b['description']}\n{D1}\n\n## Son değerlendirme\n\n{R0}\n{review}\n{R1}\n")
    out.append((stem, b, text))

print("kümeler:", len(out), "| üye:", sum(len(b["members"]) for _, b, _ in out))
for stem, b, _ in out:
    print(f"{len(b['members']):3d} üye -> {stem}.md [{b['status']}] {b['c']['title'][:70]}")
if apply:
    for _, b, _ in out:
        for m in b["members"]:
            (d / f"{m[0]}.md").unlink()
    for stem, _, text in out:
        (d / f"{stem}.md").write_text(text, encoding="utf-8", newline="\n")
    print("uygulandı")
