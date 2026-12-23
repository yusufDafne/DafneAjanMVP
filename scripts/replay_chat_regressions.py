"""Gerileme setini canlı Nora API'sine karşı tekrar oynatır, koşuyu kaydeder ve önceki koşuyla karşılaştırır.

Kullanım (proje kökünden):
    venv/Scripts/python scripts/replay_chat_regressions.py [--limit N] [--url http://127.0.0.1:7000]
                                                          [--baseline RUN_ID]

Girdi: workspace/eval/chat_regressions.jsonl, her satırda
    {"question": "...", "expect": ["A|B", "C"], "forbid": ["2025"], "maxSeconds": 60, "origin": "..."}
expect'teki her öğe cevapta geçmeli ("|" alternatif); forbid'deki hiçbiri geçmemeli; maxSeconds aşılmamalı.
Admin bu dosyayı gece adaylarından (workspace/eval/chat_regression_candidates.jsonl) panelden seçer.
Kural (AGENT.md): prompt/model/araç/GAS değişikliğinden önce bir koşu alınır, sonra --baseline ile karşılaştırılır.
Çıkış kodu: --baseline verilmişse yalnızca yeni kırılmada 1; verilmemişse herhangi bir kötü vakada 1.
Sinyaller sunucunun yazdığı chat_turn_signals tablosundan okunur; API izi yalnızca admin IP'sine döner.
"""
import argparse
import asyncio
import json
import sqlite3
import subprocess
import sys
import time
import uuid
from contextlib import closing
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server" / "src"))

from nora.modules.conversations.regressions import (  # noqa: E402
    CASES_FILE,
    RegressionRunStore,
    compare_runs,
    evaluate_case,
)
from nora.modules.conversations.turn_signals import TurnSignalStore, session_signals  # noqa: E402
from nora.platform.config import DATABASE_PATH, WORKSPACE_DIR  # noqa: E402


def _git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _gas_version() -> str | None:
    try:
        from nora.adapters.google_apps_script.mcp_bridge import gas
        health = asyncio.run(gas.call("system_health", {}))
        return str((health or {}).get("version") or "") or None
    except Exception:  # sürüm yalnızca bilgi amaçlı; koşuyu durdurmaz
        return None


def _prompt_hash(since: float) -> str | None:
    with closing(sqlite3.connect(DATABASE_PATH, timeout=10)) as connection:
        row = connection.execute(
            "SELECT prompt_hash FROM ai_exchanges WHERE created_at >= ? AND prompt_hash IS NOT NULL "
            "ORDER BY id DESC LIMIT 1", (since,)).fetchone()
    return row[0] if row else None


def _routing() -> dict | None:
    try:
        from nora.modules.administration.ai_provider_settings import AIProviderSettingsStore
        return AIProviderSettingsStore().routing_policy()
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--url", default="http://127.0.0.1:7000")
    parser.add_argument("--baseline", type=int, help="karşılaştırılacak önceki koşu kimliği")
    args = parser.parse_args()
    path = WORKSPACE_DIR / "eval" / CASES_FILE
    if not path.exists():
        print(f"Gerileme seti yok: {path}")
        return 1
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    signal_store = TurnSignalStore(DATABASE_PATH)
    run_store = RegressionRunStore(DATABASE_PATH)
    baseline = run_store.get(args.baseline) if args.baseline else None
    if args.baseline and baseline is None:
        print(f"Koşu bulunamadı: {args.baseline}")
        return 1
    sys.stdout.reconfigure(encoding="utf-8")
    run_started = time.time()
    results = []
    for index, case in enumerate(cases[: args.limit], 1):
        session = f"regression-{uuid.uuid4().hex[:8]}"
        started = time.time()
        try:
            response = httpx.post(
                f"{args.url}/api/v1/chat",
                json={"message": case["question"], "session_id": session},
                timeout=300,
            )
            status_code = response.status_code
            answer = str(response.json().get("answer", "")) if status_code == 200 else ""
        except httpx.HTTPError as error:  # tek vakanın zaman aşımı koşuyu düşürmez; vaka kötü sayılır
            status_code, answer = 0, f"[istek hatası: {type(error).__name__}]"
        signals = [s for turn in session_signals(signal_store, session) for s in turn if s != "idea_recorded"]
        result = evaluate_case(case, status_code=status_code, answer=answer, signals=signals,
                               seconds=time.time() - started)
        results.append(result)
        print(f"{index:>2}. {'OK ' if result['ok'] else 'BAD'} {result['seconds']:5.1f}s | {case['question'][:60]}")
        print(f"    sinyal: {', '.join(signals) or '-'} | eksik: {', '.join(result['missing']) or '-'}"
              f" | yasak: {', '.join(result['forbidden']) or '-'}{' | YAVAŞ' if result['slow'] else ''}"
              f" | cevap: {answer[:140].replace(chr(10), ' ')}")
    run_id = run_store.save(results, started_at=run_started, git_sha=_git_sha(), gas_version=_gas_version(),
                            prompt_hash=_prompt_hash(run_started), routing=_routing())
    clean = sum(1 for item in results if item["ok"])
    print(f"\nKoşu #{run_id}: {clean}/{len(results)} temiz")
    if baseline is None:
        return 0 if clean == len(results) else 1
    diff = compare_runs(baseline["results"], results)
    print(f"\nKarşılaştırma #{baseline['runId']} → #{run_id}")
    print("| Durum | Vaka |\n|---|---|")
    for label, key in (("yeni kırılan", "newlyBroken"), ("yeni düzelen", "newlyFixed"), ("yavaşlayan", "slower")):
        for question in diff[key]:
            print(f"| {label} | {question[:80]} |")
    if not any(diff.values()):
        print("| fark yok | - |")
    return 1 if diff["newlyBroken"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
