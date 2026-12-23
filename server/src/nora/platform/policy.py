"""Yetki politikası: pilot dönem okuma esnetmeleri ve GAS yazma sınırı tek yerde (Plan 08).

`NORA_PILOT_MODE` (varsayılan açık, "0" kapatır) kapatılınca üç esnetme birlikte kapanır:
- unregistered_access_check: `sheets.access_check` yalnızca kayıtlı kimliklerle çalışır;
- external_body_for_routing: dış e-posta gövdesi okunmaz, ileti admin'e özetsiz düşer;
- chat_need_labels: sohbet turu için maskeli ihtiyaç etiketi tutulmaz.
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
