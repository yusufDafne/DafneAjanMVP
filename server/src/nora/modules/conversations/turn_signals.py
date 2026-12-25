"""Sohbet turu sinyalleri: gün içinde karşılanamayan ihtiyaçları gece döngüsüne taşır.

Tur izinden (last_trace) deterministik çıkarılır; cevap ve araç sonucu içeriği saklanmaz. Kullanıcı
sorusundan yalnızca maskelenmiş, en çok 80 karakterlik bir ihtiyaç etiketi tutulur (pilot kararı,
2026-12-23); kayıtlar 30 gün sonra silinir.
"""
import hashlib
import json
import re
import sqlite3
import statistics
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from nora.modules.conversations.sensitive_mask import mask_text
from nora.platform import policy
from nora.platform.config import DATABASE_PATH

RETENTION_DAYS = 30
NEED_LABEL_CHARS = 80
FEEDBACK_NOTE_CHARS = 300
# Kullanıcıya karşılanmadığını söyleyen cevap kalıpları.
_CAPABILITY_GAP = re.compile(
    r"yapamıyorum|yapamam|erişimim (?:yok|bulunmuyor)|aracım (?:yok|bulunmuyor)|"
    r"(?:bu|böyle bir) (?:özellik|yetenek|araç)\w* (?:yok|bulunmuyor|mevcut değil)|"
    r"henüz (?:desteklen|mevcut değil)|okuyamıyorum|erişemiyorum|listeleyemiyorum",
    re.IGNORECASE,
)
# Kaydettiğini söyleyip hiçbir yazma aracı çağırmayan cevap (2026-12-25: "kayıt altına alıyorum" dedi, yazmadı).
_SAVE_CLAIM = re.compile(
    r"kayıt altına al|kaydettim|kaydediyorum|not ettim|not aldım|hafızama|belleğime|bilgime ekled",
    re.IGNORECASE,
)
_WRITE_TOOLS = {"admin_org_fact", "admin_people_update", "record_table_briefing", "record_development_idea",
                "record_agent_capability", "record_email_capability_gap"}
_USAGE_COLUMNS = (
    ("model", "TEXT"), ("input_tokens", "INTEGER"), ("output_tokens", "INTEGER"),
    ("cached_tokens", "INTEGER"), ("duration_ms", "INTEGER"), ("model_calls", "INTEGER"),
    ("user_id", "INTEGER"), ("channel", "TEXT"),  # Kök 01 kişi kaydı; web | eval (canlı bakışta kimlik)
    ("device_tag", "TEXT"),  # tanınmayan cihazları ayırmak için LAN adresinin tek yönlü kısa özeti
)
_STEP_SIGNALS = {
    "no_data_read_retry": "nudge_data_read",
    "ungrounded_values_retry": "nudge_values",
    "ungrounded_values_flagged": "ungrounded_flagged",
    "ungrounded_names_retry": "ungrounded_names",
    "email_changed_retry": "email_changed",
    "email_quality_rejected": "email_quality",
    "control_echo": "control_echo",
    "answer_check_failed": "answer_mismatch",
    "answer_check_shadow": "answer_mismatch_shadow",
    "model_escalated": "model_escalated",
    "prompt_injection_suspected": "prompt_injection_suspected",  # Kök 10
    "error": "turn_error",
}


def extract_signals(trace: list[dict], answer: str) -> dict:
    steps = [str(item.get("step") or "") for item in trace if isinstance(item, dict)]
    tools = [item.get("tool") for item in trace if isinstance(item, dict) and item.get("step") == "tool_call"]
    results = [item for item in trace if isinstance(item, dict) and item.get("step") == "tool_result"]
    signals = {_STEP_SIGNALS[step] for step in steps if step in _STEP_SIGNALS}
    tool_errors = sorted({item["tool"] for item in results if item.get("error")})
    signals.update(f"tool_error:{tool}" for tool in tool_errors)
    signals.update(f"degraded:{item.get('kind')}" for item in trace
                   if isinstance(item, dict) and item.get("step") == "degraded")
    if any(item.get("empty") and item.get("tool") == "find_registered_sources" for item in results):
        signals.add("empty_source_search")
    if "record_development_idea" in tools:
        signals.add("idea_recorded")
    if _SAVE_CLAIM.search(answer or "") and not _WRITE_TOOLS & set(tools):
        signals.add("unbacked_save_claim")
    # Erişim raporu "erişimim yok" demek zorundadır; bu turda kalıp eksik yetenek sayılmaz.
    if _CAPABILITY_GAP.search(answer or "") and "source_access_status" not in tools:
        signals.add("capability_gap")
    if any("step limit" in str(item.get("detail") or "").lower() or "10-step" in str(item.get("detail") or "")
           for item in trace if isinstance(item, dict) and item.get("step") == "error"):
        signals.add("step_limit")
    return {"steps": steps, "tools": [t for t in tools if t], "toolErrors": tool_errors, "signals": sorted(signals)}


def device_tag(client_ip: str | None) -> str | None:
    """Kimlik değil ayrım: aynı cihaz hep aynı 4 haneli etiketi alır; adres geri çıkarılamaz."""
    if not client_ip:
        return None
    return hashlib.sha256(f"nora-device:{client_ip}".encode("utf-8")).hexdigest()[:4].upper()


def session_hash(session_id: str) -> str:
    return hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:16]


def need_label(message: str) -> str:
    if not policy.keeps_need_labels():  # pilot kapalı (Plan 08): etiket tutulmaz
        return ""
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
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS chat_feedback (turn_id INTEGER PRIMARY KEY, rating TEXT NOT NULL, "
                    "note TEXT NOT NULL, created_at REAL NOT NULL)"
                )
                existing = {row[1] for row in connection.execute("PRAGMA table_info(chat_turn_signals)")}
                for column, kind in _USAGE_COLUMNS:
                    if column not in existing:  # 2026-12-23 öncesi tablo (Plan 02)
                        connection.execute(f"ALTER TABLE chat_turn_signals ADD COLUMN {column} {kind}")

    def record(self, session_id: str, *, admin: bool, message: str, trace: list[dict], answer: str,
               now: float | None = None, usage: dict | None = None, user_id: int | None = None,
               channel: str = "web", device_tag: str | None = None) -> dict:
        extracted = extract_signals(trace, answer)
        now = time.time() if now is None else now
        usage = usage or {}
        started = usage.get("startedAt")
        duration_ms = int((time.monotonic() - started) * 1000) if isinstance(started, (int, float)) else None
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    "INSERT INTO chat_turn_signals (session_hash, created_at, admin, tools_json, "
                    "tool_errors_json, signals_json, need_label, model, input_tokens, output_tokens, "
                    "cached_tokens, duration_ms, model_calls, user_id, channel, device_tag)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        session_hash(session_id),
                        now,
                        int(admin),
                        json.dumps(extracted["tools"]),
                        json.dumps(extracted["toolErrors"]),
                        json.dumps(extracted["signals"]),
                        need_label(message),
                        usage.get("model") or None,
                        usage.get("inputTokens"),
                        usage.get("outputTokens"),
                        usage.get("cachedTokens"),
                        duration_ms,
                        usage.get("modelCalls"),
                        user_id,
                        channel,
                        device_tag,
                    ),
                )
                extracted["id"] = cursor.lastrowid
                connection.execute(
                    "DELETE FROM chat_turn_signals WHERE created_at < ?",
                    (now - RETENTION_DAYS * 86400,),
                )
                connection.execute(
                    "DELETE FROM chat_feedback WHERE turn_id NOT IN (SELECT id FROM chat_turn_signals)"
                )
        return extracted

    def record_feedback(self, turn_id: int, session_id: str, rating: str, note: str = "") -> bool:
        """Kullanıcı 👍/👎 (Plan 05). Tur bu oturuma ait değilse False; sonraki geri bildirim öncekini günceller."""
        if rating not in {"up", "down"}:
            raise ValueError("rating must be up or down")
        note = mask_text(" ".join(str(note or "").split()))[0][:FEEDBACK_NOTE_CHARS] if rating == "down" else ""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                row = connection.execute(
                    "SELECT signals_json FROM chat_turn_signals WHERE id = ? AND session_hash = ?",
                    (int(turn_id), session_hash(session_id)),
                ).fetchone()
                if row is None:
                    return False
                signals = set(json.loads(row[0])) - {"user_negative"}
                if rating == "down":
                    signals.add("user_negative")
                connection.execute("UPDATE chat_turn_signals SET signals_json = ? WHERE id = ?",
                                   (json.dumps(sorted(signals)), int(turn_id)))
                connection.execute(
                    "INSERT INTO chat_feedback (turn_id, rating, note, created_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(turn_id) DO UPDATE SET rating = excluded.rating, note = excluded.note, "
                    "created_at = excluded.created_at",
                    (int(turn_id), rating, note, time.time()),
                )
        return True

    def _rows(self, since: float) -> list[dict]:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                "SELECT s.created_at, s.signals_json, s.need_label, s.input_tokens, s.output_tokens, s.duration_ms, "
                "f.note FROM chat_turn_signals s LEFT JOIN chat_feedback f ON f.turn_id = s.id "
                "WHERE s.created_at >= ? ORDER BY s.created_at",
                (since,),
            ).fetchall()
        return [{"createdAt": r[0], "signals": json.loads(r[1]), "needLabel": r[2],
                 "tokens": (r[3] or 0) + (r[4] or 0), "durationMs": r[5], "note": r[6] or ""} for r in rows]

    def recent_turns(self, limit: int = 50) -> list[dict]:
        """Admin "Son turlar" tablosu: etiket, araç, sinyal, model, token, süre; cevap metni yok."""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                "SELECT s.*, f.rating AS feedback FROM chat_turn_signals s "
                "LEFT JOIN chat_feedback f ON f.turn_id = s.id ORDER BY s.id DESC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            ).fetchall()
        return [
            {
                "id": row["id"], "createdAt": row["created_at"], "admin": bool(row["admin"]),
                "needLabel": row["need_label"], "tools": json.loads(row["tools_json"]),
                "signals": json.loads(row["signals_json"]), "model": row["model"],
                "inputTokens": row["input_tokens"], "outputTokens": row["output_tokens"],
                "cachedTokens": row["cached_tokens"], "durationMs": row["duration_ms"],
                "modelCalls": row["model_calls"], "feedback": row["feedback"],
            }
            for row in rows
        ]

    def summary(self, since: float) -> dict:
        """Kategori ve sayı; en kötü turlar yalnızca etiket ve sinyal ile."""
        rows = self._rows(since)
        counts = Counter(signal.split(":", 1)[0] for row in rows for signal in row["signals"])
        worst = sorted(
            (row for row in rows if row["signals"] and row["signals"] != ["idea_recorded"]),
            key=lambda row: len(row["signals"]),
            reverse=True,
        )[:5]
        durations = [row["durationMs"] for row in rows if row["durationMs"] is not None]
        return {
            "turns": len(rows),
            "totalTokens": sum(row["tokens"] for row in rows),
            "medianDurationMs": int(statistics.median(durations)) if durations else None,
            "turnsWithSignals": sum(1 for row in rows if row["signals"]),
            "counts": dict(counts),
            "worstTurns": [{"needLabel": row["needLabel"], "signals": row["signals"]} for row in worst],
        }

    def tool_stats(self, since: float) -> dict[str, dict]:
        """Araç başına kullanım ve hata sayısı (gece geliştirme takvimi için)."""
        stats: dict[str, dict] = {}
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                "SELECT tools_json, tool_errors_json FROM chat_turn_signals WHERE created_at >= ?", (since,)
            ).fetchall()
        for tools_json, errors_json in rows:
            for tool in set(json.loads(tools_json)):
                stats.setdefault(tool, {"uses": 0, "errors": 0})["uses"] += 1
            for tool in set(json.loads(errors_json)):
                stats.setdefault(tool, {"uses": 0, "errors": 0})["errors"] += 1
        return stats

    def unmet_needs(self, since: float, limit: int = 20) -> list[dict]:
        """Karşılanamamış görünen istekler: capability_gap, boş kaynak araması veya cevabın bozulması."""
        unmet = {"capability_gap", "empty_source_search", "control_echo", "ungrounded_flagged", "step_limit",
                 "user_negative", "answer_mismatch"}
        return [
            {"needLabel": row["needLabel"], "signals": row["signals"], "note": row["note"]}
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
                candidate = {"question": question, "signals": need.get("signals")}
                if need.get("note"):  # 👎 notu: admin onayında beklenti ipucu
                    candidate["note"] = need["note"]
                handle.write(json.dumps(candidate, ensure_ascii=False) + "\n")
                added += 1
    return added


def session_signals(store: TurnSignalStore, session_id: str) -> list[list[str]]:
    """Bir oturumun turlarındaki sinyaller (gerileme betiği için)."""
    with closing(sqlite3.connect(store.db_path, timeout=10)) as connection:
        rows = connection.execute(
            "SELECT signals_json FROM chat_turn_signals WHERE session_hash = ? ORDER BY id",
            (session_hash(session_id),),
        ).fetchall()
    return [json.loads(row[0]) for row in rows]
