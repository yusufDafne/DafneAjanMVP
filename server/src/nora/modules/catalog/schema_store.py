"""Kök 11: admin'in verdiği sistem şeması — sürümler, fark, kaynak ↔ düğüm eşlemesi, arama.

Şema yalnızca admin'in verdiği belgedir (sohbet ya da panel). Nora kurumsal sistemin kodundan,
belgelerinden ya da şema araçlarından şema çekmez (AGENT.md "Bağımsız çalışma ilkesi").
Şema sezgiseldir: eşleme admin onayı bekler; hipotezler ölçülmeden öneri olmaz.
"""
import hashlib
import json
import time
from pathlib import Path

from nora.modules.catalog import fold, tokens
from nora.platform.config import DATABASE_PATH, WORKSPACE_DIR
from nora.platform.database.connection import database_connection

SEED_PATH = WORKSPACE_DIR / "seeds" / "sistem_semasi.json"
SCHEMA_KINDS = ("system", "personnel")
MAX_SCHEMA_BYTES = 2_000_000
BINDING_STATUSES = ("suggested", "approved", "rejected", "review")

# İlk sezgisel eşleme (Kök 11 tablosu; admin onayı bekler). Anahtar: kaynak adının katlanmış hali.
INITIAL_BINDINGS = {
    "procurement data": "Satinalma_VT",
    "satin alma pog": "Satinalma_VT",
    "kasa lby shahat": "LibyaKasa",
    "db interimpayments": "Hakedisler",
    "db inventory": "Envanter_VT",
    "whouse stocks": "depo_hareketi",
    "malzeme talep onay ekrani vt": "Malzeme_Talep_Onay_VT",
    "malzeme talep pog": "Malzeme_Talep_Onay_VT",
    "puantaj ana veri": "node_mvs4qxl1_1",
    "db costcodes": "DB_cost_codes",
    "db companies": "Firma_VT",
    "db people": "peoples",
    "tdf database": None,
    "shahat kat bazli ilerleme": None,
    "icra toplantisi notlari": None,
}
# Ad benzerliği için küçük eş anlam tablosu (İngilizce dosya adları ↔ Türkçe düğüm etiketleri).
SYNONYMS = {
    "procurement": "satinalma", "purchase": "satinalma", "satin": "satinalma",
    "inventory": "envanter", "invent": "envanter", "stock": "stok", "stocks": "stok", "whouse": "depo",
    "cash": "kasa", "interimpayments": "hakedis", "interim": "hakedis", "hakedisler": "hakedis",
    "companies": "firma", "company": "firma", "costcodes": "cost", "people": "peoples",
    "finance": "finans", "hr": "personel",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS system_schemas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    received_at REAL NOT NULL,
    source TEXT NOT NULL,
    json_text TEXT NOT NULL,
    node_count INTEGER NOT NULL,
    edge_count INTEGER NOT NULL,
    diff_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_system_schemas_kind ON system_schemas (kind, id);
CREATE TABLE IF NOT EXISTS schema_bindings (
    spreadsheet_id TEXT PRIMARY KEY,
    node_id TEXT,
    status TEXT NOT NULL,
    basis TEXT NOT NULL,
    updated_at REAL NOT NULL
);
"""


def _canonical(document: dict) -> dict:
    nodes = sorted(
        ({key: node.get(key) for key in ("id", "label", "color", "parentId", "isGroup") if node.get(key) is not None}
         for node in document["nodes"]),
        key=lambda node: node["id"],
    )
    edges = sorted(
        ({key: edge.get(key) for key in ("from", "to", "label") if edge.get(key) is not None}
         for edge in document["edges"]),
        key=lambda edge: (edge["from"], edge["to"], edge.get("label") or ""),
    )
    return {"nodes": nodes, "edges": edges}


def parse_schema(raw) -> dict:
    """Geçersiz şemayı reddeder; yalnızca düğüm ve kenar alanlarını tutar (konum/boyut atılır)."""
    if isinstance(raw, (str, bytes)):
        if len(raw) > MAX_SCHEMA_BYTES:
            raise ValueError("Şema çok büyük")
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError(f"Şema JSON değil: {error.msg}") from error
    if not isinstance(raw, dict) or not isinstance(raw.get("nodes"), list) or not isinstance(raw.get("edges"), list):
        raise ValueError("Şema 'nodes' ve 'edges' listeleri içermeli")
    ids = set()
    for node in raw["nodes"]:
        if not isinstance(node, dict) or not str(node.get("id") or "").strip():
            raise ValueError("Her düğümün id alanı olmalı")
        ids.add(str(node["id"]))
    for edge in raw["edges"]:
        if not isinstance(edge, dict) or str(edge.get("from")) not in ids or str(edge.get("to")) not in ids:
            raise ValueError("Her kenarın from/to alanı var olan bir düğüme işaret etmeli")
    document = _canonical(raw)
    if raw.get("meta"):
        document["meta"] = raw["meta"]
    return document


def schema_diff(old: dict | None, new: dict) -> dict:
    if not old:
        return {"initial": True}
    old_nodes = {node["id"]: node for node in old["nodes"]}
    new_nodes = {node["id"]: node for node in new["nodes"]}
    edge_key = lambda edge: f"{edge['from']}→{edge['to']}:{edge.get('label') or ''}"  # noqa: E731
    old_edges = {edge_key(edge) for edge in old["edges"]}
    new_edges = {edge_key(edge) for edge in new["edges"]}
    return {
        "addedNodes": sorted(set(new_nodes) - set(old_nodes)),
        "removedNodes": sorted(set(old_nodes) - set(new_nodes)),
        "relabeledNodes": sorted(
            node_id for node_id in set(old_nodes) & set(new_nodes)
            if old_nodes[node_id].get("label") != new_nodes[node_id].get("label")
        ),
        "addedEdges": sorted(new_edges - old_edges),
        "removedEdges": sorted(old_edges - new_edges),
    }


def edge_id(edge: dict) -> str:
    return hashlib.sha256(f"{edge['from']}|{edge['to']}|{edge.get('label') or ''}".encode()).hexdigest()[:16]


class SchemaStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    # --- sürümler ---
    def save(self, raw, *, kind: str = "system", source: str = "admin") -> dict:
        if kind not in SCHEMA_KINDS:
            raise ValueError(f"Şema türü: {', '.join(SCHEMA_KINDS)}")
        document = parse_schema(raw)
        content_hash = hashlib.sha256(
            json.dumps({"nodes": document["nodes"], "edges": document["edges"]}, sort_keys=True).encode()
        ).hexdigest()
        previous = self.latest(kind)
        if previous and previous["contentHash"] == content_hash:
            return {"created": False, "version": previous["version"], "diff": {}}
        diff = schema_diff(previous["document"] if previous else None, document)
        with database_connection(self.db_path) as connection:
            cursor = connection.execute(
                "INSERT INTO system_schemas (kind, content_hash, received_at, source, json_text, node_count,"
                " edge_count, diff_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (kind, content_hash, time.time(), source[:40], json.dumps(document, ensure_ascii=False),
                 len(document["nodes"]), len(document["edges"]), json.dumps(diff, ensure_ascii=False)),
            )
            version = cursor.lastrowid
            if diff.get("removedNodes"):
                marks = ",".join("?" * len(diff["removedNodes"]))
                connection.execute(
                    f"UPDATE schema_bindings SET status = 'review', updated_at = ? WHERE node_id IN ({marks})",
                    (time.time(), *diff["removedNodes"]),
                )
        return {"created": True, "version": version, "diff": diff}

    def latest(self, kind: str = "system") -> dict | None:
        with database_connection(self.db_path) as connection:
            row = connection.execute(
                "SELECT * FROM system_schemas WHERE kind = ? ORDER BY id DESC LIMIT 1", (kind,)
            ).fetchone()
        if not row:
            return None
        return {
            "version": row["id"], "kind": row["kind"], "contentHash": row["content_hash"],
            "receivedAt": row["received_at"], "source": row["source"], "nodeCount": row["node_count"],
            "edgeCount": row["edge_count"], "diff": json.loads(row["diff_json"]),
            "document": json.loads(row["json_text"]),
        }

    def versions(self, kind: str = "system", limit: int = 10) -> list[dict]:
        with database_connection(self.db_path) as connection:
            rows = connection.execute(
                "SELECT id, received_at, source, node_count, edge_count, diff_json FROM system_schemas"
                " WHERE kind = ? ORDER BY id DESC LIMIT ?", (kind, limit),
            ).fetchall()
        return [{"version": r["id"], "receivedAt": r["received_at"], "source": r["source"],
                 "nodeCount": r["node_count"], "edgeCount": r["edge_count"],
                 "diff": json.loads(r["diff_json"])} for r in rows]

    def ensure_seed(self, path: Path = SEED_PATH) -> bool:
        """Depo boşsa admin'in sohbette verdiği tohum dosyasını yükler."""
        if self.latest() or not path.exists():
            return False
        self.save(path.read_text(encoding="utf-8"), source="admin-seed")
        return True

    # --- grafik ---
    def graph(self) -> tuple[dict, list[dict]]:
        latest = self.latest()
        if not latest:
            return {}, []
        nodes = {node["id"]: node for node in latest["document"]["nodes"]}
        return nodes, latest["document"]["edges"]

    @staticmethod
    def group_label(nodes: dict, node_id: str) -> str:
        parent = nodes.get(node_id, {}).get("parentId")
        return nodes.get(parent, {}).get("label", "") if parent else ""

    def neighbors(self, node_id: str, limit: int = 12) -> list[str]:
        nodes, edges = self.graph()
        lines = []
        for edge in edges:
            if edge["from"] == node_id:
                lines.append(f"→ {nodes.get(edge['to'], {}).get('label', edge['to'])} ({edge.get('label') or 'ilişki'})")
            elif edge["to"] == node_id:
                lines.append(f"← {nodes.get(edge['from'], {}).get('label', edge['from'])} ({edge.get('label') or 'ilişki'})")
        return lines[:limit]

    def lookup(self, term: str, limit: int = 5) -> dict:
        nodes, edges = self.graph()
        if not nodes:
            return {"error": "Sistem şeması henüz verilmedi; admin panelden ya da sohbetten verebilir."}
        wanted = {SYNONYMS.get(token, token) for token in tokens(term)}
        if not wanted:
            return {"error": "Aranacak terim gerekli"}
        scored = []
        for node in nodes.values():
            have = {SYNONYMS.get(token, token) for token in tokens(f"{node.get('label', '')} {node['id']}")}
            score = len(wanted & have)
            if score:
                scored.append((score, node))
        scored.sort(key=lambda item: (-item[0], item[1].get("label", "")))
        bindings = self.bindings()
        matches = []
        for _, node in scored[:limit]:
            matches.append({
                "node": node.get("label", node["id"]),
                "group": self.group_label(nodes, node["id"]),
                "colorHint": node.get("color"),
                "edges": self.neighbors(node["id"]),
                "registeredSources": [b["spreadsheetId"] for b in bindings if b["nodeId"] == node["id"]
                                      and b["status"] in ("approved", "suggested")],
            })
        return {"basis": "sistem şeması (admin'in verdiği sezgisel referans; 'şemaya göre' diye belirt)",
                "matches": matches}

    # --- eşleme ---
    def bindings(self) -> list[dict]:
        with database_connection(self.db_path) as connection:
            rows = connection.execute("SELECT * FROM schema_bindings ORDER BY spreadsheet_id").fetchall()
        return [{"spreadsheetId": r["spreadsheet_id"], "nodeId": r["node_id"], "status": r["status"],
                 "basis": r["basis"], "updatedAt": r["updated_at"]} for r in rows]

    def binding(self, spreadsheet_id: str) -> dict | None:
        return next((b for b in self.bindings() if b["spreadsheetId"] == spreadsheet_id), None)

    def bind(self, spreadsheet_id: str, node_id: str | None, *, status: str = "approved", basis: str = "admin") -> dict:
        if status not in BINDING_STATUSES:
            raise ValueError(f"Eşleme durumu: {', '.join(BINDING_STATUSES)}")
        nodes, _ = self.graph()
        if node_id is not None and node_id not in nodes:
            raise ValueError(f"Şemada böyle bir düğüm yok: {node_id}")
        with database_connection(self.db_path) as connection:
            connection.execute(
                "INSERT INTO schema_bindings (spreadsheet_id, node_id, status, basis, updated_at) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT (spreadsheet_id) DO UPDATE SET node_id = excluded.node_id, status = excluded.status,"
                " basis = excluded.basis, updated_at = excluded.updated_at",
                (spreadsheet_id, node_id, status, basis[:200], time.time()),
            )
        return self.binding(spreadsheet_id)

    def suggest(self, name: str, tab_names: list[str] | None = None) -> tuple[str | None, str]:
        key = fold(name)
        if key in INITIAL_BINDINGS:
            return INITIAL_BINDINGS[key], "ilk sezgisel eşleme (Kök 11)"
        nodes, _ = self.graph()
        wanted = {SYNONYMS.get(token, token) for token in tokens(" ".join([name, *(tab_names or [])]))}
        best, best_score = None, 0
        for node in nodes.values():
            if node.get("isGroup"):
                continue
            have = {SYNONYMS.get(token, token) for token in tokens(f"{node.get('label', '')} {node['id']}")}
            score = len(wanted & have)
            if score > best_score:
                best, best_score = node["id"], score
        return (best, "ad/sekme benzerliği") if best_score >= 2 else (None, "şema dışı (eşleşme yok)")

    def suggest_missing(self, sources: list[dict]) -> int:
        """Eşlemesi olmayan kayıtlı kaynaklara öneri yazar; admin onayı bekler."""
        known = {b["spreadsheetId"] for b in self.bindings()}
        added = 0
        for source in sources:
            if source["spreadsheetId"] in known:
                continue
            tab_names = [tab.get("name", "") for tab in source.get("tabs") or [] if isinstance(tab, dict)]
            node_id, basis = self.suggest(source.get("displayName", ""), tab_names)
            self.bind(source["spreadsheetId"], node_id, status="suggested", basis=basis)
            added += 1
        return added

    def source_context(self, spreadsheet_id: str) -> dict:
        """find_registered_sources zenginleştirmesi: schemaNode ve schemaNeighbors."""
        binding = self.binding(spreadsheet_id)
        if not binding or binding["status"] == "rejected":
            return {}
        if binding["nodeId"] is None:
            return {"schemaNode": "şema dışı kaynak"}
        nodes, _ = self.graph()
        node = nodes.get(binding["nodeId"])
        if not node:
            return {}
        group = self.group_label(nodes, node["id"])
        suffix = "" if binding["status"] == "approved" else " (eşleme önerisi; admin onayı bekliyor)"
        return {
            "schemaNode": f"{node.get('label', node['id'])}{' — ' + group if group else ''}{suffix}",
            "schemaNeighbors": self.neighbors(node["id"], limit=8),
        }
