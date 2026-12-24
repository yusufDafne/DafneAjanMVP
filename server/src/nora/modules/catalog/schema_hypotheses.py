"""Kök 11: şema kenarlarından çapraz kontrol hipotezleri.

Kural: "Dropdown" → sözlük üyeliği; "aktarım"/"düşer" → mutabakat; "Onaylanan … işlenir" → akış
tamamlanma; zamanlı mail düğümüne giden kenar → mevcut denetim eşlemesi; "Stok miktarı" → bakiye.
Hipotez Kök 02'nin key_overlap ölçümüyle doğrulanmadan öneri olmaz; şema kenarı veride görünmezse
`mismatch` (Kök 09 karar kartı) olur.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from nora.modules.catalog import fold
from nora.modules.catalog.schema_store import SchemaStore, edge_id
from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

# Mevcut denetimlerin şemadaki karşılığı (zamanlı mail düğümü → report_checks id).
MAIL_NODE_CHECKS = {
    "hatali_kasa_kodu_mail": "cash_code_mismatch",
    "fazla_alimlar_mail": "delivery_mismatch",
    "bekleyen_talepler_mail": "pending_material_requests",
}
STATUSES = ("waiting_source", "proposed", "measured", "mismatch", "review", "confirmed")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_hypotheses (
    id TEXT PRIMARY KEY,
    from_node TEXT NOT NULL,
    to_node TEXT NOT NULL,
    label TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    from_sources_json TEXT NOT NULL DEFAULT '[]',
    to_sources_json TEXT NOT NULL DEFAULT '[]',
    best_overlap REAL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    updated_at REAL NOT NULL
);
"""


def hypothesis_kind(edge: dict, nodes: dict) -> str:
    label = fold(edge.get("label") or "")
    if "dropdown" in label:
        return "dictionary_membership"
    if "aktarim" in label or "duser" in label:
        return "reconciliation"
    if "onaylanan" in label and "islenir" in label:
        return "flow_completion"
    if "stok miktari" in label:
        return "stock_balance"
    if edge["to"] in MAIL_NODE_CHECKS or edge["from"] in MAIL_NODE_CHECKS:
        return "existing_check"
    return "relation"


def _bound_sources(bindings: list[dict], nodes: dict, node_id: str) -> list[str]:
    """Düğüme ya da onun alt düğümlerine bağlı kayıtlı kaynaklar (grup kenarları alt düğümlere yayılır)."""
    family = {node_id} | {nid for nid, node in nodes.items() if node.get("parentId") == node_id}
    return sorted({b["spreadsheetId"] for b in bindings
                   if b["nodeId"] in family and b["status"] in ("approved", "suggested")})


class HypothesisStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    def refresh(self, schema: SchemaStore) -> dict:
        """Kenarlardan hipotez üretir; silinen kenarın hipotezi 'review' olur. Ölçüm durumunu korur."""
        nodes, edges = schema.graph()
        bindings = schema.bindings()
        current = {}
        for edge in edges:
            kind = hypothesis_kind(edge, nodes)
            if kind == "relation":
                continue
            current[edge_id(edge)] = (edge, kind)
        counts = {"created": 0, "updated": 0, "review": 0}
        with database_connection(self.db_path) as connection:
            existing = {row["id"]: row for row in connection.execute("SELECT * FROM schema_hypotheses")}
            for hid, (edge, kind) in current.items():
                from_sources = _bound_sources(bindings, nodes, edge["from"])
                to_sources = _bound_sources(bindings, nodes, edge["to"])
                ready = bool(from_sources and to_sources) or kind == "existing_check"
                detail = {"checkId": MAIL_NODE_CHECKS.get(edge["to"]) or MAIL_NODE_CHECKS.get(edge["from"])}
                row = existing.get(hid)
                if row is None:
                    status = "proposed" if ready else "waiting_source"
                    connection.execute(
                        "INSERT INTO schema_hypotheses (id, from_node, to_node, label, kind, status, from_sources_json,"
                        " to_sources_json, detail_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (hid, edge["from"], edge["to"], edge.get("label") or "", kind, status,
                         json.dumps(from_sources), json.dumps(to_sources), json.dumps(detail), time.time()),
                    )
                    counts["created"] += 1
                    continue
                status = row["status"]
                if status in ("waiting_source", "review") and ready:
                    status = "proposed"
                elif status == "proposed" and not ready:
                    status = "waiting_source"
                connection.execute(
                    "UPDATE schema_hypotheses SET status = ?, from_sources_json = ?, to_sources_json = ?,"
                    " updated_at = ? WHERE id = ?",
                    (status, json.dumps(from_sources), json.dumps(to_sources), time.time(), hid),
                )
                counts["updated"] += 1
            for hid in set(existing) - set(current):
                if existing[hid]["status"] != "review":
                    connection.execute(
                        "UPDATE schema_hypotheses SET status = 'review', updated_at = ? WHERE id = ?", (time.time(), hid)
                    )
                    counts["review"] += 1
        return counts

    def list(self, status: str | None = None) -> list[dict]:
        query, args = "SELECT * FROM schema_hypotheses", []
        if status:
            query, args = query + " WHERE status = ?", [status]
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY kind, from_node", args).fetchall()
        return [{
            "id": r["id"], "fromNode": r["from_node"], "toNode": r["to_node"], "label": r["label"],
            "kind": r["kind"], "status": r["status"], "fromSources": json.loads(r["from_sources_json"]),
            "toSources": json.loads(r["to_sources_json"]), "bestOverlap": r["best_overlap"],
            "detail": json.loads(r["detail_json"]), "updatedAt": r["updated_at"],
        } for r in rows]

    def record_measurement(self, hypothesis_id: str, best_overlap: float, *, threshold: float = 0.6) -> None:
        status = "measured" if best_overlap >= threshold else "mismatch"
        with database_connection(self.db_path) as connection:
            connection.execute(
                "UPDATE schema_hypotheses SET status = ?, best_overlap = ?, updated_at = ? WHERE id = ?",
                (status, round(best_overlap, 3), time.time(), hypothesis_id),
            )
