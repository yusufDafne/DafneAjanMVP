"""Sohbet araçları: proje × rol kaynaklarında parametrik tablo sorgusu ve denetim kataloğu.

Model kaynak ID'si yerine `project` + `role` verir; ID sunucuda çözülür, GAS yalnızca kayıtlı
kaynakları açar (mcp_bridge). Hesabı GAS yapar; model yalnızca araç çıktısındaki sayıları kullanır.
"""
import re
from datetime import date, timedelta

from nora.modules.reports import composite_query
from nora.modules.reports.audit_session import audit_fact_lines, eligible_projects, run_check
from nora.modules.reports.project_sources import ROLE_LABELS
from nora.modules.reports.report_checks import ALLOWED_ACTIONS

REPORT_TOOLS = {
    "report_projects": None,
    "report_table_describe": "sheet_table_describe",
    "report_table_query": "sheet_table_query",
    "report_table_match": "sheet_table_match",
    "report_table_balance": "sheet_table_balance",
    "report_run_check": None,
    "report_check_propose": None,
    "report_composite_query": None,  # Kök 12/2: adımlar sheet_table_query, hesap Python yorumlayıcısı
}
MAX_CHECK_PROJECTS = 8
FUTURE_YEARS = 5  # 2206/2062 gibi yıl hatası; sözleşme bitişi gibi gerçek ileri tarih alarm vermesin
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")

REPORT_PROMPT = (
    "# Proje Raporları ve Denetimler\n"
    "Projeler (LIBYA SAHAT, ISPARTA, PROJE ORTAK GİDERLERİ …) için her rolün kaynağı ayrıdır: "
    "satinalma (Data_Proc), talep (Onay_listesi), kasa (Data_Cash), stokHareket (db_stock_track), "
    "puantaj (Mesai_Puantaj/IdariKadro), izin (İzinler); paylaşıldıkça finans, sozlesme, butce, isg. Kaynak ID'si yazma; project + role ver. Proje rolü "
    "olmayan kayıtlı kaynakta project/role yerine find_registered_sources çıktısındaki spreadsheetId ile aynı "
    "araçları kullan. Taşeron hakedişi ve ödemesi proje kasasında değil DB_INTERIMPAYMENTS'tadır: hakediş "
    "tahakkuku data_interim, ödemeler financedata sekmesi (önce find_registered_sources ile notlarını oku); 'en son', 'bu ay', 'toplam' gibi sorular satır "
    "okuyarak değil sort/period/aggregates ile cevaplanır.\n"
    "1. Hangi projeler/roller/denetimler var, son gece denetimi ne buldu → report_projects.\n"
    "2. Hazır denetim varsa önce onu çalıştır (report_run_check): 'onay bekleyen talep' → "
    "pending_material_requests; 'eksik/fazla teslimat' → delivery_mismatch; 'hatalı kasa kodu' → "
    "cash_code_mismatch; 'İK personel işaretleme' → hr_personnel_unmarked; 'negatif/hatalı stok "
    "çıkışı' → negative_stock; 'mesai girilmemiş' → overtime_entry_gap; 'planlanan izin' → "
    "planned_leaves; 'yeni kasa hareketi' → new_cash_movements. Proje verilmezse tüm projelerde çalışır.\n"
    "3. Ayrıntı, kırılım veya hazır denetimin karşılamadığı soru → önce report_table_describe ile "
    "sekme başlıklarını gör, sonra report_table_query kur: filtre (eq, ne, in, contains, empty, "
    "notEmpty, isTrue, isFalse, gt, lt, between, eqColumn/neColumn/gtColumn/ltColumn), groupBy + "
    "aggregates (sum/min/max/avg/count), dateColumn + period (today | this_month | month:YYYY-MM | "
    "last_n_days:N | range:A..B), select, sort, limit. Sütun başlık adıyla ya da harfle (K, AC) verilir.\n"
    "4. İki tablo arasında karşılığı olmayan anahtarlar (örn. satın alma firma+kod kasada var mı) → "
    "report_table_match. Birden çok kaynaktan net miktar/bakiye (stok = alım ± depo hareketi) → "
    "report_table_balance.\n"
    "5. Sayıyı, satırı ve linki yalnızca araç çıktısından al; hesaplama, tahmin veya genelleme yapma. "
    "Para birimi sütunu varsa toplamları para birimine göre grupla; farklı para birimlerini toplama. "
    "truncated=true ise listenin kısaltıldığını söyle. Araç hata veya 'kaynak yok' dönerse açıkça "
    "söyle. Hassas sütunlar (T.C., IBAN, maaş, telefon) çıktıya girmez; isteme.\n"
    "6. Sık tekrarlanacak yeni bir kontrol gerekiyorsa report_check_propose ile kapalı taslak öner; "
    "admin onaylamadan çalışmaz.\n"
    "Örnek: 'Isparta'da eksik teslimatları firma bazında grupla' → report_table_query(project=ISPARTA, "
    "role=satinalma, sheetName=Data_Proc, filters=[TALEP DURUMU eq GELDİ, TESLİM ALINAN "
    "MİKTAR ltColumn TALEP MİKTARI], groupBy=[TEDARİK EDİLEN FİRMA])."
)

_FILTERS = {
    "type": "array",
    "description": "Satır filtreleri (VE). column/other başlık adı ya da sütun harfi.",
    "items": {
        "type": "object",
        "properties": {
            "column": {"type": "string"},
            "op": {"type": "string", "enum": [
                "eq", "ne", "in", "contains", "empty", "notEmpty", "isTrue", "isFalse", "gt", "lt",
                "between", "eqColumn", "neColumn", "gtColumn", "ltColumn"]},
            "value": {"type": "string"},
            "values": {"type": "array", "items": {"type": "string"}},
            "other": {"type": "string", "description": "*Column operatörlerinde karşılaştırılan sütun"},
            "from": {"type": "string"},
            "to": {"type": "string"},
        },
        "required": ["column", "op"],
    },
}
_SOURCE = {
    "project": {"type": "string", "description": "Proje adı (yazım farkı tolere edilir)."},
    "role": {"type": "string", "enum": list(ROLE_LABELS)},
    "spreadsheetId": {"type": "string", "description": "Proje rolü olmayan kayıtlı kaynak (find_registered_sources "
                      "çıktısındaki tam ID, örn. DB_INTERIMPAYMENTS); verilirse project/role gerekmez."},
    "sheetName": {"type": "string", "description": "Sekme adı, örn. Data_Proc."},
    "headerRow": {"type": "integer", "description": "Verilmezse ilk 10 satırda aranır."},
}
_STRINGS = {"type": "array", "items": {"type": "string"}}


def report_declarations(types):
    def declaration(name, description, properties, required=None):
        schema = {"type": "object", "properties": properties}
        if required:
            schema["required"] = required
        return types.FunctionDeclaration(name=name, description=description, parameters=schema)

    side = {"type": "object", "properties": {**_SOURCE, "keyColumns": _STRINGS, "filters": _FILTERS},
            "required": ["sheetName", "keyColumns"]}
    balance_source = {
        "type": "object",
        "properties": {
            **_SOURCE, "keyColumn": {"type": "string"}, "qtyColumn": {"type": "string"}, "filters": _FILTERS,
            "signRules": {"type": "array", "items": {"type": "object", "properties": {
                "column": {"type": "string"}, "equals": {"type": "string"}, "sign": {"type": "integer"}}}},
        },
        "required": ["sheetName", "keyColumn", "qtyColumn"],
    }
    return [
        declaration("report_projects", "Proje listesi, her projenin erişilebilir rol kaynakları, denetim "
                    "kataloğu ve son gece denetimi bulguları.", {}),
        declaration("report_table_describe", "Bir proje kaynağının sekmelerini (sheetName yoksa) ya da bir "
                    "sekmenin başlıklarını/sütun harflerini döndürür. Sorgu kurmadan önce kullan.",
                    {**_SOURCE, "expectColumns": _STRINGS}),
        declaration("report_table_query", "Proje kaynağında parametrik sorgu: filtre, dönem, gruplama, "
                    "toplam, sıralama, seçili sütunlar. Hesabı sistem yapar.",
                    {
                        **_SOURCE, "filters": _FILTERS, "dateColumn": {"type": "string"},
                        "period": {"type": "string"}, "sinceRow": {"type": "integer"},
                        "groupBy": _STRINGS,
                        "aggregates": {"type": "array", "items": {"type": "object", "properties": {
                            "column": {"type": "string"},
                            "fn": {"type": "string", "enum": ["sum", "min", "max", "avg", "count"]}}}},
                        "select": _STRINGS,
                        "sort": {"type": "object", "properties": {
                            "by": {"type": "string", "description": "count, 'sum:<sütun>' ya da sütun"},
                            "dir": {"type": "string", "enum": ["asc", "desc"]}}},
                        "limit": {"type": "integer"}, "distinct": {"type": "boolean"},
                        "includeLinks": {"type": "boolean"},
                    },
                    ["sheetName"]),
        declaration("report_table_match", "İki tablo arasında anahtar eşleşmesi (örn. satın alma firma+kod "
                    "kasada yok). mode: left_only | right_only | both.",
                    {"left": side, "right": side,
                     "mode": {"type": "string", "enum": ["left_only", "right_only", "both"]},
                     "limit": {"type": "integer"}},
                    ["left", "right"]),
        declaration("report_table_balance", "Birden çok kaynaktan işaretli miktar bakiyesi (örn. stok = alım "
                    "+ depo girişi − depo çıkışı) ve eşiği aşan anahtarlar.",
                    {"sources": {"type": "array", "items": balance_source},
                     "threshold": {"type": "number"},
                     "direction": {"type": "string", "enum": ["below", "above"]},
                     "keys": _STRINGS, "limit": {"type": "integer"}},
                    ["sources"]),
        declaration("report_run_check", "Katalogdaki hazır denetimi çalıştırır (proje verilmezse uygun tüm "
                    "projelerde). Sonuç anlıktır; gece denetiminin hafızasını değiştirmez.",
                    {"checkId": {"type": "string"}, "project": {"type": "string"}}, ["checkId"]),
        declaration("report_check_propose", "Yeni, tekrar kullanılabilir denetimi KAPALI taslak olarak önerir "
                    "(admin onaylar). params şablonunda {role:<rol>} ve {project} kullan.",
                    {
                        "id": {"type": "string"}, "title": {"type": "string"},
                        "description": {"type": "string"},
                        "action": {"type": "string", "enum": sorted(ALLOWED_ACTIONS)},
                        "params": {"type": "object", "description": "GAS parametre şablonu"},
                        "rule": {"type": "object", "description": "{type: count_gt|gap_days_gte|info, threshold}"},
                        "interests": _STRINGS,
                    },
                    ["id", "title", "description", "action", "params", "rule"]),
        *([composite_query.declaration(types, _FILTERS, _SOURCE)] if composite_query.enabled() else []),
    ]


def flag_future_dates(result):
    """Sonucun ilk satırlarında yıllarca ileri tarih varsa modele söyler (2026-12-24: 24.04.2206 irsaliye 'en son' oldu)."""
    if not isinstance(result, dict):
        return result
    limit = date.today() + timedelta(days=365 * FUTURE_YEARS)
    odd = set()
    for row in (result.get("rows") or [])[:3]:
        for value in (row.get("values") or []) if isinstance(row, dict) else []:
            match = _ISO_DATE.match(value) if isinstance(value, str) else None
            try:
                if match and date(*map(int, match.groups())) > limit:
                    odd.add(match.group(0))
            except ValueError:
                continue
    if odd:
        note = (f"İlk satırlarda yıllarca ileri tarih var ({', '.join(sorted(odd))}): plan/bitiş tarihi değilse büyük "
                "olasılıkla veri giriş hatası. Kullanıcıya bu kaydı 'muhtemel hatalı tarih' diye satır numarasıyla belirt; "
                "'en son' sorusunda bir sonraki makul kaydı da ver (gerekirse lt filtresiyle yeniden sorgula).")
        result["hint"] = " ".join(filter(None, [str(result.get("hint") or ""), note]))
    return result


def _resolve(spec: dict, sources, default_project: str = "") -> dict:
    """project+role → kayıtlı spreadsheetId; GAS'a gitmeyecek alanları ayıklar."""
    spec = dict(spec or {})
    project = str(spec.pop("project", "") or default_project).strip()
    role = str(spec.pop("role", "") or "").strip()
    if not spec.get("spreadsheetId"):
        sid = sources.resolve(project, role) if project and role else None
        if not sid:
            known = ", ".join(f"{p['project']}[{','.join(r for r, v in p['roles'].items() if v['accessible'])}]"
                              for p in sources.projects())
            raise LookupError(f"'{project}' için '{role}' kaynağı yok ya da erişilemiyor. Bilinenler: {known}. "
                              "Proje rolü olmayan kayıtlı kaynakta project/role yerine spreadsheetId ver.")
        spec["spreadsheetId"] = sid
    return spec


async def handle_report_tool(name: str, args: dict, *, gas, sources, checks, knowledge) -> dict:
    try:
        if name == "report_projects":
            return {
                "projects": sources.projects(),
                "roles": ROLE_LABELS,
                "checks": [
                    {"id": c["id"], "title": c["title"], "description": c["description"], "enabled": c["enabled"]}
                    for c in checks.list()
                ],
                "lastAuditFindings": audit_fact_lines(knowledge),
            }
        if name == "report_run_check":
            check = checks.get(str(args.get("checkId") or ""))
            if not check:
                return {"error": "Denetim bulunamadı; report_projects ile kataloğa bak."}
            projects = [args["project"]] if args.get("project") else eligible_projects(check, sources)
            results = []
            for project in projects[:MAX_CHECK_PROJECTS]:
                try:
                    outcome = await run_check(gas, check, project, sources, knowledge, record=False)
                except Exception as error:
                    outcome = {"status": "error", "project": project, "error": str(error)[:300]}
                outcome.pop("fingerprint", None)
                outcome.pop("keys", None)
                results.append(outcome)
            return {"checkId": check["id"], "title": check["title"], "results": results,
                    "truncatedProjects": len(projects) > MAX_CHECK_PROJECTS}
        if name == "report_check_propose":
            saved = checks.save({**args, "params": args.get("params") or {}, "rule": args.get("rule") or {}},
                                origin="ai", enabled=False)
            return {"proposed": saved["id"], "enabled": False,
                    "note": "Taslak kaydedildi; admin /admin/report-checks üzerinden açmadan çalışmaz."}
        if name == "report_composite_query":
            return await composite_query.run_composite(args, gas=gas, sources=sources)
        if name == "report_table_match":
            params = {
                "mode": args.get("mode") or "left_only", "limit": args.get("limit"),
                "left": _resolve(args.get("left"), sources), "right": _resolve(args.get("right"), sources),
            }
            return await gas.call(REPORT_TOOLS[name], {k: v for k, v in params.items() if v is not None})
        if name == "report_table_balance":
            params = {k: v for k, v in args.items() if k != "sources"}
            params["sources"] = [_resolve(source, sources) for source in args.get("sources") or []]
            return await gas.call(REPORT_TOOLS[name], params)
        result = await gas.call(REPORT_TOOLS[name], _resolve(args, sources))
        return flag_future_dates(result) if name == "report_table_query" else result
    except (LookupError, ValueError) as error:
        return {"error": str(error)[:500]}
    except Exception as error:
        return {"error": f"Rapor sorgusu başarısız: {str(error)[:300]}"}
