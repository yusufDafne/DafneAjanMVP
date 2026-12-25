import ipaddress
import re
from typing import Any


ADMIN_IP = ipaddress.ip_address("192.168.1.54")
# Bağlantı adresi (http://IP:7000) maskelenmez: sunucu admin makinesinde çalışır, adres herkesin tarayıcısındadır
# ve yetki bağlantı kaynağıyla doğrulanır (operatör kararı, 2026-12-25; CAKISMALAR Ç9). Diğer her geçiş gizlenir.
_ADMIN_IP_PATTERN = re.compile(
    rf"(?<!://)(?<![\d.]){re.escape(str(ADMIN_IP))}(?![\d.])"
)


def sanitize_admin_access_details(value: Any) -> Any:
    if isinstance(value, str):
        return _ADMIN_IP_PATTERN.sub("[gizli erişim bilgisi]", value)
    if isinstance(value, list):
        return [sanitize_admin_access_details(item) for item in value]
    if isinstance(value, dict):
        return {
            key: sanitize_admin_access_details(item)
            for key, item in value.items()
        }
    return value
