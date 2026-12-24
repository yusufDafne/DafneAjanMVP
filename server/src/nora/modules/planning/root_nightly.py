"""Kök planların gece adımları (run_nightly_maintenance içinden). Her adım ayrı korunur; biri düşerse diğerleri sürer.

Sıra: şema eşleme ve hipotezler (11) → paylaşılanlar (02) → GAS bütçesi → formül oranı/sekme türü (03) ve
ilişki ölçümü + öneri (02; bütçe %80 altındaysa) → onaylı ilişki denetimleri → katalog kenarları ve paylaşım
istek raporu (03) → bilgi tabanı ve toplantı kararları (06) → öğrenme döngüsü özeti (09) → AI kayıt saklama (10).
"""
import logging
import time

from nora.modules.catalog import fold
from nora.modules.catalog.catalog import CatalogStore
from nora.modules.catalog.schema_hypotheses import HypothesisStore
from nora.modules.catalog.schema_store import SchemaStore
from nora.modules.knowledge import query_recipes
from nora.modules.knowledge.kb_store import LEGACY_TAB, KnowledgeBaseStore, index_source
from nora.modules.knowledge.meeting_decisions import EXTRACT_INSTRUCTION, MeetingStore, parse_items, tab_date
from nora.modules.monitoring.shared_files import SharedFileStore
from nora.modules.monitoring.source_onboarding import matrix_tabs
from nora.modules.planning.learning_loop import REPORT_TABS, LearningLoop
from nora.modules.reports.relations import HELPER_TABS
from nora.modules.reports.relations import RelationStore, candidate_pairs, measure_pairs
from nora.platform import gas_budget, log_retention

LOGGER = logging.getLogger(__name__)
FORMULA_SOURCES_PER_NIGHT = 3
RELATION_CALLS_PER_NIGHT = 12
KB_SOURCES_PER_NIGHT = 10
MEETING_TABS_PER_NIGHT = 3
RECIPE_TABS_PER_NIGHT = 3
RECIPE_REVERIFY_PER_NIGHT = 8


def _sources_with_tabs(registry) -> list[dict]:
    return [{**sheet, "tabs": (registry.cached_sheet_metadata(sheet["spreadsheetId"]) or {}).get("tabs", [])}
            for sheet in registry.list_sheets(limit=500)]


def ensure_text_sources(kb: KnowledgeBaseStore, sources: list[dict]) -> int:
    """Kayıtlı e-tabloların Yönerge* (legacy) ve toplantı (tarih adlı) sekmeleri bilgi kaynağına eklenir."""
    known = {(s["fileId"], s["sheetName"]) for s in kb.sources(active_only=False)}
    added = 0
    for source in sources:
        meeting = "toplanti" in fold(source["displayName"])
        for tab in source["tabs"]:
            name = str(tab.get("name") or "") if isinstance(tab, dict) else ""
            if not name or (source["spreadsheetId"], name) in known:
                continue
            if LEGACY_TAB.match(name.strip()) or (meeting and tab_date(name)):
                kb.add_source("sheet_tab", source["spreadsheetId"], source["displayName"], sheet_name=name,
                              domain="toplanti" if meeting else "yonerge")
                added += 1
    return added


async def run_root_nightly(agent, gas) -> dict:
    registry = agent.admin_registry
    db_path = registry.db_path
    out: dict = {}
    sources = _sources_with_tabs(registry)
    names = {s["spreadsheetId"]: s["displayName"] for s in sources}

    async def step(key, coroutine_or_value):
        try:
            value = coroutine_or_value() if callable(coroutine_or_value) else coroutine_or_value
            if hasattr(value, "__await__"):
                value = await value
            out[key] = value
        except Exception as error:  # adım hatası gece bakımını durdurmaz
            LOGGER.exception("Root nightly step %s failed", key)
            out[key] = {"error": type(error).__name__}

    schema = SchemaStore(db_path)
    hypotheses = HypothesisStore(db_path)
    relations = RelationStore(db_path)
    catalog = CatalogStore(db_path)
    kb = KnowledgeBaseStore(db_path)

    await step("schemaSeeded", schema.ensure_seed)
    await step("schemaBindingsSuggested", lambda: schema.suggest_missing(sources))
    await step("hypotheses", lambda: hypotheses.refresh(schema))

    async def shared_files():
        result = await gas.call("drive_shared_files", {})
        sync = SharedFileStore(db_path).sync((result or {}).get("items") or [], set(names),
                                             {s["fileId"] for s in kb.sources() if s["kind"] == "doc"})
        return {"seen": sync["seen"], "new": len(sync["new"]), "newNames": [i["name"] for i in sync["new"][:5]],
                "missingRegistered": len(sync["missingRegistered"])}
    await step("sharedFiles", shared_files)

    budget = gas_budget.usage(db_path)
    out["gasBudget"] = budget
    if budget["ratio"] < gas_budget.HEAVY_JOB_RATIO:
        async def formula_ratios():
            measured = catalog.tab_kinds()
            last = {}
            for (sid, _), _info in measured.items():
                last[sid] = last.get(sid, 0) + 1
            todo = sorted(sources, key=lambda s: last.get(s["spreadsheetId"], 0))[:FORMULA_SOURCES_PER_NIGHT]
            updated = 0
            for source in todo:
                ratios = await gas.call("sheet_formula_ratio", {"spreadsheetId": source["spreadsheetId"]})
                updated += catalog.record_formula_ratios(source["spreadsheetId"], ratios or [],
                                                         matrix_tabs(source["tabs"]))
            return {"sources": len(todo), "tabs": updated}
        await step("tabKinds", formula_ratios)

        async def relation_discovery():
            bound = {b["spreadsheetId"] for b in schema.bindings() if b["nodeId"]}
            pairs = candidate_pairs(sources, hypotheses.list(), bound=bound)
            result = await measure_pairs(gas, relations, pairs, max_calls=RELATION_CALLS_PER_NIGHT,
                                         hypotheses=hypotheses)
            result["proposals"] = relations.propose_checks(names)
            return result
        await step("relations", relation_discovery)
    else:
        out["deferred"] = ["tabKinds", "relations"]
    await step("relationChecks", lambda: relations.run_approved(gas))

    def catalog_edges():
        nodes, edges = schema.graph()
        bound: dict[str, list[str]] = {}
        for binding in schema.bindings():
            if binding["nodeId"] and binding["status"] in ("approved", "suggested"):
                bound.setdefault(binding["nodeId"], []).append(binding["spreadsheetId"])
        schema_edges = [(a, b, edge.get("label")) for edge in edges
                        for a in bound.get(edge["from"], []) for b in bound.get(edge["to"], []) if a != b]
        counts = catalog.rebuild_edges(sources, relations.list(limit=1000), schema_edges)
        counts["unsharedImports"] = catalog.write_sharing_report(names)
        return counts
    await step("catalog", catalog_edges)

    async def knowledge():
        added = ensure_text_sources(kb, sources)
        modified = {(s["spreadsheetId"], str(t.get("name"))): t.get("modifiedAt")
                    for s in sources for t in s["tabs"] if isinstance(t, dict)}
        indexed = 0
        for source in kb.sources()[:KB_SOURCES_PER_NIGHT * 3]:
            if indexed >= KB_SOURCES_PER_NIGHT:
                break
            result = await index_source(gas, kb, source, tab_modified=modified.get((source["fileId"], source["sheetName"])))
            indexed += result["status"] == "indexed"
        return {"sourcesAdded": added, "indexed": indexed}
    await step("knowledgeBase", knowledge)

    async def meetings():
        store = MeetingStore(db_path)
        processed = 0
        contacts = _contact_names()
        for source in sources:
            if "toplanti" not in fold(source["displayName"]):
                continue
            tabs = store.unprocessed_tabs(source["spreadsheetId"], [str(t.get("name")) for t in source["tabs"]
                                                                    if isinstance(t, dict)])
            for tab in tabs[:MEETING_TABS_PER_NIGHT - processed]:
                rows = await gas.call("sheet_read_range", {"spreadsheetId": source["spreadsheetId"],
                                                           "sheetName": tab, "rangeA1": "A1:Z200"})
                values = rows.get("values") if isinstance(rows, dict) else rows
                text = "\n".join(" | ".join(str(c) for c in row if str(c).strip()) for row in values or [])
                extracted = agent.extract_meeting_items(text) if text.strip() else "[]"
                processed += 1
                if extracted is None:  # model hatası: sekme işlenmiş sayılmaz, sonraki gece yeniden denenir
                    continue
                store.record(source["spreadsheetId"], tab, parse_items(extracted, contacts))
        return {"tabs": processed, "overdue": len(store.overdue())}
    await step("meetings", meetings)

    if budget["ratio"] < gas_budget.HEAVY_JOB_RATIO:
        await step("queryRecipes", lambda: refresh_query_recipes(agent, gas, sources, catalog, db_path))

    await step("learning", lambda: LearningLoop(db_path).summary())
    await step("aiLogRetention", lambda: log_retention.apply_retention(db_path))
    out["finishedAt"] = time.time()
    return out


def recipe_candidates(sources: list[dict], catalog: CatalogStore, have: set) -> list[tuple[dict, dict]]:
    """Tarifi olmayan veri sekmeleri; rapor ekranı, içe aktarım kopyası ve yardımcı sekmeler hariç, büyük olan önce."""
    kinds = catalog.tab_kinds()
    registered = {source["spreadsheetId"] for source in sources}
    out = []
    for source in sources:
        for tab in source["tabs"]:
            if not isinstance(tab, dict) or (source["spreadsheetId"], tab.get("name")) in have:
                continue
            origin = (tab.get("importedFrom") or {}).get("sourceId")
            if origin in registered:  # asıl tablo paylaşılmışsa tarif asıl tabloya yazılır
                continue
            if tab.get("matrixLayout") or (tab.get("dataRows") or 0) < 20:
                continue
            folded = fold(tab["name"])
            if HELPER_TABS.search(folded.replace(" ", "")) or REPORT_TABS.search(folded):
                continue  # açılır liste, kod listesi ve rapor ekranlarına tarif yazılmaz
            if kinds.get((source["spreadsheetId"], tab["name"]), {}).get("kind") == "report_screen":
                continue
            out.append((source, tab))
    return sorted(out, key=lambda pair: -(pair[1].get("dataRows") or 0))


async def refresh_query_recipes(agent, gas, sources, catalog, db_path) -> dict:
    """Kök 12: yapısı değişen tarifleri bayatlatıp yeniden doğrular, tarifi olmayan birkaç sekme için üretir."""
    store = query_recipes.RecipeStore(db_path)
    loop = LearningLoop(db_path)
    stale = 0
    for source in sources:
        for tab in source["tabs"]:
            if isinstance(tab, dict) and tab.get("name"):
                _, fingerprint = query_recipes.tab_profile(db_path, source["spreadsheetId"], tab["name"])
                stale += store.mark_stale(source["spreadsheetId"], tab["name"], fingerprint)
    reverified = 0
    for recipe in store.list(status="stale")[:RECIPE_REVERIFY_PER_NIGHT]:
        columns, fingerprint = query_recipes.tab_profile(db_path, recipe["spreadsheetId"], recipe["sheetName"])
        try:  # güncel başlıklara ve kurallara (ör. para birimi kırılımı) karşı yeniden doğrula
            recipe = {**recipe, "args": query_recipes.validate_args(recipe["args"], [c["header"] for c in columns])}
        except ValueError as error:
            store.save(recipe["spreadsheetId"], recipe["sheetName"], recipe, status="failed", matched_rows=None,
                       failure=f"yapı değişti: {error}", fingerprint=fingerprint)
            continue
        await query_recipes.verify(gas, store, recipe["spreadsheetId"], recipe["sheetName"], recipe, fingerprint)
        reverified += 1
    generated = []
    for source, tab in recipe_candidates(sources, catalog, store.tabs_with_recipes())[:RECIPE_TABS_PER_NIGHT]:
        outcome = await query_recipes.generate_for_tab(agent, gas, store, source, tab, loop)
        generated.append({"tab": f"{source['displayName']}/{tab['name']}", **outcome})
    return {"staleMarked": stale, "reverified": reverified, "generated": generated,
            "verifiedTotal": len(store.list(status="verified"))}


def _contact_names() -> list[str]:
    try:
        from nora.modules.contacts.contact_store import list_internal_contacts
        return [c["displayName"] for c in list_internal_contacts() if c.get("displayName")]
    except Exception:
        return []


def summary_text(out: dict | None) -> str:
    """Gece bildirimi için kısa tablo (içerik yok)."""
    if not out:
        return ""
    def get(key, field, default="-"):
        value = out.get(key)
        return value.get(field, default) if isinstance(value, dict) else default
    learning = out.get("learning") if isinstance(out.get("learning"), dict) else {}
    auto = sum((learning.get("autoClosed") or {}).values()) if learning else 0
    budget = out.get("gasBudget") or {}
    lines = [
        "Kök planlar (gece):",
        f"- Paylaşılanlar: {get('sharedFiles', 'seen')} görüldü, yeni {get('sharedFiles', 'new')}"
        + (f" ({', '.join(out['sharedFiles'].get('newNames') or [])})"
           if isinstance(out.get("sharedFiles"), dict) and out["sharedFiles"].get("newNames") else ""),
        f"- GAS bütçesi (24 sa): %{round((budget.get('ratio') or 0) * 100)}"
        + (f" — ertelendi: {', '.join(out['deferred'])}" if out.get("deferred") else ""),
        f"- İlişki: ölçülen {get('relations', 'measured')}, anahtar {get('relations', 'keyRelations')}, "
        f"yeni öneri {get('relations', 'proposals')}",
        f"- Bilgi tabanı: indekslenen {get('knowledgeBase', 'indexed')}; toplantı sekmesi {get('meetings', 'tabs')}, "
        f"geciken eylem {get('meetings', 'overdue')}",
        f"- Sorgu tarifleri: doğrulanmış {get('queryRecipes', 'verifiedTotal')}, yeniden doğrulanan "
        f"{get('queryRecipes', 'reverified')}, bu gece üretilen sekme "
        f"{len(out['queryRecipes'].get('generated', [])) if isinstance(out.get('queryRecipes'), dict) else '-'}",
        f"- Öğrenme döngüsü: kendiliğinden kapanan olay {auto}, açık karar kartı {learning.get('openCards', '-')}",
        f"- AI kayıt saklama: {get('aiLogRetention', 'mode')} (7–30 gün meta: {get('aiLogRetention', 'aiStripped')},"
        f" >30 gün: {get('aiLogRetention', 'aiDeleted')})",
    ]
    return "\n".join(lines) + "\n\n"
