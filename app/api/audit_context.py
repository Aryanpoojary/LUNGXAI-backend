import ipaddress

from fastapi import Request

from app.services.audit_service import AuditContext


def audit_context_from_request(request: Request) -> AuditContext:
    client_host = request.client.host if request.client is not None else None
    try:
        ip_address = str(ipaddress.ip_address(client_host)) if client_host else None
    except ValueError:
        ip_address = None

    user_agent = request.headers.get("user-agent")
    return AuditContext(
        ip_address=ip_address,
        user_agent=user_agent[:512] if user_agent else None,
    )
