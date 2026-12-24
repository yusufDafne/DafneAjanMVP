"""Kök 02: paylaşılan dosya kaydedilince tek işte tanıma hattı (worker işi `source_onboarding`).

Adımlar: metadata + IMPORTRANGE → formül oranı ve sekme türü (Kök 03) → şema eşleme önerisi (Kök 11)
→ ilişki keşfi (en çok MAX_CALLS GAS çağrısı) → çapraz kontrol önerisi → hafıza notu ve "kaynak tanındı"
özeti. AI bağlam notu mevcut gece keşfiyle gelir (kaynak kirli işaretlenir). Hücre değeri saklanmaz.
"""
import json
import time
from pathlib import Path

from nora.modules.catalog.catalog import CatalogStore
from nora.modules.catalog.schema_hypotheses import HypothesisStore
from nora.modules.catalog.schema_store import SchemaStore
from nora.modules.monitoring.knowledge_notes import KnowledgeStore
from nora.modules.reports.relations import RelationStore, candidate_pairs, measure_pairs
from nora.platform import gas_budget
from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

MAX_CALLS = 8

_SCHEMA = """
CREATE TABLE IF NOT EXISTS source_onboarding_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spreadsheet_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


def recent_runs(db_path: Path | str = DATABASE_PATH, limit: int = 10) -> list[dict]:
    with database_connection(db_path) as connection:
        connection.executescript(_SCHEMA)
        rows = connection.execute(
            "SELECT * FROM source_onboarding_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [{"spreadsheetId": r["spreadsheet_id"], "displayName": r["display_name"],
             "summary": json.loads(r["summary_json"]), "createdAt": r["created_at"]} for r in rows]


def matrix_tabs(tabs: list[dict]) -> set[str]:
    return {tab["name"] for tab in tabs if isinstance(tab, dict) and tab.get("matrixLayout")}


async def onboard_source(gas, agent, spreadsheet_id: str) -> dict:
    registry = agent.admin_registry
    db_path = registry.db_path
    sheet = registry.get_sheet(spreadsheet_id)
    if not sheet:
        return {"status": "not_registered"}
    summary = {"steps": {}}
    refreshed = await agent._refresh_source_metadata(sheet, public_user=False)
    summary["steps"]["metadata"] = refreshed.get("metadataStatus")
    tabs = refreshed.get("tabs") or []
    summary["tabs"] = len(tabs)
    summary["importedTabs"] = sum(1 for tab in tabs if isinstance(tab, dict) and tab.get("importedFrom"))
    catalog = CatalogStore(db_path)
    try:
        ratios = await gas.call("sheet_formula_ratio", {"spreadsheetId": spreadsheet_id})
        summary["steps"]["tabKinds"] = catalog.record_formula_ratios(spreadsheet_id, ratios or [], matrix_tabs(tabs))
        summary["tabKinds"] = catalog.enrichment(spreadsheet_id).get("tabKinds", {})
    except Exception as error:  # formül oranı ölçülemezse tür "bilinmiyor" kalır
        summary["steps"]["tabKinds"] = f"error:{type(error).__name__}"
    schema = SchemaStore(db_path)
    schema.ensure_seed()
    schema.suggest_missing([{**sheet, "tabs": tabs}])
    binding = schema.binding(spreadsheet_id) or {}
    summary["schemaNode"] = schema.source_context(spreadsheet_id).get("schemaNode")
    hypotheses = HypothesisStore(db_path)
    hypotheses.refresh(schema)
    relations = RelationStore(db_path)
    if gas_budget.heavy_jobs_allowed(db_path):
        sources = [
            {**source, "tabs": (registry.cached_sheet_metadata(source["spreadsheetId"]) or {}).get("tabs", [])}
            for source in registry.list_sheets(limit=200)
        ]
        bound = {b["spreadsheetId"] for b in schema.bindings() if b["nodeId"]}
        pairs = [pair for pair in candidate_pairs(sources, hypotheses.list(), bound=bound)
                 if spreadsheet_id in (pair["a"], pair["b"])]
        summary["steps"]["relations"] = await measure_pairs(gas, relations, pairs, max_calls=MAX_CALLS,
                                                            hypotheses=hypotheses)
        names = {source["spreadsheetId"]: source["displayName"] for source in sources}
        summary["steps"]["proposals"] = relations.propose_checks(names)
        summary["relatedSources"] = relations.related_sources(spreadsheet_id, names)
    else:
        summary["steps"]["relations"] = "deferred:gas_budget"
    registry.mark_source_dirty(spreadsheet_id)  # AI bağlam notu gece keşfinde
    KnowledgeStore(db_path).add_note(
        "source", spreadsheet_id, "source_onboarding",
        {"schemaNode": summary.get("schemaNode"), "schemaBinding": binding.get("status"),
         "tabKinds": summary.get("tabKinds", {}), "relatedSources": summary.get("relatedSources", []),
         "importedTabs": summary["importedTabs"]},
        "nora-onboarding",
    )
    with database_connection(db_path) as connection:
        connection.executescript(_SCHEMA)
        connection.execute(
            "INSERT INTO source_onboarding_runs (spreadsheet_id, display_name, summary_json, created_at)"
            " VALUES (?, ?, ?, ?)",
            (spreadsheet_id, sheet["displayName"], json.dumps(summary, ensure_ascii=False, default=str), time.time()),
        )
    return {"status": "completed", **summary}
