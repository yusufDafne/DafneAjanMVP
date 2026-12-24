"""Gece denetimi (`report_audit` işi) ve kademeli anomali bildirimi. Deterministik; AI çağrısı yok.

Akış: Projects kayıt defteri senkronu → etkin denetimler × uygun projeler (GAS hesaplar) →
`knowledge_notes` (`process`/`project:<ad>`/`audit:<denetim>`) → önceki bulguya göre yeni/kötüleşen
anomaliler → sabah admin özeti (+ `notify_contacts` açık denetimlerde kişi defterinden tahmini
ilgiliye) hatırlatma kuyruğuyla mesai saatinde gönderilir (operatör kararı, 2026-12-21).
"""
import time
from datetime import date

from nora.modules.contacts.contact_store import INITIAL_CONTACT, find_contact_for_interests
from nora.modules.monitoring.system_monitor import next_daytime_timestamp
from nora.modules.reports.project_sources import ProjectSourceStore, project_key, sync_from_registry
from nora.modules.reports.report_checks import (
    MAX_TOP,
    ReportCheckStore,
    delta,
    evaluate,
    fill_template,
    fingerprint,
    required_roles,
)

MAX_CALLS_PER_RUN = 40
MAX_CONSECUTIVE_FAILURES = 3
MAX_MAILS_PER_RUN = 20
AUDIT_KIND_PREFIX = "audit:"
CURSOR_KIND_PREFIX = "cursor:"


def project_subject(project: str) -> str:
    return f"project:{project}"


def _latest(knowledge, subject: str, kind: str) -> dict | None:
    notes = knowledge.list_notes(subject_id=subject, kind=kind, origin="system", limit=1)
    return notes[0]["payload"] if notes else None


def eligible_projects(check: dict, sources: ProjectSourceStore) -> list[str]:
    excluded = {project_key(p) for p in check.get("excludeProjects") or []}
    roles = required_roles(check["params"])
    return [
        item["project"] for item in sources.projects()
        if str(item.get("status") or "Aktif").casefold() in {"aktif", "active", ""}
        and project_key(item["project"]) not in excluded
        and all(item["roles"].get(role, {}).get("accessible") for role in roles)
    ]


async def run_check(gas, check: dict, project: str, sources: ProjectSourceStore, knowledge,
                    *, record: bool = True, today: date | None = None) -> dict:
    """Tek denetimi tek projede çalıştırır. record=False sohbet içi anlık sorgudur (hafıza ve imleç değişmez)."""
    name = sources.match_project(project)
    if not name:
        return {"status": "skipped", "reason": "Proje kayıtlı proje kaynaklarında bulunamadı", "project": project}
    ids = {}
    for role in sorted(required_roles(check["params"])):
        sid = sources.resolve(name, role)
        if not sid:
            return {"status": "skipped", "reason": f"'{role}' kaynağı yok ya da erişilemiyor", "project": name}
        ids[role] = sid
    subject = project_subject(name)
    cursor_note = _latest(knowledge, subject, CURSOR_KIND_PREFIX + check["id"]) or {}
    params = fill_template(check["params"], project=name, sources=ids, cursor=int(cursor_note.get("row") or 0), today=today)
    result = await gas.call(check["action"], params)
    finding = evaluate(check, result if isinstance(result, dict) else {}, today=today)
    previous = _latest(knowledge, subject, AUDIT_KIND_PREFIX + check["id"])
    if previous and previous.get("version") != check["version"]:
        previous = None  # denetim tanımı değişti: eski bulguyla kıyaslama anlamsız
    change = delta(previous, finding)
    payload = {
        "checkId": check["id"], "title": check["title"], "version": check["version"], "project": name,
        "severity": check["severity"], "ruleType": check["rule"]["type"], "count": finding["count"],
        "anomaly": finding["anomaly"], "fingerprint": fingerprint(finding), "keys": finding["keys"],
        "top": finding["top"], "extra": finding["extra"], "delta": change, "runAt": time.time(),
    }
    if record:
        knowledge.add_note("process", subject, AUDIT_KIND_PREFIX + check["id"], payload, "system")
        if check["rule"].get("cursor") and finding["extra"].get("lastDataRow"):
            knowledge.add_note("process", subject, CURSOR_KIND_PREFIX + check["id"],
                               {"row": finding["extra"]["lastDataRow"], "at": time.time()}, "system")
    return {"status": "ok", **payload}


def audit_fact_lines(knowledge, *, limit: int = 12) -> list[str]:
    """Sohbet bağlamı için son denetim bulguları (tek satır, ham satır yok)."""
    latest: dict[tuple, dict] = {}
    for note in knowledge.list_notes(origin="system", limit=500):
        if note["subject_type"] != "process" or not note["kind"].startswith(AUDIT_KIND_PREFIX):
            continue
        latest.setdefault((note["subject_id"], note["kind"]), note["payload"])
    items = sorted(latest.values(), key=lambda p: (not p.get("anomaly"), p.get("project", ""), p.get("checkId", "")))
    lines = []
    for p in items[:limit]:
        when = time.strftime("%Y-%m-%d", time.localtime(p.get("runAt") or 0))
        state = "ANOMALİ" if p.get("anomaly") else "bilgi" if p.get("ruleType") == "info" else "temiz"
        detail = (
            f"son dolu gün {p['extra'].get('lastFilledDate')}, {p['count']} gün boşluk"
            if p.get("ruleType") == "gap_days_gte" else f"{p.get('count')} kayıt"
        )
        lines.append(f"{when} · {p.get('project')} · {p.get('title')} ({p.get('checkId')}): {detail} [{state}]")
    return lines


def _cell(value) -> str:
    # Hücre metnindeki '|' markdown tablosunu böler.
    text = f"{value:g}" if isinstance(value, float) else str(value if value is not None else "")
    return " ".join(text.replace("|", "/").split())[:120]


def _md_table(header: list[str], rows: list[list]) -> list[str]:
    return [
        "| " + " | ".join(_cell(h) for h in header) + " |",
        "|" + "---|" * len(header),
        *("| " + " | ".join(_cell(v) for v in row) + " |" for row in rows),
    ]


def _alert_rows(alert: dict) -> tuple[list[str], list[list]]:
    """Bulgu satırlarını tablo başlığı + satırlara çevirir; yeni anahtarlar 'yeni' etiketi alır."""
    new_keys = set(map(str, alert["delta"].get("newKeys") or []))
    items = [i for i in alert["top"][:10] if isinstance(i, dict)]
    if not items:
        return [], []
    if "gapDays" in items[0]:
        return ["Son dolu gün", "Girilmeyen gün"], [[i["lastFilledDate"], i["gapDays"]] for i in items]
    if "net" in items[0]:
        return ["Kalem", "Net", "Giriş", "Çıkış", "Durum"], [
            [i["key"], i["net"], i["positive"], i["negative"], "yeni" if str(i["key"]) in new_keys else ""]
            for i in items
        ]
    parsed = []
    for i in items:
        values = i.get("values") if "values" in i else i.get("key")
        values = values if isinstance(values, list) else [values]
        # anahtar biçimi report_checks._row_key / evaluate ile aynı olmalı
        key = " | ".join(str(v) for v in (values[:3] if "values" in i else values))
        tail = [f"[aç]({i['link']})" if i.get("link") else "", "yeni" if key in new_keys else ""]
        parsed.append((values, tail))
    width = max(len(values) for values, _ in parsed)
    columns = list((alert.get("extra") or {}).get("columns") or [])[:width]
    header = columns + [f"Alan {n + 1}" for n in range(len(columns), width)] + ["Hücre", "Durum"]
    return header, [values + [""] * (width - len(values)) + tail for values, tail in parsed]


def _alert_markdown(alerts: list[dict]) -> str:
    lines = []
    for a in alerts:
        prev = a["delta"].get("previousCount")
        new_count = len(a["delta"].get("newKeys") or [])
        lines.append(
            f"### {a['project']} — {a['title']}\n"
            f"Toplam **{a['count']}**" + (f" (önceki denetim: {prev})" if prev is not None else " (ilk denetim)")
            + (f", yeni: {new_count}" if new_count else "") + ".\n"
        )
        header, rows = _alert_rows(a)
        if rows:
            lines.extend(_md_table(header, rows))
            if a["count"] > len(rows):
                lines.append(f"\n_İlk {len(rows)} satır gösterildi._")
        lines.append("")
    return "\n".join(lines)


def queue_notifications(alerts: list[dict], checks: dict[str, dict], reminders, *, now: float,
                        subscriptions=None, people: list[dict] | None = None,
                        extra_admin_lines: list[str] | None = None) -> int:
    """Kök 07: admin özeti + abonelere kişi başına tek özet; mesai saatine planlanır.

    `notify_contacts` bayrağı artık gönderim yapmaz: tahmini ilgili yalnızca öneri olarak admin özetine yazılır.
    Kota için alıcılar sıralanır (dünden kısılan → admin → yönetici → diğer); sınırı aşanlar ertesi gün önce gelir.
    """
    if not alerts and not extra_admin_lines:
        return 0
    from nora.modules.notifications.subscriptions import recipient_rank

    run_at = next_daytime_timestamp(now)
    day = time.strftime("%Y-%m-%d", time.localtime(run_at))
    admin_email = INITIAL_CONTACT[1].lower()
    outbox: dict[str, list[dict]] = {admin_email: list(alerts)}
    suggestions = []
    for alert in alerts:
        check = checks[alert["checkId"]]
        if subscriptions is not None:
            for email in subscriptions.recipients(alert["checkId"], alert["project"]):
                outbox.setdefault(email, []).append(alert)
        if check.get("notifyContacts") and check.get("interests"):
            selected = find_contact_for_interests(check["interests"][:10])
            if selected.get("status") == "resolved" and selected.get("matched"):
                suggestions.append(f"{alert['title']} → {selected['contact']['email']} (abone değil; öneri)")
    deferred = subscriptions.deferred() if subscriptions is not None else set()
    ordered = sorted(outbox, key=lambda email: recipient_rank(email, people or [], admin_email, deferred))
    served, cut = ordered[:MAX_MAILS_PER_RUN], ordered[MAX_MAILS_PER_RUN:]
    if subscriptions is not None:
        subscriptions.set_deferred(cut, served)
    queued = 0
    for recipient in served:
        items = outbox[recipient]
        extra = (extra_admin_lines or []) + [f"- {line}" for line in suggestions] if recipient == admin_email else []
        if not items and not extra:
            continue
        key = "audit:" + recipient + ":" + ",".join(sorted(f"{a['checkId']}@{a['fingerprint']}" for a in items))
        body = (
            ("Gece denetiminde önceki denetime göre **yeni ya da kötüleşen** bulgular:\n\n"
             + _alert_markdown(items[:MAX_TOP]) if items else "")
            + ("\n### Ek bilgiler\n" + "\n".join(extra) + "\n" if extra else "")
            + "\nAyrıntı için Nora'ya proje ve denetim adını yazarak sorabilirsin."
        )
        reminders.enqueue(run_at, (key + (":extra" if extra else ""))[:300], recipient,
                          f"Nora gece denetimi — {day} — {len(items)} bulgu", body[:20000])
        queued += 1
    return queued


async def run_audit_session(gas, registry, knowledge, reminders, *, sources: ProjectSourceStore | None = None,
                            checks: ReportCheckStore | None = None, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    sources = sources or ProjectSourceStore(registry.db_path)
    checks = checks or ReportCheckStore(registry.db_path)
    sync = await sync_from_registry(gas, registry, sources)
    total = {"ran": 0, "skipped": 0, "failed": 0, "anomalies": 0}
    alerts: list[dict] = []
    failures = 0
    enabled = {c["id"]: c for c in checks.list(only_enabled=True)}
    for check in enabled.values():
        for project in eligible_projects(check, sources):
            if total["ran"] + total["failed"] >= MAX_CALLS_PER_RUN or failures >= MAX_CONSECUTIVE_FAILURES:
                total["skipped"] += 1
                continue
            try:
                outcome = await run_check(gas, check, project, sources, knowledge)
            except Exception:
                total["failed"] += 1
                failures += 1
                continue
            failures = 0
            if outcome["status"] != "ok":
                total["skipped"] += 1
                continue
            total["ran"] += 1
            total["anomalies"] += int(outcome["anomaly"])
            if outcome["anomaly"] and outcome["delta"]["worsened"]:
                alerts.append(outcome)
    from nora.modules.administration.people_store import PeopleStore
    from nora.modules.knowledge.meeting_decisions import MeetingStore
    from nora.modules.notifications.subscriptions import SubscriptionStore

    overdue = [f"- Toplantı eylemi gecikti: {item['text']} (sorumlu: {item['owner']}, termin {item['due']})"
               for item in MeetingStore(registry.db_path).overdue()[:10]]
    mails = queue_notifications(alerts, enabled, reminders, now=now,
                                subscriptions=SubscriptionStore(registry.db_path),
                                people=PeopleStore(registry.db_path).list(), extra_admin_lines=overdue)
    return {"status": "completed", "sync": sync, **total, "alerts": len(alerts), "mailsQueued": mails,
            "aiCalls": 0, "estimatedTokens": 0}
