"""Admin "Nora'nın zihni" canlı akışı: Nora ↔ AI iç diyaloğu ve kullanıcıların gördüğü konuşmalar.

Kaynak: `ai_exchanges` (istek/yanıt gövdesi; Kök 10 saklama kademesi 7 gün tam kayıt) ve
`conversation_messages`. Her istekten yalnızca son içerik alınır (Nora'nın o an AI'ya söylediği: kullanıcı
mesajı, araç sonucu ya da kontrol dürtmesi); yanıttan AI'nın kararı (araç çağrısı, düşünce, taslak).
Tüm metinler TCKN/IBAN/telefon maskesinden geçer. Yalnızca admin uç noktası kullanır.
"""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from nora.modules.conversations.html_presenter import html_to_text, looks_html
from nora.modules.conversations.sensitive_mask import mask_text
from nora.modules.conversations.turn_signals import session_hash

STEP_CHARS = 1200
ARGS_CHARS = 400
CONTROL_MARK = "[Otomatik sistem kontrolü"
RUN_LABELS = {
    "chat": "Sohbet", "idea_generation": "Fikir üretimi", "knowledge_deepen": "Bilgi derinleştirme",
    "knowledge_quality": "Not kalite kontrolü", "sheet_discovery": "Tablo keşfi",
    "sheet_template_index": "Tablo indeksleme", "nightly_review": "Gece incelemesi",
    "knowledge_analysis": "GAS analizi", "development_review": "Fikir değerlendirme",
}


def _clip(text, limit: int = STEP_CHARS) -> str:
    masked, _ = mask_text(str(text or ""))
    masked = " ".join(masked.split()) if limit <= ARGS_CHARS else masked.strip()
    return masked if len(masked) <= limit else masked[: limit - 1] + "…"


def _result_summary(response) -> str:
    """Araç sonucunun kısa özeti: hata, satır/kaynak sayısı ya da ilk alanlar."""
    result = response.get("result", response) if isinstance(response, dict) else response
    if isinstance(result, dict):  # güvenlik işareti ve sistem notu Nora'nındır; özeti kirletmez
        result = {k: v for k, v in result.items() if not k.startswith("untrusted") and k != "sistemNotu"}
        if result.get("error"):
            return f"hata: {result['error']}"
        counts = [f"{key}: {len(value)}" for key, value in result.items() if isinstance(value, list)]
        flags = [key for key in ("truncated",) if result.get(key)]
        head = ", ".join(counts + flags)
        preview = json.dumps({k: v for k, v in result.items() if not isinstance(v, list)},
                             ensure_ascii=False, default=str)
        return f"{head} · {preview}" if head else preview
    return json.dumps(result, ensure_ascii=False, default=str)


def exchange_steps(request_json: str | None, response_json: str | None) -> list[dict]:
    steps: list[dict] = []
    try:
        contents = json.loads(request_json) if request_json else []
    except ValueError:
        contents = []
    last = contents[-1] if isinstance(contents, list) and contents else None
    for part in (last or {}).get("parts") or [] if isinstance(last, dict) else []:
        if not isinstance(part, dict):
            continue
        if part.get("function_response"):
            response = part["function_response"]
            steps.append({"role": "tool_result", "name": response.get("name"),
                          "text": _clip(_result_summary(response.get("response") or {}), ARGS_CHARS)})
        elif part.get("text"):
            text = str(part["text"])
            if text.startswith(CONTROL_MARK):
                steps.append({"role": "control", "text": _clip(text.split("] ", 1)[-1])})
            elif text.lstrip().startswith('{"question"'):
                steps.append({"role": "check", "text": _clip(text, ARGS_CHARS)})
            else:
                steps.append({"role": "user", "text": _clip(text)})
    try:
        response = json.loads(response_json) if response_json else {}
    except ValueError:
        response = {}
    candidates = response.get("candidates") or [] if isinstance(response, dict) else []
    parts = ((candidates[0] or {}).get("content") or {}).get("parts") or [] if candidates else []
    has_call = any(isinstance(p, dict) and p.get("function_call") for p in parts)
    verifier = any(step["role"] == "check" for step in steps)  # doğrulayıcının kararı Nora'nın cevabı değildir
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("function_call"):
            call = part["function_call"]
            steps.append({"role": "tool_call", "name": call.get("name"),
                          "text": _clip(json.dumps(call.get("args") or {}, ensure_ascii=False, default=str), ARGS_CHARS)})
        elif part.get("text"):
            role = "check" if verifier else "thought" if part.get("thought") or has_call else "ai_text"
            steps.append({"role": role, "text": _clip(part["text"])})
    return steps


def _identities(connection) -> tuple[dict, str | None]:
    """session_hash → kimlik etiketi (Kök 01 kişi kaydı; eski turlarda admin bayrağı)."""
    people, admin_name = {}, None
    try:
        for row in connection.execute("SELECT id, name, title, is_admin FROM nora_users"):
            people[row["id"]] = row["name"]
            if row["is_admin"] and admin_name is None:
                admin_name = row["name"]
    except sqlite3.OperationalError:
        pass
    labels: dict[str, str] = {}
    try:
        rows = connection.execute("SELECT * FROM chat_turn_signals ORDER BY id").fetchall()
    except sqlite3.OperationalError:
        rows = []
    for row in rows:  # son kayıt kazanır
        keys = row.keys()
        channel = row["channel"] if "channel" in keys else None
        user_id = row["user_id"] if "user_id" in keys else None
        tag = row["device_tag"] if "device_tag" in keys else None
        if channel == "eval":
            labels[row["session_hash"]] = "Değerlendirme koşusu"
        elif user_id and user_id in people:
            labels[row["session_hash"]] = people[user_id]
        elif row["admin"]:
            labels[row["session_hash"]] = admin_name or "Admin"
        elif tag:
            labels[row["session_hash"]] = f"Cihaz {tag}"
        else:
            labels.setdefault(row["session_hash"], "Tanınmayan kullanıcı")
    return labels, admin_name


def _who(labels: dict, digest: str, session_id: str = "") -> str:
    if session_id.startswith("regression-"):
        return "Değerlendirme koşusu"
    if session_id.startswith("people-admin-"):
        return "Admin paneli"
    return labels.get(digest, "Tanınmayan kullanıcı")


def thinking_turns(db_path: Path | str, *, limit: int = 20, max_exchanges: int = 200) -> dict:
    """Düz akış: her yeni kullanıcı mesajı yeni tur açar; turlar en yeni önce, tur içi kronolojik."""
    with closing(sqlite3.connect(db_path, timeout=10)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT id, run_id, model, request_json, response_json, status, error_type, input_tokens,"
            " output_tokens, duration_ms, created_at FROM ai_exchanges ORDER BY id DESC LIMIT ?", (max_exchanges,),
        ).fetchall()
        run_ids = sorted({row["run_id"] for row in rows if row["run_id"]})
        kinds = {}
        if run_ids:
            marks = ",".join("?" * len(run_ids))
            kinds = dict(connection.execute(f"SELECT run_id, kind FROM agent_runs WHERE run_id IN ({marks})",
                                            run_ids).fetchall())
        labels, _ = _identities(connection)
    turns: list[dict] = []
    open_turn: dict[str, dict] = {}
    for row in reversed(rows):  # kronolojik
        run_id = row["run_id"] or f"exchange-{row['id']}"
        chat = run_id.startswith("chat-")
        steps = exchange_steps(row["request_json"], row["response_json"])
        user_text = next((step["text"] for step in steps if step["role"] == "user"), None)
        current = open_turn.get(run_id)
        if current is None or (chat and user_text and user_text != current["question"]):
            current = {
                "key": f"{run_id}:{row['id']}", "kind": "chat" if chat else kinds.get(run_id, "other"),
                "who": _who(labels, run_id[5:21]) if chat else RUN_LABELS.get(kinds.get(run_id, ""), "Arka plan işi"),
                "question": user_text, "calls": [],
            }
            open_turn[run_id] = current
            turns.append(current)
        current["calls"].append({
            "id": row["id"], "at": row["created_at"], "model": row["model"], "status": row["status"],
            "error": row["error_type"], "inputTokens": row["input_tokens"], "outputTokens": row["output_tokens"],
            "durationMs": row["duration_ms"], "steps": steps,
            "stripped": row["request_json"] is None and row["response_json"] is None,
        })
    for turn in turns:
        turn["at"] = turn["calls"][-1]["at"]
    turns.sort(key=lambda turn: turn["at"], reverse=True)
    return {"turns": turns[:limit], "lastAt": rows[0]["created_at"] if rows else None}


def conversation_turns(db_path: Path | str, *, limit: int = 40, sessions: int = 30) -> list[dict]:
    """Kullanıcının gördüğü konuşma: soru + Nora'nın cevabı çiftleri, oturumlar arası en yeni önce (maskeli)."""
    with closing(sqlite3.connect(db_path, timeout=10)) as connection:
        connection.row_factory = sqlite3.Row
        labels, _ = _identities(connection)
        latest = connection.execute(
            "SELECT session_id, MAX(created_at) AS last_at FROM conversation_messages GROUP BY session_id"
            " ORDER BY last_at DESC LIMIT ?", (sessions,),
        ).fetchall()
        turns = []
        for session in latest:
            session_id = session["session_id"]
            who = _who(labels, session_hash(session_id), session_id)
            messages = connection.execute(
                "SELECT id, role, content, created_at FROM conversation_messages WHERE session_id = ?"
                " ORDER BY id DESC LIMIT ?", (session_id, limit * 2),
            ).fetchall()
            pending = None
            for message in reversed(messages):
                if message["role"] == "user":
                    pending = {"id": message["id"], "who": who, "at": message["created_at"],
                               "questionAt": message["created_at"], "answerAt": None,
                               "question": _clip(message["content"], 4000), "answer": None}
                    turns.append(pending)
                elif pending is not None and pending["answer"] is None:
                    content = message["content"]  # HTML cevap kullanıcının gördüğü gibi okunur metne iner
                    pending["answer"] = _clip(html_to_text(content) if looks_html(content) else content, 4000)
                    pending["at"] = pending["answerAt"] = message["created_at"]
    turns.sort(key=lambda turn: turn["at"], reverse=True)
    return turns[:limit]
