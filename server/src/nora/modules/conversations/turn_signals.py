"""Sohbet turu sinyalleri: gün içinde karşılanamayan ihtiyaçları gece döngüsüne taşır.

Tur izinden (last_trace) deterministik çıkarılır; cevap ve araç sonucu içeriği saklanmaz. Kullanıcı
sorusundan yalnızca maskelenmiş, en çok 80 karakterlik bir ihtiyaç etiketi tutulur (pilot kararı,
2026-12-23); kayıtlar 30 gün sonra silinir.
"""
import hashlib
import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from nora.modules.conversations.sensitive_mask import mask_text
from nora.platform.config import DATABASE_PATH

RETENTION_DAYS = 30
NEED_LABEL_CHARS = 80
# Kullanıcıya karşılanmadığını söyleyen cevap kalıpları.
_CAPABILITY_GAP = re.compile(
    r"yapamıyorum|yapamam|erişimim (?:yok|bulunmuyor)|aracım (?:yok|bulunmuyor)|"
    r"(?:bu|böyle bir) (?:özellik|yetenek|araç)\w* (?:yok|bulunmuyor|mevcut değil)|"
    r"henüz (?:desteklen|mevcut değil)|okuyamıyorum|erişemiyorum|listeleyemiyorum",
    re.IGNORECASE,
)
_STEP_SIGNALS = {
    "no_data_read_retry": "nudge_data_read",
    "ungrounded_values_retry": "nudge_values",
    "ungrounded_values_flagged": "ungrounded_flagged",
    "ungrounded_names_retry": "ungrounded_names",
    "control_echo": "control_echo",
    "error": "turn_error",
}


def extract_signals(trace: list[dict], answer: str) -> dict:
    steps = [str(item.get("step") or "") for item in trace if isinstance(item, dict)]
    tools = [item.get("tool") for item in trace if isinstance(item, dict) and item.get("step") == "tool_call"]
    results = [item for item in trace if isinstance(item, dict) and item.get("step") == "tool_result"]
    signals = {_STEP_SIGNALS[step] for step in steps if step in _STEP_SIGNALS}
    tool_errors = sorted({item["tool"] for item in results if item.get("error")})
    signals.update(f"tool_error:{tool}" for tool in tool_errors)
    if any(item.get("empty") and item.get("tool") == "find_registered_sources" for item in results):
        signals.add("empty_source_search")
    if "record_development_idea" in tools:
        signals.add("idea_recorded")
    # Erişim raporu "erişimim yok" demek zorundadır; bu turda kalıp eksik yetenek sayılmaz.
    if _CAPABILITY_GAP.search(answer or "") and "source_access_status" not in tools:
        signals.add("capability_gap")
    if any("step limit" in str(item.get("detail") or "").lower() or "10-step" in str(item.get("detail") or "")
           for item in trace if isinstance(item, dict) and item.get("step") == "error"):
        signals.add("step_limit")
    return {"steps": steps, "tools": [t for t in tools if t], "toolErrors": tool_errors, "signals": sorted(signals)}


def need_label(message: str) -> str:
    text = " ".join(str(message or "").split())
    return mask_text(text)[0][:NEED_LABEL_CHARS]


class TurnSignalStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS chat_turn_signals (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        session_hash TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        admin INTEGER NOT NULL,
                        tools_json TEXT NOT NULL,
                        tool_errors_json TEXT NOT NULL,
                        signals_json TEXT NOT NULL,
                        need_label TEXT NOT NULL
                    )
                    """
                )

    def record(self, session_id: str, *, admin: bool, message: str, trace: list[dict], answer: str,
               now: float | None = None) -> dict:
        extracted = extract_signals(trace, answer)
        now = time.time() if now is None else now
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO chat_turn_signals (session_hash, created_at, admin, tools_json, "
                    "tool_errors_json, signals_json, need_label) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:16],
                        now,
                        int(admin),
                        json.dumps(extracted["tools"]),
                        json.dumps(extracted["toolErrors"]),
                        json.dumps(extracted["signals"]),
                        need_label(message),
                    ),
                )
                connection.execute(
                    "DELETE FROM chat_turn_signals WHERE created_at < ?",
                    (now - RETENTION_DAYS * 86400,),
                )
        return extracted

    def _rows(self, since: float) -> list[dict]:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                "SELECT created_at, signals_json, need_label FROM chat_turn_signals WHERE created_at >= ? "
                "ORDER BY created_at",
                (since,),
            ).fetchall()
        return [{"createdAt": r[0], "signals": json.loads(r[1]), "needLabel": r[2]} for r in rows]

    def summary(self, since: float) -> dict:
        """Kategori ve sayı; en kötü turlar yalnızca etiket ve sinyal ile."""
        rows = self._rows(since)
        counts = Counter(signal.split(":", 1)[0] for row in rows for signal in row["signals"])
        worst = sorted(
            (row for row in rows if row["signals"] and row["signals"] != ["idea_recorded"]),
            key=lambda row: len(row["signals"]),
            reverse=True,
        )[:5]
        return {
            "turns": len(rows),
            "turnsWithSignals": sum(1 for row in rows if row["signals"]),
            "counts": dict(counts),
            "worstTurns": [{"needLabel": row["needLabel"], "signals": row["signals"]} for row in worst],
        }

    def unmet_needs(self, since: float, limit: int = 20) -> list[dict]:
        """Karşılanamamış görünen istekler: capability_gap, boş kaynak araması veya cevabın bozulması."""
        unmet = {"capability_gap", "empty_source_search", "control_echo", "ungrounded_flagged", "step_limit"}
        return [
            {"needLabel": row["needLabel"], "signals": row["signals"]}
            for row in self._rows(since)
            if unmet & set(row["signals"])
        ][-limit:]


CRITICAL_GAP_RATE = 0.2


def chat_health(store: TurnSignalStore, *, now: float | None = None, hours: int = 24) -> dict:
    """Gece bildirimi için son N saatin sohbet sağlığı; kritik eşik plan Faz 3.3."""
    now = time.time() if now is None else now
    summary = store.summary(now - hours * 3600)
    turns = summary["turns"] or 1
    counts = summary["counts"]
    summary["critical"] = bool(counts.get("control_echo")) or (
        counts.get("capability_gap", 0) / turns > CRITICAL_GAP_RATE
    )
    summary["unmetNeeds"] = store.unmet_needs(now - hours * 3600, limit=10)
    return summary


def write_chat_gap_review(health: dict, plans_dir: Path, run_date: str) -> Path | None:
    """Karşılanamamış istekleri gece incelemesi için tek bir dosyaya yazar (uygulama yetkisi vermez)."""
    needs = health.get("unmetNeeds") or []
    if not needs:
        return None
    lines = [
        f"# Sohbette karşılanamayan istekler ({run_date})",
        "",
        f"Son 24 saatte {health['turns']} tur, {health['turnsWithSignals']} sinyalli tur.",
        "Etiketler kullanıcı sorusunun maskelenmiş ilk 80 karakteridir; cevap ve veri içeriği yoktur.",
        "",
        "| İhtiyaç etiketi | Sinyaller |",
        "|---|---|",
    ]
    for need in needs:
        label = need["needLabel"].replace("|", "/") or "(boş)"
        lines.append(f"| {label} | {', '.join(need['signals'])} |")
    lines += ["", "Bu dosya yalnızca üst-agent incelemesi içindir; uygulama yetkisi vermez.", ""]
    plans_dir.mkdir(parents=True, exist_ok=True)
    path = plans_dir / f"{run_date}-chat-gap-review.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def append_regression_candidates(health: dict, eval_dir: Path) -> int:
    """Karşılanamayan isteklerin etiketlerini gerileme adayı olarak ekler (tekrarsız).

    Admin onayladıklarını chat_regressions.jsonl'e taşır; scripts/replay_chat_regressions.py onları
    her prompt/model değişikliğinde canlı API'ye karşı tekrar oynatır.
    """
    eval_dir.mkdir(parents=True, exist_ok=True)
    path = eval_dir / "chat_regression_candidates.jsonl"
    known = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                known.add(json.loads(line)["question"])
            except (ValueError, KeyError, TypeError):
                continue
    added = 0
    with path.open("a", encoding="utf-8") as handle:
        for need in health.get("unmetNeeds") or []:
            question = need.get("needLabel")
            if question and question not in known:
                known.add(question)
                handle.write(json.dumps({"question": question, "signals": need.get("signals")},
                                        ensure_ascii=False) + "\n")
                added += 1
    return added


def session_signals(store: TurnSignalStore, session_id: str) -> list[list[str]]:
    """Bir oturumun turlarındaki sinyaller (gerileme betiği için)."""
    session_hash = hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:16]
    with closing(sqlite3.connect(store.db_path, timeout=10)) as connection:
        rows = connection.execute(
            "SELECT signals_json FROM chat_turn_signals WHERE session_hash = ? ORDER BY id",
            (session_hash,),
        ).fetchall()
    return [json.loads(row[0]) for row in rows]
