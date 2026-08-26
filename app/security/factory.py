from __future__ import annotations

from typing import Protocol

from app.core.config import Settings
from app.security.audit import AuditLogger
from app.security.confirmation import ConsoleConfirmationProvider
from app.security.permissions import PermissionManager


class ConfirmationProvider(Protocol):
    async def confirm(self, message: str) -> bool: ...


def build_permission_manager(
    settings: Settings, confirmation: ConfirmationProvider | None = None
) -> PermissionManager:
    return PermissionManager(
        confirmation=confirmation or ConsoleConfirmationProvider(),
        audit=AuditLogger(settings.database_path),
        confirm_medium_risk=settings.confirm_medium_risk,
        confirmation_timeout_seconds=settings.confirmation_timeout_seconds,
    )
