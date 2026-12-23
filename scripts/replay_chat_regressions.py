"""Gerileme setini canlı Nora API'sine karşı tekrar oynatır ve tur sinyallerini raporlar.

Kullanım (proje kökünden):
    venv/Scripts/python scripts/replay_chat_regressions.py [--limit N] [--url http://127.0.0.1:7000]

Girdi: workspace/eval/chat_regressions.jsonl, her satırda {"question": "...", "expect": ["A|B", "C"]}:
expect'teki her öğe cevapta geçmeli; bir öğedeki "|" alternatiflerden biri yeterlidir.
Admin bu dosyayı gece üretilen workspace/eval/chat_regression_candidates.jsonl adaylarından seçer.
Her prompt, model veya araç değişikliğinden önce ve sonra koşulur (AgentPlans/AjanGelistirmeFikirleri.md #1).
Sinyaller sunucunun yazdığı chat_turn_signals tablosundan okunur; API izi yalnızca admin IP'sine döner.
"""
import argparse
import json
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server" / "src"))

from nora.modules.conversations.turn_signals import TurnSignalStore, session_signals  # noqa: E402
from nora.platform.config import DATABASE_PATH, WORKSPACE_DIR  # noqa: E402

# Başarısızlık sayılan sinyaller; tool_error/nudge kurtarılmış ara adımlar olabilir, bilgi amaçlı gösterilir.
FAILING_SIGNALS = {"capability_gap", "empty_source_search", "control_echo", "ungrounded_flagged",
                   "ungrounded_names", "step_limit", "turn_error"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--url", default="http://127.0.0.1:7000")
    args = parser.parse_args()
    path = WORKSPACE_DIR / "eval" / "chat_regressions.jsonl"
    if not path.exists():
        print(f"Gerileme seti yok: {path}")
        return 1
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    store = TurnSignalStore(DATABASE_PATH)
    failures = 0
    sys.stdout.reconfigure(encoding="utf-8")
    for index, case in enumerate(cases[: args.limit], 1):
        session = f"regression-{uuid.uuid4().hex[:8]}"
        started = time.time()
        response = httpx.post(
            f"{args.url}/api/v1/chat",
            json={"message": case["question"], "session_id": session},
            timeout=300,
        )
        answer = str(response.json().get("answer", "")) if response.status_code == 200 else ""
        signals = [s for turn in session_signals(store, session) for s in turn if s != "idea_recorded"]
        expect = case.get("expect") or []
        expect = [expect] if isinstance(expect, str) else expect
        missing = [item for item in expect
                   if not any(alt.casefold() in answer.casefold() for alt in item.split("|"))]
        failing = [s for s in signals if s.split(":", 1)[0] in FAILING_SIGNALS]
        ok = response.status_code == 200 and not failing and not missing
        failures += not ok
        print(f"{index:>2}. {'OK ' if ok else 'BAD'} {time.time() - started:5.1f}s | {case['question'][:60]}")
        print(f"    sinyal: {', '.join(signals) or '-'} | eksik: {', '.join(missing) or '-'}"
              f" | cevap: {answer[:140].replace(chr(10), ' ')}")
    print(f"\n{len(cases[: args.limit]) - failures}/{len(cases[: args.limit])} temiz")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
