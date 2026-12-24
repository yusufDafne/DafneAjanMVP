"""Kök planların admin uç noktaları (yalnızca admin cihazı): şema, paylaşılanlar, ilişkiler, kişiler,
bağlantılar, karar kartları, bilgi kaynakları, abonelikler, denetim izi / KVKK, AI kayıt saklama."""
import secrets

from fastapi import APIRouter, Body, Depends, HTTPException

from nora.api.dependencies import get_services, require_admin
from nora.api.services import AppServices
from nora.modules.administration.audit import AuditStore, export_user_data, forget_user_data
from nora.modules.administration.people_store import PeopleStore
from nora.modules.catalog.catalog import CatalogStore
from nora.modules.catalog.schema_hypotheses import HypothesisStore
from nora.modules.catalog.schema_store import SchemaStore
from nora.modules.conversations import mind_feed
from nora.modules.knowledge.kb_store import KnowledgeBaseStore
from nora.modules.knowledge.query_recipes import RecipeStore
from nora.modules.knowledge.meeting_decisions import MeetingStore
from nora.modules.monitoring.shared_files import SharedFileStore
from nora.modules.monitoring.source_onboarding import recent_runs
from nora.modules.notifications.subscriptions import SubscriptionStore
from nora.modules.planning.learning_loop import LearningLoop
from nora.modules.reports.relations import RelationStore
from nora.modules.reports.report_checks import ReportCheckStore
from nora.platform import gas_budget, log_retention, policy

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


def _db(services: AppServices):
    return services.agent.admin_registry.db_path


def _names(services: AppServices) -> dict[str, str]:
    return {s["spreadsheetId"]: s["displayName"] for s in services.agent.admin_registry.list_sheets(limit=500)}


def _fail(error: Exception):
    raise HTTPException(status_code=422, detail=str(error)) from error


# --- Kök 11: sistem şeması ---
@router.get("/schema")
async def schema_status(services: AppServices = Depends(get_services)):
    store = SchemaStore(_db(services))
    store.ensure_seed()
    latest = store.latest()
    nodes, _ = store.graph()
    names = _names(services)
    return {
        "latest": {k: v for k, v in (latest or {}).items() if k != "document"} or None,
        "versions": store.versions(),
        "bindings": [{**b, "sourceName": names.get(b["spreadsheetId"], b["spreadsheetId"]),
                      "nodeLabel": nodes.get(b["nodeId"], {}).get("label") if b["nodeId"] else "şema dışı"}
                     for b in store.bindings()],
        "nodes": sorted(({"id": n["id"], "label": n.get("label", n["id"])} for n in nodes.values()
                         if not n.get("isGroup")), key=lambda n: n["label"]),
        "hypotheses": HypothesisStore(_db(services)).list(),
    }


@router.post("/schema")
async def schema_upload(payload: dict = Body(...), services: AppServices = Depends(get_services)):
    store = SchemaStore(_db(services))
    try:
        result = store.save(payload.get("schema") or payload.get("json") or "", kind=payload.get("kind") or "system")
    except ValueError as error:
        _fail(error)
    registry = services.agent.admin_registry
    sources = [{**s, "tabs": (registry.cached_sheet_metadata(s["spreadsheetId"]) or {}).get("tabs", [])}
               for s in registry.list_sheets(limit=500)]
    result["bindingsSuggested"] = store.suggest_missing(sources)
    result["hypotheses"] = HypothesisStore(_db(services)).refresh(store)
    return result


@router.post("/schema/bindings")
async def schema_bind(payload: dict = Body(...), services: AppServices = Depends(get_services)):
    try:
        binding = SchemaStore(_db(services)).bind(str(payload.get("spreadsheetId") or ""), payload.get("nodeId") or None,
                                                  status=payload.get("status") or "approved")
    except ValueError as error:
        _fail(error)
    HypothesisStore(_db(services)).refresh(SchemaStore(_db(services)))
    return binding


# --- Kök 02: paylaşılanlar, tanıma, ilişkiler ---
@router.get("/shared-files")
async def shared_files(services: AppServices = Depends(get_services)):
    return {"files": SharedFileStore(_db(services)).list(), "onboarding": recent_runs(_db(services)),
            "gasBudget": gas_budget.usage(_db(services))}


@router.post("/shared-files/{file_id}/register")
async def register_shared(file_id: str, payload: dict = Body(default={}), services: AppServices = Depends(get_services)):
    store = SharedFileStore(_db(services))
    item = store.get(file_id)
    if not item:
        raise HTTPException(status_code=404, detail="Paylaşılan dosya listede yok")
    try:
        if item["kind"] == "doc":
            source = KnowledgeBaseStore(_db(services)).add_source(
                "doc", file_id, payload.get("title") or item["name"], domain=payload.get("domain") or "",
                trust=payload.get("trust") or "current")
            store.set_status(file_id, "registered")
            return {"knowledgeSource": source}
        services.agent.admin_registry.register_sheet(
            file_id, payload.get("displayName") or item["name"],
            payload.get("description") or f"Nora ile paylaşıldı ({item['ownerDomain'] or 'sahip alanı yok'}); admin kaydı",
            business_unit=payload.get("businessUnit") or None,
        )
    except ValueError as error:
        _fail(error)
    store.set_status(file_id, "registered")
    job = services.work_queue.enqueue("source_onboarding", {"spreadsheetId": file_id, "requestId": secrets.token_hex(8)},
                                      priority=3, max_attempts=2)
    return {"registered": True, "onboardingJobId": job.id}


@router.post("/shared-files/{file_id}/ignore")
async def ignore_shared(file_id: str, services: AppServices = Depends(get_services)):
    if not SharedFileStore(_db(services)).set_status(file_id, "ignored"):
        raise HTTPException(status_code=404, detail="Paylaşılan dosya listede yok")
    return {"ignored": True}


@router.get("/relations")
async def relations(services: AppServices = Depends(get_services)):
    store = RelationStore(_db(services))
    names = _names(services)
    rows = [{**r, "aName": names.get(r["a"], r["a"]), "bName": names.get(r["b"], r["b"])} for r in store.list(limit=200)]
    return {"relations": rows, "checks": store.checks()}


@router.post("/relations/checks/{check_id}")
async def decide_relation_check(check_id: str, payload: dict = Body(...), services: AppServices = Depends(get_services)):
    if not RelationStore(_db(services)).decide(check_id, bool(payload.get("approve"))):
        raise HTTPException(status_code=404, detail="Öneri bulunamadı")
    return {"ok": True}


# --- Kök 01: kişiler ---
@router.get("/people")
async def people(services: AppServices = Depends(get_services)):
    store = PeopleStore(_db(services))
    return {"people": store.list(), "audit": store.audit(30),
            "pilotEndMissing": policy.pilot_end_prerequisites(store.list(), log_retention.mode() == "on")}


@router.post("/people/nl")
async def people_natural_language(payload: dict = Body(...), services: AppServices = Depends(get_services)):
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="Metin gerekli")
    store = PeopleStore(_db(services))
    from nora.modules.administration.admin_access import ADMIN_IP
    admin = store.ensure_admin("Yusuf Akçakaya", str(ADMIN_IP))
    result = await services.agent.chat(
        "Kullanıcı ve yetki yönetimi (admin paneli): " + text[:4000], f"people-admin-{secrets.token_hex(4)}",
        memory_key=None, public_user=False, admin_user=True, user=admin,
    )
    return {"answer": result.get("answer"), "people": store.list()}


@router.post("/people/undo")
async def people_undo(payload: dict = Body(...), services: AppServices = Depends(get_services)):
    return PeopleStore(_db(services)).undo(str(payload.get("batchId") or ""))


# --- Kök 03: katalog ve bağlantılar ---
@router.get("/catalog/links")
async def catalog_links(services: AppServices = Depends(get_services)):
    return {"links": CatalogStore(_db(services)).links()}


@router.post("/catalog/links")
async def add_catalog_link(payload: dict = Body(...), services: AppServices = Depends(get_services)):
    try:
        return CatalogStore(_db(services)).add_link(
            str(payload.get("title") or ""), str(payload.get("url") or ""), payload.get("kind") or "other",
            str(payload.get("description") or ""), payload.get("prefillFields") or None)
    except ValueError as error:
        _fail(error)


@router.delete("/catalog/links/{link_id}")
async def delete_catalog_link(link_id: int, services: AppServices = Depends(get_services)):
    if not CatalogStore(_db(services)).delete_link(link_id):
        raise HTTPException(status_code=404, detail="Bağlantı yok")
    return {"deleted": True}


@router.get("/catalog/lineage/{spreadsheet_id}")
async def catalog_lineage(spreadsheet_id: str, services: AppServices = Depends(get_services)):
    return CatalogStore(_db(services)).lineage(spreadsheet_id, _names(services))


# --- Kök 09: karar kartları ---
@router.get("/cards")
async def cards(status: str | None = "OPEN", services: AppServices = Depends(get_services)):
    loop = LearningLoop(_db(services))
    return {"cards": loop.cards(status or None, limit=200), "summary": loop.summary()}


@router.post("/cards/{card_id}")
async def decide_card(card_id: str, payload: dict = Body(...), services: AppServices = Depends(get_services)):
    try:
        card = LearningLoop(_db(services)).decide(card_id, str(payload.get("decision") or ""))
    except ValueError as error:
        _fail(error)
    if card is None:
        raise HTTPException(status_code=404, detail="Kart yok")
    return card


# --- Kök 06: bilgi kaynakları ve toplantılar ---
@router.get("/kb/sources")
async def kb_sources(services: AppServices = Depends(get_services)):
    return {"sources": KnowledgeBaseStore(_db(services)).sources(), "meetings": MeetingStore(_db(services)).items(limit=50)}


@router.post("/kb/sources")
async def add_kb_source(payload: dict = Body(...), services: AppServices = Depends(get_services)):
    file_id = str(payload.get("fileId") or "")
    kind = payload.get("kind") or "doc"
    if kind == "sheet_tab" and not services.agent.admin_registry.get_sheet(file_id):
        raise HTTPException(status_code=422, detail="E-tablo kayıt defterinde olmalı (paylaşılmış ve kayıtlı)")
    try:
        return KnowledgeBaseStore(_db(services)).add_source(kind, file_id, str(payload.get("title") or file_id),
                                                            sheet_name=str(payload.get("sheetName") or ""),
                                                            trust=payload.get("trust"), domain=payload.get("domain") or "")
    except ValueError as error:
        _fail(error)


@router.post("/kb/sources/{source_id}/trust")
async def kb_trust(source_id: int, payload: dict = Body(...), services: AppServices = Depends(get_services)):
    try:
        return {"ok": KnowledgeBaseStore(_db(services)).set_trust(source_id, str(payload.get("trust") or ""))}
    except ValueError as error:
        _fail(error)


@router.delete("/kb/sources/{source_id}")
async def kb_remove(source_id: int, services: AppServices = Depends(get_services)):
    return {"removed": KnowledgeBaseStore(_db(services)).remove_source(source_id)}


# --- Kök 07: abonelikler (admin varsayılanları) ---
@router.get("/subscriptions")
async def subscriptions(services: AppServices = Depends(get_services)):
    return {"subscriptions": SubscriptionStore(_db(services)).list()}


@router.post("/subscriptions")
async def add_subscription(payload: dict = Body(...), services: AppServices = Depends(get_services)):
    check_id = str(payload.get("checkId") or "")
    if not ReportCheckStore(_db(services), seed=False).get(check_id):
        raise HTTPException(status_code=422, detail="Denetim bulunamadı")
    try:
        return SubscriptionStore(_db(services)).subscribe(str(payload.get("email") or ""), check_id,
                                                          project=str(payload.get("project") or ""),
                                                          cadence=payload.get("cadence") or "daily",
                                                          origin="admin_default")
    except ValueError as error:
        _fail(error)


@router.post("/subscriptions/stop")
async def stop_subscription(payload: dict = Body(...), services: AppServices = Depends(get_services)):
    return {"stopped": SubscriptionStore(_db(services)).unsubscribe(str(payload.get("email") or ""),
                                                                    payload.get("checkId") or None)}


# --- Kök 04: tutarlılık kapısı ---
@router.post("/report-checks/{check_id}/consistency")
async def check_consistency(check_id: str, payload: dict = Body(...), services: AppServices = Depends(get_services)):
    store = ReportCheckStore(_db(services), seed=False)
    if not store.get(check_id):
        raise HTTPException(status_code=404, detail="Denetim yok")
    return store.record_consistency(check_id, matches=bool(payload.get("matches")), note=str(payload.get("note") or ""),
                                    project=str(payload.get("project") or ""))


# --- Kök 10: denetim izi, KVKK, AI kayıt saklama ---
@router.get("/audit-events")
async def audit_events(user_id: int | None = None, services: AppServices = Depends(get_services)):
    return {"events": AuditStore(_db(services)).list(user_id=user_id, limit=200)}


@router.get("/kvkk/{user_id}/export")
async def kvkk_export(user_id: int, services: AppServices = Depends(get_services)):
    user = PeopleStore(_db(services)).get(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Kişi yok")
    return export_user_data(_db(services), user)


@router.post("/kvkk/{user_id}/forget")
async def kvkk_forget(user_id: int, payload: dict = Body(...), services: AppServices = Depends(get_services)):
    if payload.get("confirm") is not True:
        raise HTTPException(status_code=422, detail="Silme için confirm=true gerekli (geri alınamaz)")
    user = PeopleStore(_db(services)).get(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Kişi yok")
    return forget_user_data(_db(services), user)


@router.get("/ai-logs/retention")
async def ai_log_retention(services: AppServices = Depends(get_services)):
    return log_retention.apply_retention(_db(services), run_mode="dry-run") | {"configuredMode": log_retention.mode()}


@router.post("/ai-logs/keep")
async def ai_log_keep(payload: dict = Body(...), services: AppServices = Depends(get_services)):
    run_id = str(payload.get("runId") or "").strip()
    if not run_id:
        raise HTTPException(status_code=422, detail="runId gerekli")
    log_retention.keep_run(run_id, _db(services))
    return {"kept": run_id}


# --- Canlı bakış: Nora'nın zihni (iç diyalog + kullanıcı konuşmaları; maskeli) ---
@router.get("/mind")
async def mind(view: str = "thinking", runs: int = 12, services: AppServices = Depends(get_services)):
    if view == "conversations":
        return {"turns": mind_feed.conversation_turns(_db(services), limit=max(1, min(runs * 3, 60)))}
    return mind_feed.thinking_turns(_db(services), limit=max(1, min(runs * 2, 40)))


# --- Kök 12: sorgu tarifleri ---
@router.get("/recipes")
async def recipes(services: AppServices = Depends(get_services)):
    names = _names(services)
    return {"recipes": [{**r, "sourceName": names.get(r["spreadsheetId"], r["spreadsheetId"])}
                        for r in RecipeStore(_db(services)).list()]}
