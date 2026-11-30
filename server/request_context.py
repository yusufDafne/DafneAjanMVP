from contextvars import ContextVar


client_ip_context: ContextVar[str | None] = ContextVar(
    "client_ip_context",
    default=None,
)
