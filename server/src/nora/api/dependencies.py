import ipaddress

from fastapi import HTTPException, Request

from nora.modules.administration.admin_access import ADMIN_IP
from nora.api.services import AppServices


def client_ip_from_request(request: Request) -> str | None:
    if request.client is None:
        return None
    try:
        address = ipaddress.ip_address(request.client.host)
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return str(address)


def is_admin_request(request: Request) -> bool:
    return client_ip_from_request(request) == str(ADMIN_IP)


def require_admin(request: Request) -> None:
    if not is_admin_request(request):
        raise HTTPException(status_code=403, detail="Yalnızca yönetici cihazı erişebilir.")


def get_services(request: Request) -> AppServices:
    return request.app.state.services
