"""Denetim kataloğu: SistemDafne MailServisi raporlarından türetilmiş, VERİ olarak saklanan denetimler.

Bir denetim = GAS action + parametre şablonu + kural. Yeni denetim kod değil satır eklemektir
(admin `/admin/report-checks`, ya da model `report_check_propose` ile kapalı taslak).
Şablonda `{role:<rol>}` proje kaynağının ID'sine, `{project}` proje adına çözülür.
Hesabı GAS yapar; burada yalnızca kural uygulanır ve bulgu parmak izi çıkarılır. AI yok.
"""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from nora.platform.config import DATABASE_PATH

ALLOWED_ACTIONS = {"sheet_table_query", "sheet_table_match", "sheet_table_balance", "sheet_matrix_summary"}
RULE_TYPES = {"count_gt", "gap_days_gte", "info"}
MAX_KEYS = 50
MAX_TOP = 20
ROLE_PATTERN = re.compile(r"^\{role:([A-Za-z]+)\}$")
EXCLUDE_POG = ["PROJE ORTAK GİDERLERİ"]  # MailServisi: kasası, stoğu ve ayrı mesai kaynağı yok

_SCHEMA = """
CREATE TABLE IF NOT EXISTS report_checks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    action TEXT NOT NULL,
    params_json TEXT NOT NULL,
    rule_json TEXT NOT NULL,
    interests_json TEXT NOT NULL DEFAULT '[]',
    exclude_projects_json TEXT NOT NULL DEFAULT '[]',
    severity TEXT NOT NULL DEFAULT 'medium',
    enabled INTEGER NOT NULL DEFAULT 1,
    notify_contacts INTEGER NOT NULL DEFAULT 0,
    origin TEXT NOT NULL CHECK (origin IN ('seed','admin','ai')),
    version INTEGER NOT NULL DEFAULT 1,
    updated_at REAL NOT NULL
)
"""

_GELDI = [
    {"column": "TALEP DURUMU", "op": "eq", "value": "GELDİ"},
    {"column": "TESLİM ALINAN MİKTAR", "op": "notEmpty"},
]

SEED_CHECKS = [
    {
        "id": "pending_material_requests",
        "title": "Onay bekleyen malzeme talepleri",
        "description": "Onay_listesi'nde K sütunu (onay) işaretsiz olan talepler (BekleyenMalzemeTalepleri).",
        "action": "sheet_table_query",
        "params": {
            "spreadsheetId": "{role:talep}", "sheetName": "Onay_listesi", "headerRow": 1,
            "filters": [{"column": "B", "op": "notEmpty"}, {"column": "K", "op": "isFalse"}],
            "select": ["B", "C", "D", "F", "G", "J"], "limit": MAX_KEYS, "includeLinks": True,
        },
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["satın alma", "malzeme talep", "procurement", "onay"],
        "severity": "medium",
    },
    {
        "id": "delivery_mismatch",
        "title": "Eksik/fazla teslimat",
        "description": "Data_Proc'ta GELDİ durumundaki kalemlerde teslim alınan ≠ talep miktarı (FazlaTeslimatlar).",
        "action": "sheet_table_query",
        "params": {
            "spreadsheetId": "{role:satinalma}", "sheetName": "Data_Proc",
            "filters": _GELDI + [{"column": "TESLİM ALINAN MİKTAR", "op": "neColumn", "other": "TALEP MİKTARI"}],
            "select": ["TALEP NO", "ENVANTER", "TEDARİK EDİLEN FİRMA", "TALEP MİKTARI", "TESLİM ALINAN MİKTAR"],
            "limit": MAX_KEYS, "includeLinks": True,
        },
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["satın alma", "procurement", "tedarik", "depo"],
        "severity": "medium",
    },
    {
        "id": "future_dated_invoices",
        "title": "İleri tarihli fatura kaydı",
        "description": "Data_Proc'ta fatura tarihi bugünden ileri olan kayıtlar; olası veri giriş hatası (keşif planlarındaki futureDateRecordCount bulgusu).",
        "action": "sheet_table_query",
        "params": {
            "spreadsheetId": "{role:satinalma}", "sheetName": "Data_Proc",
            "filters": [{"column": "FATURA TARİHİ", "op": "gt", "value": "{today}"}],
            "select": ["TALEP NO", "ENVANTER", "TEDARİK EDİLEN FİRMA", "FATURA TARİHİ", "FATURA NO"],
            "limit": MAX_KEYS, "includeLinks": True,
        },
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["satın alma", "procurement", "fatura", "muhasebe"],
        "severity": "medium",
    },
    {
        "id": "delivered_invoice_no_missing",
        "title": "Teslim alınmış, fatura no girilmemiş",
        "description": "Data_Proc'ta GELDİ durumundaki, irsaliye tarihi 30 günü geçmiş ve FATURA NO boş kalemler "
                       "(satın alma–irsaliye–fatura uyuşmazlık planı).",
        "action": "sheet_table_query",
        "params": {
            "spreadsheetId": "{role:satinalma}", "sheetName": "Data_Proc",
            "filters": _GELDI + [
                {"column": "İRSALİYE TARİHİ", "op": "lt", "value": "{today-30}"},
                {"column": "FATURA NO", "op": "empty"},
            ],
            "select": ["TALEP NO", "ENVANTER", "TEDARİK EDİLEN FİRMA", "İRSALİYE TARİHİ", "İRSALİYE NO"],
            "limit": MAX_KEYS, "includeLinks": True,
        },
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["satın alma", "procurement", "fatura", "muhasebe"],
        "severity": "medium",
    },
    {
        "id": "invoice_before_delivery",
        "title": "Fatura tarihi irsaliye tarihinden önce",
        "description": "GELDİ kalemlerde fatura tarihi irsaliye tarihinden önce (peşin faturada olağan olabilir; bilgi, mail yok).",
        "action": "sheet_table_query",
        "params": {
            "spreadsheetId": "{role:satinalma}", "sheetName": "Data_Proc",
            # ISO alt sınır yalnızca gerçek tarih hücrelerini bırakır (GAS tarih koruması).
            "filters": _GELDI + [
                {"column": "FATURA TARİHİ", "op": "gt", "value": "2000-01-01"},
                {"column": "İRSALİYE TARİHİ", "op": "gt", "value": "2000-01-01"},
                {"column": "FATURA TARİHİ", "op": "ltColumn", "other": "İRSALİYE TARİHİ"},
            ],
            "select": ["TALEP NO", "ENVANTER", "TEDARİK EDİLEN FİRMA", "FATURA TARİHİ", "İRSALİYE TARİHİ"],
            "limit": MAX_KEYS, "includeLinks": True,
        },
        "rule": {"type": "info"},
        "interests": ["satın alma", "procurement", "fatura"],
        "severity": "low",
    },
    {
        "id": "cash_code_mismatch",
        "title": "Kasada karşılığı olmayan satın alma firma/kodu",
        "description": "Data_Proc L (firma) + AC (kod) çifti kasa Data_Cash C + J çiftlerinde yok (HataliKasaKoduMail).",
        "action": "sheet_table_match",
        "params": {
            "mode": "left_only", "limit": MAX_KEYS,
            "left": {"spreadsheetId": "{role:satinalma}", "sheetName": "Data_Proc", "headerRow": 1,
                     "keyColumns": ["L", "AC"], "filters": [{"column": "AC", "op": "notEmpty"}],
                     "caseInsensitive": False},
            "right": {"spreadsheetId": "{role:kasa}", "sheetName": "Data_Cash", "headerRow": 1,
                      "keyColumns": ["C", "J"], "caseInsensitive": False},
        },
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["muhasebe", "kasa", "finans", "satın alma"],
        "excludeProjects": EXCLUDE_POG,
        "severity": "high",
    },
    {
        "id": "hr_personnel_unmarked",
        "title": "İşaretlenmemiş DAFNE | PERSONEL kasa kalemleri",
        "description": "Data_Cash C='DAFNE | PERSONEL' ve Q işaretsiz (IKHatirlatma).",
        "action": "sheet_table_query",
        "params": {
            "spreadsheetId": "{role:kasa}", "sheetName": "Data_Cash", "headerRow": 1,
            "filters": [{"column": "C", "op": "eq", "value": "DAFNE | PERSONEL"}, {"column": "Q", "op": "isFalse"}],
            "select": ["A", "B"], "limit": MAX_KEYS, "includeLinks": True,
        },
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["insan kaynakları", "ik", "personel", "bordro"],
        "excludeProjects": EXCLUDE_POG,
        "severity": "medium",
    },
    {
        "id": "negative_stock",
        "title": "Alımdan fazla stok çıkışı (negatif stok)",
        "description": "Alım (GELDİ teslim) + depo girişi − depo çıkışı < 0 (HataliStokCikis/StokHesapLib).",
        "action": "sheet_table_balance",
        "params": {
            "direction": "below", "threshold": 0, "limit": MAX_KEYS,
            "sources": [
                {"spreadsheetId": "{role:satinalma}", "sheetName": "Data_Proc", "keyColumn": "ENVANTER",
                 "qtyColumn": "TESLİM ALINAN MİKTAR", "filters": [_GELDI[0]]},
                {"spreadsheetId": "{role:stokHareket}", "sheetName": "db_stock_track", "headerRow": 1,
                 "keyColumn": "A", "qtyColumn": "D",
                 "signRules": [{"column": "C", "equals": "{project}", "sign": -1},
                               {"column": "G", "equals": "{project}", "sign": 1}]},
            ],
        },
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["depo", "stok", "ambar", "satın alma"],
        "excludeProjects": EXCLUDE_POG,
        "severity": "high",
    },
    {
        "id": "overtime_entry_gap",
        "title": "Mesai girişi yapılmayan gün",
        "description": "Mesai_Puantaj'da son dolu gün dünden ≥3 gün geride (MesaiBildirim eksik giriş).",
        "action": "sheet_matrix_summary",
        "params": {"spreadsheetId": "{role:puantaj}", "sheetName": "Mesai_Puantaj"},
        "rule": {"type": "gap_days_gte", "threshold": 3, "field": "lastFilledDate"},
        "interests": ["puantaj", "mesai", "personel devam", "insan kaynakları"],
        "excludeProjects": EXCLUDE_POG,
        "severity": "medium",
    },
    {
        "id": "planned_leaves",
        "title": "Planlanan izinler",
        "description": "İzinler sekmesinde Planlanan işaretli izinler (PlanlananIzin). Bilgi amaçlı.",
        "action": "sheet_table_query",
        "params": {
            "spreadsheetId": "{role:izin}", "sheetName": "İzinler",
            "filters": [{"column": "Planlanan", "op": "isTrue"}],
            "select": ["Ad Soyad", "İzin Başlangıç", "İzin Bitiş", "İzin Tipi", "Gün Sayısı"], "limit": MAX_KEYS,
        },
        "rule": {"type": "info"},
        "interests": ["insan kaynakları", "izin", "personel"],
        "severity": "low",
    },
    {
        "id": "new_cash_movements",
        "title": "Yeni kasa hareketleri",
        "description": "Data_Cash'te son denetimden sonra eklenen satırlar (GunlukKasaHareketleri, artımlı). Bilgi amaçlı.",
        "action": "sheet_table_query",
        "params": {"spreadsheetId": "{role:kasa}", "sheetName": "Data_Cash", "headerRow": 1,
                   "filters": [{"column": "A", "op": "notEmpty"}], "sinceRow": "{cursor}", "limit": MAX_KEYS},
        "rule": {"type": "info", "cursor": True},
        "interests": ["muhasebe", "kasa", "finans"],
        "excludeProjects": EXCLUDE_POG,
        "severity": "low",
    },
]


# Kök 04: paylaşılan dosyalar geldikçe açılan aileler. Kapalı başlar; sütun adları operatör tarifiyle
# düzeltilir ve şirket ekranıyla sayı tutarlılığı (consistency) kaydedilmeden açılamaz.
CONSISTENCY_GATED = {"kasa_finans_reconcile", "cari_balance", "budget_vs_actual", "isg_overdue_actions"}
DOMAIN_CHECKS = [
    {
        "id": "kasa_finans_reconcile",
        "title": "Kasa ↔ finans mutabakatı",
        "description": "Kasa işlemleri finans kaydıyla işlem kimliği üzerinden gruplanıp |tutar| toplamı karşılaştırılır "
                       "(bölünmüş işlem hata değildir). Sütunlar operatör tarifiyle düzeltilir.",
        "action": "sheet_table_match",
        "params": {
            "mode": "sum_diff", "sumTolerance": 1,
            "left": {"spreadsheetId": "{role:kasa}", "sheetName": "Data_Cash", "keyColumns": ["İŞLEM NO"],
                     "amountColumn": "TUTAR"},
            "right": {"spreadsheetId": "{role:finans}", "sheetName": "DATA_FIN", "keyColumns": ["İŞLEM NO"],
                      "amountColumn": "TUTAR"},
            "limit": MAX_KEYS,
        },
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["muhasebe", "finans", "kasa"],
        "severity": "high",
        "enabledByDefault": False,
    },
    {
        "id": "cari_balance",
        "title": "Firma cari bakiyesi (para birimine göre)",
        "description": "Sözleşme kaynağında firma ve para birimi bazında toplam; farklı para birimleri toplanmaz.",
        "action": "sheet_table_query",
        "params": {"spreadsheetId": "{role:sozlesme}", "sheetName": "contracts_db",
                   "groupBy": ["TAŞERON", "KUR"], "aggregates": [{"column": "SÖZLEŞME BEDELİ", "fn": "sum"}],
                   "limit": MAX_KEYS},
        "rule": {"type": "info"},
        "interests": ["hakediş", "cari", "finans"],
        "severity": "low",
        "enabledByDefault": False,
    },
    {
        "id": "budget_vs_actual",
        "title": "Bütçe aşımı (maliyet kodu)",
        "description": "Gerçekleşen tutarı bütçeyi aşan maliyet kodları.",
        "action": "sheet_table_query",
        "params": {"spreadsheetId": "{role:butce}", "sheetName": "Bütçe",
                   "filters": [{"column": "GERÇEKLEŞEN", "op": "gtColumn", "other": "BÜTÇE"}],
                   "select": ["MALİYET KODU", "BÜTÇE", "GERÇEKLEŞEN"], "limit": MAX_KEYS},
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["bütçe", "maliyet", "planlama"],
        "severity": "medium",
        "enabledByDefault": False,
    },
    {
        "id": "isg_overdue_actions",
        "title": "Termini geçmiş İSG düzeltici faaliyetleri",
        "description": "İSG NCR-CVHR aksiyon takibinde kapanış termini geçmiş, kapanmamış ve kanıtı olmayan aksiyonlar.",
        "action": "sheet_table_query",
        "params": {"spreadsheetId": "{role:isg}", "sheetName": "Aksiyon Takip",
                   "filters": [{"column": "TERMİN", "op": "lt", "value": "{today}"},
                               {"column": "DURUM", "op": "ne", "value": "KAPANDI"},
                               {"column": "KANIT", "op": "empty"}],
                   "select": ["NO", "AKSİYON", "SORUMLU", "TERMİN"], "limit": MAX_KEYS},
        "rule": {"type": "count_gt", "threshold": 0},
        "interests": ["isg", "kalite", "iş güvenliği"],
        "severity": "high",
        "enabledByDefault": False,
    },
]


def validate_check(check: dict) -> dict:
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,60}", str(check.get("id") or "")):
        raise ValueError("Denetim id: küçük harf, rakam ve _ (3-61 karakter)")
    if check.get("action") not in ALLOWED_ACTIONS:
        raise ValueError(f"Denetim action: {', '.join(sorted(ALLOWED_ACTIONS))}")
    if not isinstance(check.get("params"), dict) or not isinstance(check.get("rule"), dict):
        raise ValueError("Denetim params ve rule nesne olmalı")
    if check["rule"].get("type") not in RULE_TYPES:
        raise ValueError(f"Kural tipi: {', '.join(sorted(RULE_TYPES))}")
    if not required_roles(check["params"]):
        raise ValueError("Şablonda en az bir {role:<rol>} kaynağı olmalı")
    if len(json.dumps(check["params"])) > 8000:
        raise ValueError("Denetim parametreleri çok büyük")
    for field in ("title", "description"):
        if not str(check.get(field) or "").strip():
            raise ValueError(f"Denetim {field} gerekli")
    return check


def required_roles(template) -> set[str]:
    found: set[str] = set()
    if isinstance(template, dict):
        for value in template.values():
            found |= required_roles(value)
    elif isinstance(template, list):
        for value in template:
            found |= required_roles(value)
    elif isinstance(template, str):
        match = ROLE_PATTERN.match(template)
        if match:
            found.add(match.group(1))
    return found


TODAY_OFFSET = re.compile(r"\{today-(\d{1,3})\}")


def fill_template(template, *, project: str, sources: dict[str, str], cursor: int = 0, today: date | None = None):
    """`{role:x}` → kaynak ID, `{project}` → proje adı, `{cursor}` → artımlı satır imleci,
    `{today}` / `{today-N}` → bugünün / N gün öncesinin ISO tarihi."""
    if isinstance(template, dict):
        return {k: fill_template(v, project=project, sources=sources, cursor=cursor, today=today) for k, v in template.items()}
    if isinstance(template, list):
        return [fill_template(v, project=project, sources=sources, cursor=cursor, today=today) for v in template]
    if isinstance(template, str):
        match = ROLE_PATTERN.match(template)
        if match:
            return sources[match.group(1)]
        if template == "{cursor}":
            return cursor
        base = today or date.today()
        text = TODAY_OFFSET.sub(lambda m: (base - timedelta(days=int(m.group(1)))).isoformat(), template)
        return text.replace("{project}", project).replace("{today}", base.isoformat())
    return template


def _row_key(row: dict) -> str:
    return " | ".join(str(v) for v in row.get("values", [])[:3])


def evaluate(check: dict, result: dict, *, today: date | None = None) -> dict:
    """GAS sonucundan bulgu: {count, anomaly, keys, top, extra}. Ham satırlar en çok MAX_TOP."""
    rule = check["rule"]
    action = check["action"]
    extra: dict = {}
    if action == "sheet_matrix_summary":
        last = result.get(rule.get("field") or "lastFilledDate")
        yesterday = (today or date.today()) - timedelta(days=1)
        gap = (yesterday - date.fromisoformat(last)).days if last else None
        count = gap if gap is not None else 0
        keys = [f"lastFilled:{last}"]
        top = [{"lastFilledDate": last, "gapDays": gap}]
        extra = {"lastFilledDate": last, "gapDays": gap}
    elif action == "sheet_table_query":
        rows = result.get("rows", [])
        count = int(result.get("matchedRows") or 0)
        # shortcut: anahtarlar ilk MAX_KEYS satırdan; sayım artışı da ayrıca yeni bulgu sayılır.
        keys = [_row_key(r) for r in rows][:MAX_KEYS]
        top = [{"row": r.get("row"), "values": r.get("values"), "link": r.get("link")} for r in rows[:MAX_TOP]]
        extra = {"columns": result.get("columns"), "lastDataRow": result.get("lastDataRow")}
    else:
        items = result.get("items", [])
        count = int(result.get("count") or 0)
        keys = [
            " | ".join(i["key"]) if isinstance(i.get("key"), list) else str(i.get("key"))
            for i in items
        ][:MAX_KEYS]
        top = items[:MAX_TOP]
    rule_type = rule["type"]
    anomaly = (
        rule_type == "count_gt" and count > float(rule.get("threshold", 0))
    ) or (
        rule_type == "gap_days_gte" and count >= float(rule.get("threshold", 3))
    )
    return {"count": count, "anomaly": bool(anomaly), "keys": keys, "top": top, "extra": extra}


def fingerprint(finding: dict) -> str:
    raw = json.dumps([finding["count"], sorted(finding["keys"])], ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def delta(previous: dict | None, finding: dict) -> dict:
    """Önceki bulguya göre yeni anahtarlar ve kötüleşme; ilk koşuda her anomali yenidir."""
    if not previous:
        return {"newKeys": finding["keys"][:MAX_TOP], "previousCount": None, "worsened": finding["anomaly"]}
    old = set(previous.get("keys") or [])
    new_keys = [k for k in finding["keys"] if k not in old]
    worsened = finding["anomaly"] and (finding["count"] > int(previous.get("count") or 0) or bool(new_keys))
    return {"newKeys": new_keys[:MAX_TOP], "previousCount": previous.get("count"), "worsened": worsened}


class ReportCheckStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH, *, seed: bool = True):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.executescript(_SCHEMA)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                columns = {r[1] for r in connection.execute("PRAGMA table_info(report_checks)")}
                if "consistency_json" not in columns:  # Kök 04 tutarlılık kapısı
                    connection.execute("ALTER TABLE report_checks ADD COLUMN consistency_json TEXT")
        if seed:
            for check in SEED_CHECKS:
                self.save(check, origin="seed", only_if_seed=True)
            for check in DOMAIN_CHECKS:
                if not self.get(check["id"]):
                    self.save(check, origin="seed", only_if_seed=True, enabled=False)

    def save(self, check: dict, *, origin: str, only_if_seed: bool = False, enabled: bool | None = None) -> dict:
        check = validate_check(dict(check))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                existing = connection.execute(
                    "SELECT origin, enabled, notify_contacts, version FROM report_checks WHERE id = ?",
                    (check["id"],),
                ).fetchone()
                if existing and only_if_seed and existing[0] != "seed":
                    return self.get(check["id"])  # admin düzenlemesini tohum ezmez
                if existing and origin == "ai":
                    raise ValueError("Bu id ile denetim zaten var; model yalnızca yeni denetim önerebilir")
                is_enabled = (
                    enabled if enabled is not None
                    else (origin != "ai") if not existing else bool(existing[1])
                )
                connection.execute(
                    """
                    INSERT INTO report_checks (id, title, description, action, params_json, rule_json,
                        interests_json, exclude_projects_json, severity, enabled, notify_contacts,
                        origin, version, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (id) DO UPDATE SET title = excluded.title,
                        description = excluded.description, action = excluded.action,
                        params_json = excluded.params_json, rule_json = excluded.rule_json,
                        interests_json = excluded.interests_json,
                        exclude_projects_json = excluded.exclude_projects_json,
                        severity = excluded.severity, enabled = excluded.enabled,
                        origin = excluded.origin,
                        version = CASE WHEN report_checks.params_json != excluded.params_json
                            OR report_checks.rule_json != excluded.rule_json
                            THEN report_checks.version + 1 ELSE report_checks.version END,
                        updated_at = excluded.updated_at
                    """,
                    (
                        check["id"], check["title"].strip()[:120], check["description"].strip()[:600],
                        check["action"],
                        json.dumps(check["params"], ensure_ascii=False, sort_keys=True),
                        json.dumps(check["rule"], ensure_ascii=False, sort_keys=True),
                        json.dumps(check.get("interests") or [], ensure_ascii=False),
                        json.dumps(check.get("excludeProjects") or [], ensure_ascii=False),
                        str(check.get("severity") or "medium")[:10], int(is_enabled),
                        int(existing[2]) if existing else 0, origin, 1, time.time(),
                    ),
                )
        return self.get(check["id"])

    def record_consistency(self, check_id: str, *, matches: bool, note: str, project: str = "") -> dict | None:
        """Kök 04: operatörün şirket ekranıyla karşılaştırması; fark varsa denetim açılmaz."""
        payload = json.dumps({"matches": bool(matches), "note": str(note)[:500], "project": project[:80],
                              "at": time.time()}, ensure_ascii=False)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute("UPDATE report_checks SET consistency_json = ? WHERE id = ?", (payload, check_id))
        return self.get(check_id)

    def set_flags(self, check_id: str, *, enabled: bool | None = None, notify_contacts: bool | None = None) -> dict | None:
        if enabled and check_id in CONSISTENCY_GATED:
            current = self.get(check_id) or {}
            if not (current.get("consistency") or {}).get("matches"):
                raise ValueError("Bu denetim şirket ekranıyla sayı tutarlılığı kaydedilmeden açılamaz (Kök 04)")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                for column, value in (("enabled", enabled), ("notify_contacts", notify_contacts)):
                    if value is not None:
                        connection.execute(
                            f"UPDATE report_checks SET {column} = ?, updated_at = ? WHERE id = ?",
                            (int(value), time.time(), check_id),
                        )
        return self.get(check_id)

    def get(self, check_id: str) -> dict | None:
        rows = self.list(only_enabled=False, check_id=check_id)
        return rows[0] if rows else None

    def list(self, *, only_enabled: bool = False, check_id: str | None = None) -> list[dict]:
        query = "SELECT * FROM report_checks"
        clauses, args = [], []
        if only_enabled:
            clauses.append("enabled = 1")
        if check_id:
            clauses.append("id = ?")
            args.append(check_id)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            return [
                {
                    "id": r["id"], "title": r["title"], "description": r["description"], "action": r["action"],
                    "params": json.loads(r["params_json"]), "rule": json.loads(r["rule_json"]),
                    "interests": json.loads(r["interests_json"]),
                    "excludeProjects": json.loads(r["exclude_projects_json"]),
                    "severity": r["severity"], "enabled": bool(r["enabled"]),
                    "notifyContacts": bool(r["notify_contacts"]), "origin": r["origin"],
                    "version": r["version"], "updatedAt": r["updated_at"],
                    "consistency": json.loads(r["consistency_json"]) if "consistency_json" in r.keys()
                    and r["consistency_json"] else None,
                }
                for r in connection.execute(query + " ORDER BY id", args)
            ]
