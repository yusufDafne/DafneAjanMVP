"""Keşif sonrası kalite seansı: admin notu/açıklaması ile tablo metadata'sı tutarlılığı.

Yalnızca sayfa adları ve sütun başlıkları okunur (ham hücre değeri yok, AI çağrısı yok).
Notlar değiştirilmez; şüpheli olanlar `quality_finding` notu olarak kaydedilir.
Bulgu anahtarı = kapsam + kod + metin özeti; not düzenlenince anahtar değişir, eski bulgu
"resolved" olur. Yönetici "geçerli" derse (status=valid) aynı metin için tekrar üretilmez.
shortcut: iddia kontrolü yalnızca tırnak içindeki ifadelere ve "X sütunu" kalıbına bakar,
anlamsal çelişkiyi yakalamaz; gerekirse AI incelemesi eklenir.
"""
import difflib
import hashlib
import re
import time
import unicodedata

QUALITY_KIND = "quality_finding"
STATS_KIND = "quality_stats"
SNAPSHOT_KIND = "quality_snapshot"

# Yalnızca çift tırnak: tek tırnak Türkçe ek ayracıdır (Ali'nin), alıntı sayılmaz.
_QUOTED = re.compile(r"[\"“]([^\"”]{2,60})[\"”]")
# Büyük harfli başlık adayı ("ŞİRKET", "TALEP MİKTARI"); yalnızca yakın eşleşmesi olan aday bulgu olur.
_UPPER_CANDIDATE = re.compile(r"[A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ0-9 /:()]{2,}")
_COLUMN_PHRASE = re.compile(r"([\wçğıöşüÇĞİÖŞÜ]+(?: [\wçğıöşüÇĞİÖŞÜ]+)?) (?:sütunu|kolonu)", re.I)


def _norm(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value).casefold().replace("ı", "i"))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def _claims(text: str) -> list[str]:
    found = [m.group(1) for m in _QUOTED.finditer(text)]
    found += [m.group(1).split(" ")[-1] for m in _COLUMN_PHRASE.finditer(text)]
    return list(dict.fromkeys(found))


def _header_mismatches(text: str, headers: list[str]) -> list[tuple[str, str]]:
    """Notta geçen büyük harfli ad başlıklarda birebir yoksa ve tek yakın başlık varsa (aday, öneri).

    Örnek (not 552): "ŞİRKET" ↔ başlık "ŞİRKET (Seçimli)". Yakın eşleşmesi olmayan büyük harfli
    kelime (proje adı, kısaltma) bulgu sayılmaz; yanlış pozitifi sınırlar.
    """
    exact = {_norm(h) for h in headers}
    out = []
    for match in _UPPER_CANDIDATE.finditer(text):
        candidate = match.group(0).strip(" /:(")
        key = _norm(candidate)
        if len(key) < 3 or key in exact:
            continue
        near = [h for h in headers if _norm(h).startswith(key + " ") or _norm(h).startswith(key + "(")]
        if not near:
            near = difflib.get_close_matches(candidate, headers, n=1, cutoff=0.85)
        if len(near) == 1:
            out.append((candidate, near[0]))
    return list(dict.fromkeys(out))


def _expected_findings(sheet: dict, hints: list[dict], tabs: list[dict], snapshot: dict) -> list[dict]:
    tab_names = {_norm(t["name"]): t["name"] for t in tabs}
    headers_by_tab = {
        t["name"]: {_norm(h) for h in t.get("headers", []) if h} for t in tabs
    }
    every_header = set().union(*headers_by_tab.values()) if headers_by_tab else set()
    known = set(tab_names) | every_header
    out = []

    def add(scope, note_id, tab, code, reason, text):
        out.append({
            "key": f"{scope}:{code}:{_digest(text)}", "noteId": note_id,
            "tab": tab, "code": code, "reason": reason,
        })

    def check_headers(scope, note_id, tab, text, headers):
        pairs = _header_mismatches(text, headers)
        if pairs:
            add(scope, note_id, tab, "hint_mismatch",
                "Başlıkta birebir yok, önerilen ad: "
                + "; ".join(f"'{wrong}' → '{right}'" for wrong, right in pairs[:5]),
                text)

    def check_claims(scope, note_id, tab, text, allowed):
        if not tabs:
            return  # metadata yok: karşılaştırılacak şey yok
        missing = [c for c in _claims(text) if _norm(c) not in allowed]
        if missing:
            add(scope, note_id, tab, "unknown_reference",
                "Sayfa adları/sütun başlıklarında bulunmayan ifade: " + ", ".join(missing[:5]),
                text)

    check_claims("description", None, None, sheet.get("description") or "", known)
    for hint in hints:
        text = hint["payload"].get("text", "")
        tab = hint["payload"].get("tab")
        scope = f"note{hint['id']}"
        stamp = hint["updated_at"] or hint["created_at"]
        if not tab:
            check_claims(scope, hint["id"], None, text, known)
            check_headers(scope, hint["id"], None, text,
                          sorted({h for t in tabs for h in t.get("headers", []) if h}))
            continue
        if tabs and _norm(tab) not in tab_names:
            close = difflib.get_close_matches(_norm(tab), list(tab_names), n=1, cutoff=0.6)
            renamed = f" (adı değişmiş olabilir: {tab_names[close[0]]})" if close else ""
            add(scope, hint["id"], tab, "missing_tab", f"Not '{tab}' sayfasına bağlı ama sayfa yok{renamed}", text)
            continue
        own = next((n for k, n in tab_names.items() if k == _norm(tab)), None)
        check_claims(scope, hint["id"], tab, text, headers_by_tab.get(own, set()) | set(tab_names))
        own_tab = next((t for t in tabs if t["name"] == own), {})
        check_headers(scope, hint["id"], tab, text, [h for h in own_tab.get("headers", []) if h])
        changed = (snapshot.get(own) or {}).get("changedAt") if own else None
        if changed and stamp < changed:
            add(scope, hint["id"], tab, "stale_structure",
                f"Sayfanın sütun yapısı notun son düzenlemesinden sonra değişmiş: {own}", text)
    return out


def _snapshot(tabs: list[dict], previous: dict, now: float) -> dict:
    """Sayfa başına başlık özeti; değişiklik zamanı ilk fark edildiği an olarak tutulur."""
    result = {}
    for tab in tabs:
        digest = _digest("|".join(tab.get("headers", [])))
        old = previous.get(tab["name"])
        changed = (old or {}).get("changedAt")
        if old and old["hash"] != digest:
            changed = now
        result[tab["name"]] = {"hash": digest, "changedAt": changed}
    return result


def check_source(knowledge, registry, spreadsheet_id: str, now: float | None = None) -> dict:
    """Tek kaynak için kontrolü çalıştırır; yeni/kapanan/geçerli bulgu sayısını döndürür."""
    now = time.time() if now is None else now
    sheet = registry.get_sheet(spreadsheet_id)
    if not sheet:
        return {"new": 0, "resolved": 0, "open": 0, "valid": 0}
    cached = registry.cached_sheet_metadata(spreadsheet_id)
    tabs = cached["tabs"] if cached else []
    prev_notes = knowledge.list_notes(subject_id=spreadsheet_id, kind=SNAPSHOT_KIND, origin="system", limit=1)
    snapshot = _snapshot(tabs, prev_notes[0]["payload"] if prev_notes else {}, now) if tabs else {}
    if tabs and (not prev_notes or prev_notes[0]["payload"] != snapshot):
        knowledge.add_note("source", spreadsheet_id, SNAPSHOT_KIND, snapshot, "system")
    hints = knowledge.list_notes(subject_id=spreadsheet_id, kind="hint", origin="admin", limit=500)
    expected = {f["key"]: f for f in _expected_findings(sheet, hints, tabs, snapshot)}
    existing = {}
    for note in knowledge.list_notes(subject_id=spreadsheet_id, kind=QUALITY_KIND, origin="system", limit=500):
        existing.setdefault(note["payload"]["key"], note)  # en yeni kayıt
    created = resolved = 0
    for key, finding in expected.items():
        if key not in existing:
            knowledge.add_note("source", spreadsheet_id, QUALITY_KIND, {**finding, "status": "open"}, "system")
            created += 1
        elif existing[key]["payload"]["status"] == "resolved":  # sorun geri geldi
            knowledge.patch_payload(existing[key]["id"], {"status": "open"})
            existing[key]["payload"]["status"] = "open"
    for key, note in existing.items():
        if note["payload"]["status"] == "open" and key not in expected:
            knowledge.patch_payload(note["id"], {"status": "resolved", "resolvedAt": now})
            resolved += 1
    counts = {"open": 0, "valid": 0}
    for key in expected:
        status = existing[key]["payload"]["status"] if key in existing else "open"
        counts[status if status in counts else "open"] += 1
    return {"new": created, "resolved": resolved, **counts}


def run_quality_session(knowledge, registry, source_ids: list[str]) -> dict:
    """Tüm kaynaklar için çalıştırır; ölçüm özetini (bütçe dahil) kaynak başına not olarak yazar."""
    total = {"sources": 0, "new": 0, "resolved": 0, "open": 0, "valid": 0}
    for sid in source_ids:
        result = check_source(knowledge, registry, sid)
        knowledge.add_note("source", sid, STATS_KIND, {**result, "aiCalls": 0, "estimatedTokens": 0}, "system")
        total["sources"] += 1
        for field in ("new", "resolved", "open", "valid"):
            total[field] += result[field]
    return {"status": "completed", **total, "aiCalls": 0, "estimatedTokens": 0}
