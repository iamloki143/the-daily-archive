"""Shared FastAPI dependencies."""
import hmac

from fastapi import Header, HTTPException

from .config import settings


def require_admin(x_admin_token: str = Header(default="")) -> None:
    """When ADMIN_TOKEN is configured, mutating maintenance endpoints (sync, reindex, rebuild) require
    the matching X-Admin-Token header. When it is empty (default, local use) they stay open."""
    if settings.ADMIN_TOKEN and not hmac.compare_digest(x_admin_token.encode(), settings.ADMIN_TOKEN.encode()):
        raise HTTPException(401, "Admin token required for this action.")
