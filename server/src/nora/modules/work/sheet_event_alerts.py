import re
from typing import Any

from nora.adapters.google_apps_script.mcp_bridge import gas
from nora.modules.contacts.contact_store import resolve_recipient
from nora.modules.mail.email_policy import validate_internal_email


SPREADSHEET_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
SUBSCRIPTION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


async def register_sheet_row_alert(
    *,
    spreadsheet_id: str,
    approved_spreadsheet_ids: list[str],
    sheet_name: str,
    header_row: int,
    completion_header: str,
    recipient_name: str,
    subscription_id: str,
) -> dict[str, Any]:
    if not isinstance(spreadsheet_id, str):
        raise ValueError("Geçerli bir Spreadsheet ID gereklidir")
    clean_spreadsheet_id = spreadsheet_id.strip()
    if not SPREADSHEET_ID_PATTERN.fullmatch(clean_spreadsheet_id):
        raise ValueError("Geçerli bir Spreadsheet ID gereklidir")
    if (
        not isinstance(approved_spreadsheet_ids, list)
        or len(approved_spreadsheet_ids) > 1
        or any(item != clean_spreadsheet_id for item in approved_spreadsheet_ids)
    ):
        raise ValueError("Tek bir onaylı Spreadsheet ID kullanılabilir")
    if not isinstance(sheet_name, str) or not sheet_name.strip() or len(sheet_name) > 100:
        raise ValueError("Sekme adı boş olamaz ve 100 karakteri aşamaz")
    if (
        isinstance(header_row, bool)
        or not isinstance(header_row, int)
        or not 1 <= header_row <= 100
    ):
        raise ValueError("Başlık satırı 1 ile 100 arasında olmalıdır")
    if (
        not isinstance(completion_header, str)
        or not completion_header.strip()
        or len(completion_header) > 100
    ):
        raise ValueError("Tamamlanma kolonu başlığı gereklidir")
    if (
        not isinstance(subscription_id, str)
        or not SUBSCRIPTION_ID_PATTERN.fullmatch(subscription_id)
    ):
        raise ValueError("Geçerli bir abonelik kimliği gereklidir")
    if not isinstance(recipient_name, str) or not recipient_name.strip():
        raise ValueError("Kişi defterinde doğrulanacak bir alıcı gereklidir")

    recipient = resolve_recipient(recipient_name)
    if recipient["status"] != "resolved":
        return recipient
    email = validate_internal_email(
        recipient["email"],
        "Nora: yeni tablo verisi eklendi",
        "İzlenen tabloya yeni bir kayıt eklendi.",
    )
    params: dict[str, Any] = {
        "spreadsheetId": clean_spreadsheet_id,
        "sheetName": sheet_name.strip(),
        "headerRow": header_row,
        "completionHeader": completion_header.strip(),
        "recipient": email["to"],
        "subscriptionId": subscription_id,
    }
    if approved_spreadsheet_ids:
        params["approvedSpreadsheetIds"] = approved_spreadsheet_ids
    result = await gas.call("sheet_event_alert_create", params)
    if not isinstance(result, dict):
        raise RuntimeError("GAS returned an invalid sheet alert result")
    return {**result, "recipient": recipient["displayName"]}


async def list_sheet_row_alerts() -> list[dict[str, Any]]:
    result = await gas.call("sheet_event_alert_list")
    if not isinstance(result, list):
        raise RuntimeError("GAS returned an invalid sheet alert list")
    return result


async def cancel_sheet_row_alert(subscription_id: str) -> dict[str, Any]:
    if (
        not isinstance(subscription_id, str)
        or not SUBSCRIPTION_ID_PATTERN.fullmatch(subscription_id)
    ):
        raise ValueError("Geçerli bir abonelik kimliği gereklidir")
    result = await gas.call(
        "sheet_event_alert_cancel",
        {"subscriptionId": subscription_id},
    )
    if not isinstance(result, dict):
        raise RuntimeError("GAS returned an invalid sheet alert result")
    return result
