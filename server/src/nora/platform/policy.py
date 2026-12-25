"""Yetki politikası: pilot dönem okuma esnetmeleri ve GAS yazma sınırı tek yerde (Plan 08).

`NORA_PILOT_MODE` (varsayılan açık, "0" kapatır) kapatılınca dört esnetme birlikte kapanır:
- unregistered_access_check: `sheets.access_check` yalnızca kayıtlı kimliklerle çalışır;
- external_body_for_routing: dış e-posta gövdesi okunmaz, ileti admin'e özetsiz düşer;
- chat_need_labels: sohbet turu için maskeli ihtiyaç etiketi tutulmaz;
- unregistered_data_answers: kayıtsız ya da kapsamsız kullanıcı veri cevabı almaz (Kök 01).
Pilot sonu ön koşulları (Kök 10): kişi kaydında en az bir kapsamlı kullanıcı ve AI kayıt saklama işi açık.
Kök AGENT.md "Yetki politikası" tablosu bu listeyle eşleşir (test: tests/integrations/test_policy.py).
Kullanıcı dosyasına yazan GAS aksiyonu APPROVED_GAS_WRITE_ACTIONS'a eklenemez; listeye ekleme kod
incelemesi ister.
"""
import os

PILOT_RELAXATIONS = (
    {"id": "unregistered_access_check", "date": "2026-12-23", "owner": "operatör",
     "description": "Kayıtlı olmayan e-tablo kimliği yalnızca ad ve erişim durumu düzeyinde denetlenir; içerik okunmaz."},
    {"id": "external_body_for_routing", "date": "2026-12-23", "owner": "operatör",
     "description": "Dış e-posta gövdesi yalnızca iç kişiye yönlendirme kararı için okunur; saklanmaz."},
    {"id": "chat_need_labels", "date": "2026-12-23", "owner": "operatör",
     "description": "Sohbet turu için maskeli, en çok 80 karakterlik ihtiyaç etiketi 30 gün tutulur."},
    {"id": "unregistered_data_answers", "date": "2026-12-23", "owner": "operatör",
     "description": "Kişi kaydında olmayan ya da kapsamı tanımlanmamış kullanıcı pilotta veri cevabı alır; kapsamı tanımlı kullanıcı yalnızca kapsamını görür."},
)

# GAS yazma aksiyonları: yalnızca Nora'nın kendi çıktı klasörü, kendi yönetim sayfaları/tetikleyicileri
# ve Gmail gönderim/iletim. Kullanıcı dosyasına yazan aksiyon bu listede olamaz.
APPROVED_GAS_WRITE_ACTIONS = frozenset({
    "drive.analysis_spreadsheet.create",
    "drive.analysis_document.create",
    "gmail.email.send",
    "gmail.messages.forward",
    "scheduler.system_sheets.initialize",
    "scheduler.master.disable",
    "scheduler.sheet_alert.create",
    "scheduler.sheet_alert.cancel",
})


def pilot_mode() -> bool:
    return os.getenv("NORA_PILOT_MODE", "1").strip() != "0"


def can_view_source_ids(*, admin: bool) -> bool:
    return admin


def can_live_access_check(*, admin: bool) -> bool:
    return admin


def can_check_unregistered_ids() -> bool:
    return pilot_mode()


def can_read_external_body() -> bool:
    return pilot_mode()


def keeps_need_labels() -> bool:
    return pilot_mode()


def keeps_unregistered_data_answers() -> bool:
    return pilot_mode()


# Kök 01: araç sunumu tek yerde. Bu araçlar yalnızca admin sohbetinde sunulur (agent_engine içindeki eski
# dallar ek koruma olarak kalır). Enjeksiyon şüphesinde (Kök 10) gönderim/iletim/kalıcı iz bırakan araçlar kapanır.
ADMIN_ONLY_TOOLS = frozenset({
    "set_maintenance_mode", "start_sheet_template_index", "list_sheet_row_alerts", "cancel_sheet_row_alert",
    "admin_people_update", "list_claude_models", "record_agent_capability", "admin_org_fact",
})
SEND_TOOLS = frozenset({
    "send_internal_email", "schedule_reminder", "create_sheet_row_alert", "report_subscription",
    "create_analysis_document", "create_analysis_spreadsheet", "admin_people_update", "record_agent_capability",
    "admin_org_fact",
})
DATA_TOOL_PREFIXES = ("report_", "sheet_", "puantaj_", "procurement_", "person_profile", "knowledge_search")


def allowed_tools(names, *, admin: bool, user: dict | None, injection_suspected: bool = False) -> set[str]:
    allowed = set(names)
    if not admin:
        allowed -= ADMIN_ONLY_TOOLS
    if injection_suspected:
        allowed -= SEND_TOOLS
    if not admin and ((user or {}).get("unverified") or not data_answers_allowed(user)):
        allowed = {name for name in allowed if not name.startswith(DATA_TOOL_PREFIXES)}
    return allowed


def data_answers_allowed(user: dict | None) -> bool:
    """Kayıtsız ya da kapsamsız kullanıcı veri cevabını yalnızca pilot esnetmesiyle alır."""
    if user and user.get("scopes"):
        return True
    return keeps_unregistered_data_answers()


def source_visible(user: dict | None, *, admin: bool, spreadsheet_id: str, projects: set[str] | None = None,
                   text: str = "") -> bool:
    """Kapsamı tanımlı kullanıcı yalnızca kapsamındaki kaynağı görür (kaynak, proje ya da alan)."""
    if admin:
        return True
    scopes = (user or {}).get("scopes") or []
    if not scopes:
        return keeps_unregistered_data_answers()
    folded = text.casefold()
    for scope in scopes:
        kind, value = scope.get("type"), str(scope.get("value") or "")
        if kind == "source" and value == spreadsheet_id:
            return True
        if kind == "project" and value in (projects or set()):
            return True
        if kind == "domain" and value and value in folded:
            return True
    return False


def pilot_end_prerequisites(people: list[dict], retention_enabled: bool) -> list[str]:
    """Kök 10: pilot kapatılmadan önce eksik kalan ön koşullar (boş liste = kapatılabilir)."""
    missing = []
    if not any(person.get("scopes") for person in people if person.get("status") != "pasif"):
        missing.append("Kişi kaydında kapsamı tanımlı en az bir kullanıcı yok (Kök 01)")
    if not retention_enabled:
        missing.append("AI kayıt saklama işi açık değil (NORA_AI_LOG_RETENTION=on, Kök 10)")
    return missing
