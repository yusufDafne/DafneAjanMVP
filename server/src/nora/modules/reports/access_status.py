"""Sohbet aracı: Nora hangi e-tablolara erişebiliyor, hangilerine erişemiyor.

2026-12-23: admin "erişemediğin e-tablo var mı" diye sordu; model yalnızca ad araması yapabildiği
için cevaplayamadı. Bilgi SQLite'ta duruyor; admin isterse GAS `sheets.access_check` ile anlık doğrular.
"""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from nora.modules.reports.project_sources import ROLE_LABELS
from nora.platform import policy

ACCESS_TOOLS = {"source_access_status"}
LIVE_CHECK_MAX_IDS = 50


def access_declarations(types):
    return [types.FunctionDeclaration(
        name="source_access_status",
        description=(
            "Nora'nın hangi e-tablolara erişebildiğini ve hangilerine erişemediğini listeler: kayıtlı "
            "kaynaklar ve sekme bilgisinin son yenilenmesi, erişilemeyen sekmeler, erişim bekleyen proje "
            "kaynakları ve son kontrol zamanı. 'Erişemediğin tablo var mı', 'hangi dosyalara erişimin var', "
            "'erişim izni' sorularında kullan. live=true yalnızca yönetici için GAS ile anlık doğrular."
        ),
        parameters={"type": "object", "properties": {"live": {"type": "boolean"}}},
    )]


def _iso(timestamp) -> str | None:
    return (
        datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="minutes")
        if timestamp else None
    )


def _inaccessible_tabs(db_path) -> dict[str, list[str]]:
    """Her sekmenin en son gözlemi erişilemez olanlar, kaynak kimliğine göre."""
    try:
        with closing(sqlite3.connect(db_path, timeout=10)) as connection:
            rows = connection.execute(
                """
                SELECT o.spreadsheet_id, o.sheet_name FROM sheet_tab_access_observations AS o
                JOIN (SELECT spreadsheet_id, sheet_id, MAX(observed_at) AS latest
                      FROM sheet_tab_access_observations GROUP BY spreadsheet_id, sheet_id) AS l
                  ON l.spreadsheet_id = o.spreadsheet_id AND l.sheet_id = o.sheet_id
                 AND l.latest = o.observed_at
                WHERE o.access_status != 'accessible'
                """
            ).fetchall()
    except sqlite3.OperationalError:
        return {}  # gözlem tablosu henüz yok
    tabs: dict[str, list[str]] = {}
    for spreadsheet_id, sheet_name in rows:
        tabs.setdefault(spreadsheet_id, []).append(sheet_name)
    return tabs


async def source_access_status(*, gas, registry, sources, admin: bool, live: bool = False) -> dict:
    tabs = _inaccessible_tabs(registry.db_path)
    registered = []
    for sheet in registry.list_sheets(limit=200):
        cached = registry.cached_sheet_metadata(sheet["spreadsheetId"])
        registered.append({
            "spreadsheetId": sheet["spreadsheetId"],
            "name": sheet["displayName"],
            "businessUnit": sheet["businessUnit"],
            "metadataRefreshedAt": _iso(cached and cached["refreshedAt"]),
            "inaccessibleTabs": tabs.get(sheet["spreadsheetId"], []),
        })
    rows = sources.rows()
    pending = [
        {
            "spreadsheetId": row["spreadsheetId"],
            "project": row["project"],
            "role": ROLE_LABELS.get(row["role"], row["role"]),
            "reason": row["note"],
            "checkedAt": _iso(row["checkedAt"]),
        }
        for row in rows if not row["accessible"]
    ]
    result = {
        "registeredSources": registered,
        "projectSourcesAccessible": sum(row["accessible"] for row in rows),
        "projectSourcesWaitingForAccess": pending,
        "note": (
            "Erişim bekleyen dosyalar GAS dağıtım hesabıyla paylaşılınca gece senkronu kendiliğinden "
            "dener ve kaydeder. 'not_found_or_no_permission' Google'da paylaşılmamış ile silinmişi ayırt etmez."
        ),
    }
    if live and policy.can_live_access_check(admin=admin):
        ids = list(dict.fromkeys(
            [item["spreadsheetId"] for item in registered] + [item["spreadsheetId"] for item in pending]
        ))[:LIVE_CHECK_MAX_IDS]
        checked = await gas.call("sheet_access_check", {"spreadsheetIds": ids})
        result["liveCheck"] = [
            {key: item.get(key) for key in ("spreadsheetId", "accessible", "name", "errorKind")}
            for item in checked or [] if isinstance(item, dict)
        ]
    elif live:
        result["liveCheck"] = "Anlık GAS kontrolü yalnızca yöneticiye açıktır."
    if not policy.can_view_source_ids(admin=admin):
        for item in registered + pending + (result.get("liveCheck") if isinstance(result.get("liveCheck"), list) else []):
            item.pop("spreadsheetId", None)
    return result
