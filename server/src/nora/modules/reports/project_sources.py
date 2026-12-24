"""Proje × rol → Spreadsheet eşlemesi (SistemDafne `Projects` kayıt defteri deseni).

Kaynaklar iki yoldan gelir: tohum listesi (`scripts/seed_project_sources.py`, SistemDafne kodunda
geçen ID'ler) ve admin kayıt defterine "Proje kayıt defteri" birimiyle eklenmiş Projects sheet'i
(gece senkronu). GAS'ın açabildiği her ID admin kayıt defterine (salt okuma) işlenir; açamadıkları
`AgentPlans/ErisimBekleyenSSID.md` notuna yazılır (operatör kararı, 2026-12-21).
"""
import difflib
import re
import sqlite3
import time
import unicodedata
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH, PROJECT_ROOT

ROLE_COLUMNS = {
    "satinalmaSSID": "satinalma",
    "talepSSID": "talep",
    "kasaSSID": "kasa",
    "stokHareketSSID": "stokHareket",
    "puantajSSID": "puantaj",
    "izinSSID": "izin",
}
ROLE_LABELS = {
    "satinalma": "Satın alma (Data_Proc)",
    "talep": "Malzeme talep (Onay_listesi)",
    "kasa": "Kasa (Data_Cash)",
    "stokHareket": "Stok hareketi (db_stock_track)",
    "puantaj": "Puantaj (Mesai_Puantaj/IdariKadro)",
    "izin": "İzin (İzinler)",
    # Kök 04: dosyalar Nora'yla paylaşılınca açılan roller
    "finans": "Finans (DATA_FIN)",
    "sozlesme": "Sözleşme (contracts_db)",
    "butce": "Bütçe",
    "isg": "İSG aksiyon takip",
}
REGISTRY_UNIT = "Proje kayıt defteri"
ACCESS_NOTE_PATH = PROJECT_ROOT / "AgentPlans" / "ErisimBekleyenSSID.md"
SHEET_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{20,128}")
PROJECT_MATCH_RATIO = 0.8

_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_sources (
    project_name TEXT NOT NULL,
    role TEXT NOT NULL,
    spreadsheet_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Aktif',
    origin TEXT NOT NULL,
    accessible INTEGER NOT NULL DEFAULT 0,
    is_test INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    checked_at REAL NOT NULL,
    PRIMARY KEY (project_name, role, spreadsheet_id)
)
"""


def project_key(name: str) -> str:
    text = unicodedata.normalize("NFD", str(name or "").replace("ı", "i").replace("İ", "I"))
    return re.sub(r"[^A-Z0-9]", "", "".join(c for c in text if not unicodedata.combining(c)).upper())


def role_from_column(column: str) -> str:
    return ROLE_COLUMNS.get(column) or re.sub(r"SSID$", "", column, flags=re.IGNORECASE)


class ProjectSourceStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.executescript(_SCHEMA)

    def upsert(self, project: str, role: str, spreadsheet_id: str, *, origin: str,
               accessible: bool, is_test: bool = False, status: str = "Aktif", note: str = "") -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO project_sources (project_name, role, spreadsheet_id, status, origin,
                        accessible, is_test, note, checked_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (project_name, role, spreadsheet_id) DO UPDATE SET
                        status = excluded.status, accessible = excluded.accessible,
                        is_test = excluded.is_test,
                        -- Hâlâ kapalı kaynakta elle doğrulanmış not ("Doğrulandı…") otomatik notla ezilmez.
                        note = CASE WHEN excluded.accessible = 0
                                     AND project_sources.note LIKE 'Doğrulandı%'
                                     AND excluded.note NOT LIKE 'Doğrulandı%'
                                THEN project_sources.note ELSE excluded.note END,
                        checked_at = excluded.checked_at,
                        origin = CASE WHEN project_sources.origin = 'registry'
                            THEN 'registry' ELSE excluded.origin END
                    """,
                    (project.strip()[:120], role.strip()[:40], spreadsheet_id.strip(), status[:40],
                     origin, int(accessible), int(is_test), note[:300], time.time()),
                )

    def rows(self) -> list[dict]:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            return [
                {
                    "project": r["project_name"], "role": r["role"], "spreadsheetId": r["spreadsheet_id"],
                    "status": r["status"], "origin": r["origin"], "accessible": bool(r["accessible"]),
                    "isTest": bool(r["is_test"]), "note": r["note"], "checkedAt": r["checked_at"],
                }
                for r in connection.execute(
                    "SELECT * FROM project_sources ORDER BY project_name, role, is_test, spreadsheet_id"
                )
            ]

    def match_project(self, name: str) -> str | None:
        """Yazım farklarına dayanıklı proje adı eşleşmesi (örn. 'Libya Shahat' → 'LIBYA SAHAT')."""
        wanted = project_key(name)
        if not wanted:
            return None
        names = sorted({row["project"] for row in self.rows() if row["role"] != "registry"})
        scored = sorted(
            (
                (1.0 if project_key(n) == wanted else
                 0.9 if wanted in project_key(n) or project_key(n) in wanted else
                 difflib.SequenceMatcher(None, wanted, project_key(n)).ratio(), n)
                for n in names
            ),
            reverse=True,
        )
        if not scored or scored[0][0] < PROJECT_MATCH_RATIO:
            return None
        if len(scored) > 1 and scored[1][0] == scored[0][0] and scored[0][0] < 1.0:
            return None  # belirsiz: tahmin etme
        return scored[0][1]

    def resolve(self, project: str, role: str, *, include_test: bool = False) -> str | None:
        """Erişilebilir kaynağın ID'si; üretim kaynağı test kopyasından önce gelir."""
        name = self.match_project(project)
        if not name:
            return None
        candidates = [
            row for row in self.rows()
            if row["project"] == name and row["role"] == role and row["accessible"]
            and (include_test or not row["isTest"])
        ]
        candidates.sort(key=lambda row: (row["isTest"], row["origin"] != "registry"))
        return candidates[0]["spreadsheetId"] if candidates else None

    def projects(self, *, include_test: bool = False) -> list[dict]:
        out: dict[str, dict] = {}
        for row in self.rows():
            if (row["isTest"] and not include_test) or row["role"] == "registry":
                continue
            item = out.setdefault(row["project"], {"project": row["project"], "status": row["status"], "roles": {}})
            role = item["roles"].setdefault(row["role"], {"accessible": False})
            role["accessible"] = role["accessible"] or row["accessible"]
        return list(out.values())


async def verify_and_register(gas, registry, store: ProjectSourceStore, candidate: dict) -> bool:
    """Tek adayı GAS ile doğrular; açılabiliyorsa admin kayıt defterine işler."""
    sid = str(candidate["spreadsheetId"]).strip()
    project, role = candidate["project"], candidate["role"]
    is_test = bool(candidate.get("isTest"))
    accessible, note = False, ""
    if not SHEET_ID_PATTERN.fullmatch(sid):
        note = "geçersiz ID"
    elif registry.get_sheet(sid):
        accessible = True  # zaten kayıtlı: operatörün ad/birim bilgisine dokunma
    else:
        try:
            inspection = await gas.call("sheet_inspect_by_id", {"spreadsheetId": sid, "approvedSpreadsheetIds": [sid]})
            name = str((inspection or {}).get("spreadsheetName") or "").strip()
            if (inspection or {}).get("spreadsheetId") != sid or not name:
                raise ValueError("GAS beklenen metadata yanıtını döndürmedi")
            label = "Proje kayıt defteri" if role == "registry" else ROLE_LABELS.get(role, role)
            registry.register_sheet(
                sid,
                name,
                f"{project} · {label} kaynağı; SistemDafne proje eşlemesinden otomatik eklendi (salt okuma)"
                + (" — test kopyası" if is_test else ""),
                business_unit=REGISTRY_UNIT if role == "registry" else f"Proje/{role}",
                tabs=inspection.get("tabs") if isinstance(inspection.get("tabs"), list) else None,
            )
            accessible = True
        except Exception as error:  # erişim yok ya da GAS hatası: nota düşülür, diğer adaylar sürer
            # Yetkisiz openById'de Web App JSON yerine Google'ın HTML "erişim izniniz yok" sayfasını döndürür.
            note = ("GAS hesabının erişim izni yok" if "not valid JSON" in str(error) else str(error))[:200]
    store.upsert(project, role, sid, origin=candidate.get("origin", "seed"), accessible=accessible,
                 is_test=is_test, status=candidate.get("status") or "Aktif",
                 note=note or str(candidate.get("source") or ""))
    return accessible


async def sync_from_registry(gas, registry, store: ProjectSourceStore) -> dict:
    """Kayıtlı Projects kayıt defter(ler)ini okur, her SSID'yi doğrulayıp işler; erişim notunu yazar."""
    summary = {"registries": 0, "projects": 0, "candidates": 0, "accessible": 0, "inaccessible": 0, "errors": []}
    registries = [
        s for s in registry.list_sheets(limit=200)
        if str(s.get("businessUnit") or "").strip() == REGISTRY_UNIT
    ]
    for source in registries:
        try:
            result = await gas.call("projects_registry_read", {"spreadsheetId": source["spreadsheetId"]})
        except Exception as error:
            summary["errors"].append(f"{source.get('displayName', '')}: {str(error)[:160]}")
            continue
        summary["registries"] += 1
        for row in (result or {}).get("projects", []):
            project = str(row.get("projectName") or "").strip()
            if not project:
                continue
            summary["projects"] += 1
            for column, value in row.items():
                if not column.lower().endswith("ssid") or not str(value or "").strip():
                    continue
                summary["candidates"] += 1
                ok = await verify_and_register(gas, registry, store, {
                    "project": project, "role": role_from_column(column), "spreadsheetId": value,
                    "status": row.get("status") or "Aktif", "origin": "registry",
                    "source": f"Projects kayıt defteri · {column}",
                })
                summary["accessible" if ok else "inaccessible"] += 1
    try:
        summary["recheck"] = await recheck_inaccessible(gas, registry, store)
    except Exception as error:  # erişim denemesi senkronu düşürmez
        summary["errors"].append(f"recheck: {type(error).__name__}")
    write_access_note(store)
    return summary


async def recheck_inaccessible(gas, registry, store: ProjectSourceStore) -> dict:
    """Erişilemeyen proje kaynaklarını tek GAS çağrısıyla dener; açılanı kaydeder.

    21 Aralık'tan beri kayıt defteri erişilemediği için hiçbir aday yeniden denenmiyordu;
    bu adım kayıt defterinden bağımsızdır.
    """
    pending = [
        row for row in store.rows()
        if not row["accessible"] and SHEET_ID_PATTERN.fullmatch(row["spreadsheetId"])
    ]
    summary = {"checked": 0, "opened": 0, "stillClosed": 0}
    if not pending:
        return summary
    ids = sorted({row["spreadsheetId"] for row in pending})[:50]
    results = await gas.call("sheet_access_check", {"spreadsheetIds": ids})
    status = {item.get("spreadsheetId"): item for item in results or [] if isinstance(item, dict)}
    for row in pending:
        item = status.get(row["spreadsheetId"])
        if item is None:
            continue
        summary["checked"] += 1
        if item.get("accessible") and await verify_and_register(gas, registry, store, row):
            summary["opened"] += 1
            continue
        # "Doğrulandı…" notu upsert'te korunur (elle doğrulanmış açıklama).
        store.upsert(row["project"], row["role"], row["spreadsheetId"], origin=row["origin"],
                     accessible=False, is_test=row["isTest"], status=row["status"],
                     note=f"GAS erişim kontrolü: {item.get('errorKind') or 'erişilemedi'}")
        summary["stillClosed"] += 1
    return summary


def write_access_note(store: ProjectSourceStore, path: Path | None = None) -> int:
    """GAS'ın açamadığı kaynakları operatöre not olarak yazar; liste boşsa notu siler."""
    path = path or ACCESS_NOTE_PATH
    pending = [row for row in store.rows() if not row["accessible"]]
    if not pending:
        if path.exists():
            path.unlink()
        return 0
    lines = [
        "# Erişim bekleyen proje kaynakları",
        "",
        "Nora (GAS dağıtım hesabı) bu dosyaları açamadı. Erişim verip ID'yi admin panelinden "
        "(`/admin/sheets`) kaydet ya da Nora'ya ilet; sonraki gece senkronu yeniden dener.",
        f"Son güncelleme: {time.strftime('%Y-%m-%d %H:%M')}",
        "",
        "| Proje | Rol | Tür | Dosya | Kaynak / hata |",
        "|---|---|---|---|---|",
    ]
    for row in pending:
        sid = row["spreadsheetId"]
        lines.append(
            f"| {row['project']} | {ROLE_LABELS.get(row['role'], row['role'])} | "
            f"{'test kopyası' if row['isTest'] else 'üretim'} | "
            f"[{sid[:6]}…{sid[-4:]}](https://docs.google.com/spreadsheets/d/{sid}) | "
            f"{row['note'].replace('|', '/')} |"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(pending)
