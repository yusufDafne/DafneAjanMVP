"""Kök 03: yalnızca paylaşılan kaynaklardan kurulan veri kataloğu ve soy ağacı.

Kenar türleri: imports (IMPORTRANGE tespiti), shares_key (Kök 02 ilişkisi), same_entity (aynı şablon:
başlık kümesi benzerliği ≥%90), schema (admin'in verdiği sistem şeması, Kök 11). Sekme türü gözlemle
çıkarılır: formül oranı (GAS, değer dönmez) + satır büyümesi (ardışık gözlem) + matrixLayout.
Katalog kurumsal sistemin kodundan ya da belgelerinden içe aktarılmaz.
"""
import json
import re
import time
from pathlib import Path

from nora.modules.catalog import fold
from nora.platform.config import DATABASE_PATH, PROJECT_ROOT
from nora.platform.database.connection import database_connection

TAB_KINDS = ("data", "report_screen", "matrix", "unknown")
SAME_ENTITY_JACCARD = 0.9
REPORT_FORMULA_RATIO = 0.5
DATA_FORMULA_RATIO = 0.3
SHARING_REPORT_PATH = PROJECT_ROOT / "AgentPlans" / "ErisimOnerileri.md"
LINK_KINDS = ("form", "screen", "doc", "other")
URL_PATTERN = re.compile(r"^https://[A-Za-z0-9.-]+(/[^\s]*)?$")
TAB_KIND_LABELS = {"data": "veri sekmesi", "report_screen": "rapor ekranı", "matrix": "tarih matrisi",
                   "unknown": "bilinmiyor"}

# 2026-12-23 operatör talebiyle bir kez yapılan salt okunur keşfin tek çıktısı (Kök 03 tablosu).
STATIC_SHARING_REQUESTS = [
    ("İzin Takip Merkez / İzin Takip Libya Shahat", "sistem@", "`planned_leaves` gerçek kaynakla; \"kim izinde\" soruları"),
    ("Kısmi Yayın (`Kurlar`, `Stoklar`)", "sistem@", "Kur ve tarihle açık para birimi çevirisi"),
    ("Birim Fiyat", "sistem@", "Poz ve birim fiyat soruları"),
    ("Satın Alma / Depo / Malzeme Talep Isparta, Libya test kopyaları, Projects", "sistem@",
     "`ErisimBekleyenSSID.md`'deki 6 dosya; Isparta denetimleri"),
    ("DB_CONTRACTS", "dafnepmc@ (operatör)", "Sözleşme ↔ hakediş ↔ ödeme bakiyesi (Kök 04 `cari_balance`)"),
    ("Shahat Hastane Bütçe ve İş Planlaması_PMC", "dafnepmc@ (operatör)", "Bütçe ↔ gerçekleşen (Kök 04 `budget_vs_actual`)"),
    ("GENEL PUANTAJ BİLGİLENDİRME, HR TEST", "dafnepmc@ (operatör)", "Personel özeti"),
    ("Finance (DATA_FIN), LIVE COST, Direkt Giderler, Bütçe–Gerçekleşen Mukayese", "bilinmiyor",
     "Kasa ↔ finans mutabakatı (Kök 04 `kasa_finans_reconcile`), gider bütçesi"),
    ("HR (üretim), STAFF_GENERAL, İlerleme raporu, BiletVizeTakip, AktiviteEksikleri", "bilinmiyor",
     "Personel künyesi, saha ilerlemesi, bilet ve vize, puantaj aktivite eksikleri"),
    ("İSG NCR-CVHR Aksiyon Takip, İSG Evrakları, Öğrenilmiş Dersler", "bilinmiyor",
     "Kök 04 `isg_overdue_actions`, Kök 06 bilgi tabanı"),
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_tab_kinds (
    spreadsheet_id TEXT NOT NULL,
    sheet_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    formula_ratio REAL,
    rows INTEGER,
    previous_rows INTEGER,
    basis TEXT NOT NULL,
    observations INTEGER NOT NULL DEFAULT 1,
    updated_at REAL NOT NULL,
    PRIMARY KEY (spreadsheet_id, sheet_name)
);
CREATE TABLE IF NOT EXISTS catalog_edges (
    from_source TEXT NOT NULL,
    from_tab TEXT NOT NULL DEFAULT '',
    to_source TEXT NOT NULL,
    to_tab TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL,
    PRIMARY KEY (from_source, from_tab, to_source, to_tab, kind)
);
CREATE TABLE IF NOT EXISTS catalog_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    kind TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    prefill_fields_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
"""


REPORT_MAX_ROWS = 500  # büyüme ölçülmeden yalnızca küçük, formüllü sekme rapor ekranı sayılır


def infer_tab_kind(formula_ratio: float | None, rows: int | None, previous_rows: int | None,
                   matrix_layout: bool = False) -> tuple[str, str]:
    """Formülle beslenen büyük veri sekmeleri (ör. Data_Cash, formül oranı %99) rapor ekranı sanılmaz (2026-12-24)."""
    if matrix_layout:
        return "matrix", "matrixLayout (tarih başlıkları yatay)"
    if formula_ratio is None:
        return "unknown", "formül oranı ölçülmedi"
    growth = None if previous_rows is None or rows is None else rows - previous_rows
    if growth is not None and growth > 0:
        return "data", f"satırlar artıyor (+{growth}), formül oranı %{round(formula_ratio * 100)}"
    if formula_ratio >= REPORT_FORMULA_RATIO and (growth is not None or (rows or 0) < REPORT_MAX_ROWS):
        return "report_screen", f"formül oranı %{round(formula_ratio * 100)}" + (
            ", satır büyümesi yok" if growth is not None else f", küçük sekme ({rows} satır)")
    if growth is None:
        return "unknown", "büyüme henüz ölçülmedi"
    return "unknown", "belirsiz (az gözlem ya da karışık sekme)"


def _jaccard(left: set, right: set) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


class CatalogStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    # --- sekme türü ---
    def record_formula_ratios(self, spreadsheet_id: str, items: list[dict], matrix_tabs: set[str]) -> int:
        updated = 0
        with database_connection(self.db_path) as connection:
            for item in items:
                name = str(item.get("sheetName") or "")
                if not name:
                    continue
                previous = connection.execute(
                    "SELECT rows, observations FROM catalog_tab_kinds WHERE spreadsheet_id = ? AND sheet_name = ?",
                    (spreadsheet_id, name),
                ).fetchone()
                previous_rows = previous["rows"] if previous else None
                kind, basis = infer_tab_kind(item.get("ratio"), item.get("rows"), previous_rows, name in matrix_tabs)
                connection.execute(
                    "INSERT INTO catalog_tab_kinds (spreadsheet_id, sheet_name, kind, formula_ratio, rows,"
                    " previous_rows, basis, observations, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)"
                    " ON CONFLICT (spreadsheet_id, sheet_name) DO UPDATE SET kind = excluded.kind,"
                    " formula_ratio = excluded.formula_ratio, rows = excluded.rows,"
                    " previous_rows = excluded.previous_rows, basis = excluded.basis,"
                    " observations = catalog_tab_kinds.observations + 1, updated_at = excluded.updated_at",
                    (spreadsheet_id, name, kind, item.get("ratio"), item.get("rows"), previous_rows, basis, time.time()),
                )
                updated += 1
        return updated

    def tab_kinds(self, spreadsheet_id: str | None = None) -> dict:
        query, args = "SELECT * FROM catalog_tab_kinds", []
        if spreadsheet_id:
            query, args = query + " WHERE spreadsheet_id = ?", [spreadsheet_id]
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query, args).fetchall()
        return {(r["spreadsheet_id"], r["sheet_name"]): {"kind": r["kind"], "basis": r["basis"],
                                                         "formulaRatio": r["formula_ratio"]} for r in rows}

    def tab_kind(self, spreadsheet_id: str, sheet_name: str) -> str:
        return self.tab_kinds(spreadsheet_id).get((spreadsheet_id, sheet_name), {}).get("kind", "unknown")

    # --- kenarlar ---
    def rebuild_edges(self, sources: list[dict], relations: list[dict], schema_edges: list[tuple]) -> dict:
        """Kayıt defteri, ilişkiler ve şema eşlemesinden kenarları yeniden kurar."""
        edges = []
        header_sets = []
        for source in sources:
            sid = source["spreadsheetId"]
            for tab in source.get("tabs") or []:
                if not isinstance(tab, dict):
                    continue
                imported = tab.get("importedFrom") or {}
                if imported.get("sourceId"):
                    edges.append((imported["sourceId"], str(imported.get("range") or ""), sid, tab["name"],
                                  "imports", "IMPORTRANGE" + (" (filtreli)" if imported.get("filtered") else "")))
                headers = {fold(h) for h in tab.get("headers") or [] if fold(str(h))}
                if len(headers) >= 4 and tab.get("dataRows"):
                    header_sets.append((sid, tab["name"], headers))
        for i, (a, a_tab, a_headers) in enumerate(header_sets):
            for b, b_tab, b_headers in header_sets[i + 1:]:
                if a != b and _jaccard(a_headers, b_headers) >= SAME_ENTITY_JACCARD:
                    edges.append((a, a_tab, b, b_tab, "same_entity", "aynı şablon (başlık kümesi ≥%90)"))
        for relation in relations:
            if relation["kind"] == "key":
                edges.append((relation["a"], relation["aTab"], relation["b"], relation["bTab"], "shares_key",
                              f"{relation['aCol']} ↔ {relation['bCol']} "
                              f"%{round(max(relation['overlapA'] or 0, relation['overlapB'] or 0) * 100)}"))
        for from_source, to_source, label in schema_edges:
            edges.append((from_source, "", to_source, "", "schema", label or "şema ilişkisi"))
        with database_connection(self.db_path) as connection:
            connection.execute("DELETE FROM catalog_edges")
            connection.executemany(
                "INSERT OR REPLACE INTO catalog_edges (from_source, from_tab, to_source, to_tab, kind, detail,"
                " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(*edge, time.time()) for edge in edges],
            )
        counts = {}
        for edge in edges:
            counts[edge[4]] = counts.get(edge[4], 0) + 1
        return counts

    def edges(self, spreadsheet_id: str | None = None) -> list[dict]:
        query, args = "SELECT * FROM catalog_edges", []
        if spreadsheet_id:
            query, args = query + " WHERE from_source = ? OR to_source = ?", [spreadsheet_id, spreadsheet_id]
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY kind", args).fetchall()
        return [{"from": r["from_source"], "fromTab": r["from_tab"], "to": r["to_source"], "toTab": r["to_tab"],
                 "kind": r["kind"], "detail": r["detail"]} for r in rows]

    def lineage(self, spreadsheet_id: str, names: dict[str, str]) -> dict:
        name = lambda sid: names.get(sid) or f"paylaşılmamış/kayıtsız kaynak ({sid[:8]}…)"  # noqa: E731
        upstream, downstream, related, unshared = [], [], [], []
        for edge in self.edges(spreadsheet_id):
            if edge["kind"] in ("imports", "schema") and edge["to"] == spreadsheet_id:
                upstream.append(f"{name(edge['from'])}{' ' + edge['fromTab'] if edge['fromTab'] else ''} → "
                                f"{edge['toTab'] or 'kaynak'} ({edge['detail']})")
                if edge["from"] not in names:
                    unshared.append(edge["from"])
            elif edge["kind"] in ("imports", "schema"):
                downstream.append(f"{edge['fromTab'] or 'kaynak'} → {name(edge['to'])} {edge['toTab']} ({edge['detail']})")
            else:
                other = edge["to"] if edge["from"] == spreadsheet_id else edge["from"]
                related.append(f"{name(other)}: {edge['kind']} — {edge['detail']}")
        kinds = {sheet: info["kind"] for (_, sheet), info in self.tab_kinds(spreadsheet_id).items()}
        return {"source": names.get(spreadsheet_id, spreadsheet_id), "upstream": upstream[:15],
                "downstream": downstream[:15], "related": related[:15],
                "unsharedLinks": len(set(unshared)),
                "tabKinds": {tab: TAB_KIND_LABELS[kind] for tab, kind in kinds.items()}}

    def enrichment(self, spreadsheet_id: str) -> dict:
        kinds = {sheet: TAB_KIND_LABELS[info["kind"]] for (_, sheet), info in self.tab_kinds(spreadsheet_id).items()
                 if info["kind"] != "unknown"}
        return {"tabKinds": kinds} if kinds else {}

    # --- bağlantılar (admin girer; Kök 07 action_link şablonu) ---
    def add_link(self, title: str, url: str, kind: str = "other", description: str = "",
                 prefill_fields: dict | None = None) -> dict:
        if not str(title).strip():
            raise ValueError("Bağlantı başlığı gerekli")
        if not URL_PATTERN.match(str(url).strip()):
            raise ValueError("Bağlantı https:// ile başlayan tam adres olmalı")
        if kind not in LINK_KINDS:
            raise ValueError(f"Bağlantı türü: {', '.join(LINK_KINDS)}")
        fields = prefill_fields or {}
        if not isinstance(fields, dict) or not all(re.fullmatch(r"entry\.\d{3,15}", str(k)) for k in fields.values()):
            raise ValueError("Ön doldurma alanları {ad: 'entry.N'} biçiminde olmalı (yalnızca Google Forms)")
        with database_connection(self.db_path) as connection:
            cursor = connection.execute(
                "INSERT INTO catalog_links (title, url, kind, description, prefill_fields_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (title.strip()[:200], url.strip()[:1000], kind, description.strip()[:500],
                 json.dumps(fields, ensure_ascii=False), time.time()),
            )
        return self.link(cursor.lastrowid)

    def links(self) -> list[dict]:
        with database_connection(self.db_path) as connection:
            rows = connection.execute("SELECT * FROM catalog_links ORDER BY title").fetchall()
        return [{"id": r["id"], "title": r["title"], "url": r["url"], "kind": r["kind"],
                 "description": r["description"], "prefillFields": json.loads(r["prefill_fields_json"])}
                for r in rows]

    def link(self, link_id: int) -> dict | None:
        return next((item for item in self.links() if item["id"] == int(link_id)), None)

    def delete_link(self, link_id: int) -> bool:
        with database_connection(self.db_path) as connection:
            return connection.execute("DELETE FROM catalog_links WHERE id = ?", (int(link_id),)).rowcount > 0

    def find_links(self, query: str, limit: int = 5) -> list[dict]:
        wanted = set(fold(query).split())
        scored = []
        for item in self.links():
            have = set(fold(f"{item['title']} {item['description']}").split())
            if wanted & have:
                scored.append((len(wanted & have), item))
        return [item for _, item in sorted(scored, key=lambda pair: -pair[0])[:limit]]

    # --- paylaşım istek raporu ---
    def write_sharing_report(self, names: dict[str, str], path: Path = SHARING_REPORT_PATH) -> int:
        unshared = {}
        for edge in self.edges():
            if edge["kind"] == "imports" and edge["from"] not in names:
                unshared.setdefault(edge["from"], set()).add(f"{names.get(edge['to'], edge['to'])}/{edge['toTab']}")
        lines = [
            "# Paylaşım istek raporu (Kök 03)",
            "",
            f"Güncelleme: {time.strftime('%Y-%m-%d %H:%M')} · Nora gece akışında üretir. Paylaşım Nora'nın GAS "
            "hesabına görüntüleyici olarak yapılır; paylaşılınca Kök 02 akışı dosyayı \"Yeni paylaşılanlar\"a alır.",
            "",
            "## Kayıtlı sekmelerin içe aktardığı ama Nora'yla paylaşılmamış dosyalar",
            "| Kaynak kimliği | İçe aktaran sekmeler | Paylaşılırsa |",
            "|---|---|---|",
        ]
        for source_id, users in sorted(unshared.items()):
            lines.append(f"| `{source_id}` | {', '.join(sorted(users))[:300]} | Kopya yerine asıl tablo sorgulanır; "
                         "soy ağacı tamamlanır |")
        if not unshared:
            lines.append("| — | — | — |")
        lines += ["", "## 2026-12-23 salt okunur keşfinden kalan istekler", "| Kaynak | Sahip | Paylaşılırsa |",
                  "|---|---|---|"]
        lines += [f"| {name} | {owner} | {benefit} |" for name, owner, benefit in STATIC_SHARING_REQUESTS]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return len(unshared)
