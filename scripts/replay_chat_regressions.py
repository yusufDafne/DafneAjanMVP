"""Gerileme setini canlı Nora API'sine karşı tekrar oynatır, koşuyu kaydeder ve önceki koşuyla karşılaştırır.

Kullanım (proje kökünden):
    venv/Scripts/python scripts/replay_chat_regressions.py [--limit N] [--url http://127.0.0.1:7000]
                                                          [--baseline RUN_ID]

Girdi: workspace/eval/chat_regressions.jsonl, her satırda
    {"question": "...", "expect": ["A|B", "C"], "forbid": ["2025"], "maxSeconds": 60, "origin": "..."}
expect'teki her öğe cevapta geçmeli ("|" alternatif); forbid'deki hiçbiri geçmemeli; maxSeconds aşılmamalı.
Admin bu dosyayı gece adaylarından (workspace/eval/chat_regression_candidates.jsonl) panelden seçer.
Kural (AGENT.md): prompt/model/araç/GAS değişikliğinden önce bir koşu alınır, sonra --baseline ile karşılaştırılır.
Kök 08: vaka "oracle" ({"tool": "sheet_table_query", "args": {...}}) ve "expectFromOracle" (["rows.0.TARİH"])
taşırsa beklenti koşu anında kaynaktan hesaplanır; --repeat 3 vaka başına başarı oranı verir; hakem model
(NORA_JUDGE_MODEL, yoksa gemini-3.6-flash) anlamsal karar verir, hata olursa metin eşleşmesi.
İstekler X-Nora-Eval: 1 başlığıyla gider: kalıcı hafıza okunmaz/yazılmaz (yalnızca bu makineden kabul edilir).
Çıkış kodu: --baseline verilmişse yalnızca yeni kırılmada 1; verilmemişse herhangi bir kötü vakada 1.
Sinyaller sunucunun yazdığı chat_turn_signals tablosundan okunur; API izi yalnızca admin IP'sine döner.
"""
import argparse
import asyncio
import json
import os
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

from nora.modules.conversations.eval_judge import (  # noqa: E402
    ORACLE_TOOLS,
    combine,
    compare_rates,
    judge,
    oracle_expectations,
    pass_rate,
)
from nora.modules.conversations.regressions import (  # noqa: E402
    CASES_FILE,
    FAILING_SIGNALS,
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


DEFAULT_JUDGE_MODEL = "gemini-3.6-flash"  # 3.8-flash 2026-12-24 testinde >120 sn askıda kaldı


def _judge_model() -> str:
    explicit = os.getenv("NORA_JUDGE_MODEL", "").strip()
    if explicit:
        return explicit
    allowed = [m.strip() for m in os.getenv("GEMINI_ALLOWED_MODEL_IDS", "").split(",") if m.strip()]
    # gemini-4-hydrogen ücretsiz katmanda günde 20 istekle sınırlı (2026-12-24: tek koşuda bitti).
    return DEFAULT_JUDGE_MODEL if DEFAULT_JUDGE_MODEL in allowed else (allowed[0] if allowed else "")


def _run_oracle(case: dict):
    """Kök 08: beklentiyi koşu anında kaynaktan hesaplar (GAS, salt okuma). Hata → 'değerlendirilemedi'."""
    oracle = case.get("oracle")
    if not oracle:
        return None, None
    if oracle.get("tool") not in ORACLE_TOOLS:
        return None, f"oracle aracı desteklenmiyor: {oracle.get('tool')}"
    try:
        from nora.adapters.google_apps_script.mcp_bridge import gas
        if oracle["tool"] == "report_composite_query":
            from nora.modules.reports.composite_query import run_composite
            from nora.modules.reports.project_sources import ProjectSourceStore
            return asyncio.run(run_composite(dict(oracle.get("args") or {}), gas=gas,
                                             sources=ProjectSourceStore(ROOT / "workspace" / "nora.sqlite3"))), None
        return asyncio.run(gas.call(oracle["tool"], dict(oracle.get("args") or {}))), None
    except Exception as error:
        return None, f"{type(error).__name__}: {str(error)[:160]}"


def _ask(url: str, question: str, session: str):
    try:
        response = httpx.post(f"{url}/api/v1/chat", json={"message": question, "session_id": session},
                              headers={"X-Nora-Eval": "1"}, timeout=300)
        status_code = response.status_code
        return status_code, str(response.json().get("answer", "")) if status_code == 200 else ""
    except httpx.HTTPError as error:  # tek vakanın zaman aşımı koşuyu düşürmez; vaka kötü sayılır
        return 0, f"[istek hatası: {type(error).__name__}]"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--url", default="http://127.0.0.1:7000")
    parser.add_argument("--baseline", type=int, help="karşılaştırılacak önceki koşu kimliği")
    parser.add_argument("--repeat", type=int, default=1, help="her vaka kaç kez koşulsun (Kök 08: 3)")
    parser.add_argument("--no-judge", action="store_true", help="hakem modeli kapat (yalnızca metin eşleşmesi)")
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
    judge_model = "" if args.no_judge else _judge_model()
    api_key = os.getenv("GEMINI_API_KEY", "")
    repeat = max(1, min(args.repeat, 5))
    run_started = time.time()
    results = []
    for index, case in enumerate(cases[: args.limit], 1):
        oracle_result, oracle_error = _run_oracle(case)
        if oracle_error:
            results.append({"question": case["question"], "ok": False, "evaluable": False, "signals": [],
                            "missing": [], "forbidden": [], "slow": False, "seconds": 0.0, "passRate": 0.0,
                            "oracleError": oracle_error})
            print(f"{index:>2}. N/A  oracle değerlendirilemedi | {case['question'][:60]} | {oracle_error}")
            continue
        expect = list(case.get("expect") or []) + oracle_expectations(case, oracle_result)
        runs = []
        for _ in range(repeat):
            session = f"regression-{uuid.uuid4().hex[:8]}"
            started = time.time()
            status_code, answer = _ask(args.url, case["question"], session)
            signals = [s for turn in session_signals(signal_store, session) for s in turn if s != "idea_recorded"]
            result = evaluate_case({**case, "expect": expect}, status_code=status_code, answer=answer,
                                   signals=signals, seconds=time.time() - started)
            text = {**result, "statusOk": status_code == 200,
                    "failingSignals": [s for s in signals if s.split(":", 1)[0] in FAILING_SIGNALS]}
            judgement = judge(case, answer, oracle_result, model=judge_model, api_key=api_key) if judge_model else None
            runs.append({**combine(text, judgement), "answer": answer[:300]})
        rate = pass_rate(runs)
        last = runs[-1]
        results.append({key: last[key] for key in ("question", "signals", "missing", "forbidden", "slow")}
                       | {"ok": rate >= 0.5, "passRate": rate, "runs": len(runs),
                          "seconds": round(sum(r["seconds"] for r in runs) / len(runs), 1),
                          "judge": last.get("judge"), "expect": expect})
        flag = "OK " if rate >= 0.5 else "BAD"
        print(f"{index:>2}. {flag} {rate * 100:3.0f}% ({len(runs)}x) {results[-1]['seconds']:5.1f}s | {case['question'][:60]}")
        reason = (last.get("judge") or {}).get("reason") or "-"
        print(f"    sinyal: {', '.join(last['signals']) or '-'} | eksik: {', '.join(last['missing']) or '-'}"
              f" | yasak: {', '.join(last['forbidden']) or '-'}{' | YAVAŞ' if last['slow'] else ''}"
              f" | hakem: {reason[:120]} | cevap: {last['answer'][:140].replace(chr(10), ' ')}")
    run_id = run_store.save(results, started_at=run_started, git_sha=_git_sha(), gas_version=_gas_version(),
                            prompt_hash=_prompt_hash(run_started), routing=_routing())
    clean = sum(1 for item in results if item["ok"])
    print(f"\nKoşu #{run_id}: {clean}/{len(results)} temiz (tekrar {repeat}, hakem {judge_model or 'yok'})")
    if baseline is None:
        return 0 if clean == len(results) else 1
    diff = compare_rates(baseline["results"], results)
    legacy = compare_runs(baseline["results"], results)
    print(f"\nKarşılaştırma #{baseline['runId']} → #{run_id}")
    print("| Durum | Vaka |\n|---|---|")
    for label, key, source in (("yeni kırılan", "newlyBroken", diff), ("yeni düzelen", "newlyFixed", diff),
                               ("kararsız", "unstable", diff), ("yavaşlayan", "slower", legacy)):
        for question in source[key]:
            print(f"| {label} | {question[:80]} |")
    if not any(diff.values()) and not legacy["slower"]:
        print("| fark yok | - |")
    return 1 if diff["newlyBroken"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
