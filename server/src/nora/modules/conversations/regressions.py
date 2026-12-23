"""Gerileme seti koşu kaydı, karşılaştırma ve aday onayı (Plan 01: önce ölç, sonra değiştir).

Koşular canlı API'ye karşı `scripts/replay_chat_regressions.py` ile yapılır; burada yalnızca
değerlendirme, saklama ve iki koşunun farkı vardır. Cevap metni saklanmaz.
"""
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH

CANDIDATES_FILE = "chat_regression_candidates.jsonl"
CASES_FILE = "chat_regressions.jsonl"
SLOWER_RATIO = 1.5
# Başarısızlık sayılan sinyaller; tool_error/nudge kurtarılmış ara adımlar olabilir, bilgi amaçlıdır.
FAILING_SIGNALS = {"capability_gap", "empty_source_search", "control_echo", "ungrounded_flagged",
                   "ungrounded_names", "step_limit", "turn_error", "answer_mismatch", "user_negative"}


def _alternatives_missing(items, answer: str) -> list[str]:
    items = [items] if isinstance(items, str) else list(items or [])
    folded = answer.casefold()
    return [item for item in items if not any(alt.casefold() in folded for alt in str(item).split("|"))]


def evaluate_case(case: dict, *, status_code: int, answer: str, signals: list[str], seconds: float) -> dict:
    """expect: her öğe geçmeli ("|" alternatif); forbid: hiçbiri geçmemeli; maxSeconds: süre sınırı."""
    missing = _alternatives_missing(case.get("expect"), answer)
    forbid = case.get("forbid") or []
    forbid = [forbid] if isinstance(forbid, str) else forbid
    forbidden = [item for item in forbid if str(item).casefold() in answer.casefold()]
    failing = [s for s in signals if s.split(":", 1)[0] in FAILING_SIGNALS]
    slow = bool(case.get("maxSeconds")) and seconds > float(case["maxSeconds"])
    return {
        "question": case["question"],
        "ok": status_code == 200 and not failing and not missing and not forbidden and not slow,
        "signals": signals,
        "missing": missing,
        "forbidden": forbidden,
        "slow": slow,
        "seconds": round(seconds, 1),
    }


def compare_runs(baseline: list[dict], current: list[dict]) -> dict:
    """Soru metniyle eşleştirir: yeni kırılan, yeni düzelen ve %50'den fazla yavaşlayan vakalar."""
    before = {item["question"]: item for item in baseline}
    broken, fixed, slower = [], [], []
    for item in current:
        old = before.get(item["question"])
        if old is None:
            continue
        if old["ok"] and not item["ok"]:
            broken.append(item["question"])
        elif not old["ok"] and item["ok"]:
            fixed.append(item["question"])
        if old.get("seconds") and item.get("seconds", 0) > old["seconds"] * SLOWER_RATIO:
            slower.append(item["question"])
    return {"newlyBroken": broken, "newlyFixed": fixed, "slower": slower}


class RegressionRunStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS regression_runs (
                        run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        started_at REAL NOT NULL,
                        git_sha TEXT,
                        gas_version TEXT,
                        prompt_hash TEXT,
                        routing_json TEXT,
                        results_json TEXT NOT NULL
                    )
                    """
                )

    def save(self, results: list[dict], *, started_at: float | None = None, git_sha: str | None = None,
             gas_version: str | None = None, prompt_hash: str | None = None, routing: dict | None = None) -> int:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    "INSERT INTO regression_runs (started_at, git_sha, gas_version, prompt_hash, routing_json, "
                    "results_json) VALUES (?, ?, ?, ?, ?, ?)",
                    (started_at or time.time(), git_sha, gas_version, prompt_hash,
                     json.dumps(routing, ensure_ascii=False) if routing is not None else None,
                     json.dumps(results, ensure_ascii=False)),
                )
                return int(cursor.lastrowid)

    def recent(self, limit: int = 5) -> list[dict]:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                "SELECT run_id, started_at, git_sha, gas_version, results_json FROM regression_runs "
                "ORDER BY run_id DESC LIMIT ?", (limit,)).fetchall()
        runs = []
        for run_id, started_at, git_sha, gas_version, results_json in rows:
            results = json.loads(results_json)
            runs.append({"runId": run_id, "startedAt": started_at, "gitSha": git_sha, "gasVersion": gas_version,
                         "clean": sum(1 for item in results if item.get("ok")), "total": len(results)})
        return runs

    def get(self, run_id: int) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute("SELECT * FROM regression_runs WHERE run_id = ?", (int(run_id),)).fetchone()
        if row is None:
            return None
        return {"runId": row["run_id"], "startedAt": row["started_at"], "gitSha": row["git_sha"],
                "gasVersion": row["gas_version"], "promptHash": row["prompt_hash"],
                "results": json.loads(row["results_json"])}


def candidate_id(question: str) -> str:
    return hashlib.sha256(question.encode("utf-8")).hexdigest()[:12]


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def pending_candidates(eval_dir: Path) -> list[dict]:
    """Onay bekleyen adaylar; işaretlenmiş (eklendi/yok sayıldı) satırlar tekrar gösterilmez."""
    return [
        {"id": candidate_id(row["question"]), "question": row["question"], "signals": row.get("signals") or [],
         "note": row.get("note") or ""}
        for row in _read_jsonl(Path(eval_dir) / CANDIDATES_FILE)
        if row.get("question") and not row.get("status")
    ]


def decide_candidate(eval_dir: Path, cid: str, action: str, *, expect: list[str] | None = None,
                     forbid: list[str] | None = None) -> bool:
    """action=add → vaka setine yazılır; ignore → yalnızca işaretlenir. Bulunamazsa False."""
    if action not in {"add", "ignore"}:
        raise ValueError("action must be add or ignore")
    eval_dir = Path(eval_dir)
    path = eval_dir / CANDIDATES_FILE
    rows = _read_jsonl(path)
    target = next((row for row in rows if row.get("question") and not row.get("status")
                   and candidate_id(row["question"]) == cid), None)
    if target is None:
        return False
    target["status"] = "added" if action == "add" else "ignored"
    target["decidedAt"] = time.strftime("%Y-%m-%d")
    if action == "add":
        case = {"question": target["question"], "expect": [e for e in (expect or []) if e.strip()],
                "origin": f"gece adayı {target['decidedAt']}: {', '.join(target.get('signals') or [])}"}
        if forbid:
            case["forbid"] = [f for f in forbid if f.strip()]
        with (eval_dir / CASES_FILE).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(case, ensure_ascii=False) + "\n")
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    return True
