import json
from typing import Optional

from sqlalchemy.orm import Session

from core.config import logger
from models import AuditLogModel, UserModel
from services.audit_details import SENSITIVE_AUDIT_KEYS, audit_details


def record_audit_event(
    db: Session,
    event_type: str,
    resource_type: str,
    outcome: str,
    actor: Optional[UserModel] = None,
    resource_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    details: Optional[dict] = None,
    commit: bool = True,
    scope: Optional[str] = None,
    tenant_id: Optional[int] = None,
    max_value_len: int = 255,
):
    value_cap = max(1, int(max_value_len))
    sanitized_details = audit_details(
        details or {}, value_cap,
        include_lender=scope == "PLATFORM" and event_type == "PLATFORM_TENANT_MODULES_UPDATED",
    )

    if scope is None:
        if actor is None:
            effective_scope = "ANONYMOUS"
            effective_tenant_id = None
        else:
            effective_scope = "TENANT"
            effective_tenant_id = tenant_id if tenant_id is not None else actor.tenant_id
    else:
        effective_scope = scope
        if effective_scope in ("ANONYMOUS", "PLATFORM"):
            effective_tenant_id = None
        else:
            effective_tenant_id = tenant_id if tenant_id is not None else (actor.tenant_id if actor else None)

    entry = AuditLogModel(
        tenant_id=effective_tenant_id,
        scope=effective_scope,
        actor_user_id=actor.id if actor else None,
        actor_role=actor.role if actor else None,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=str(resource_id)[:60] if resource_id is not None else None,
        outcome=outcome,
        ip_address=ip_address,
        details_json=json.dumps(sanitized_details) if sanitized_details else None
    )

    if not commit:
        db.add(entry)
        db.flush()
        return

    try:
        db.add(entry)
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error(f"Audit log standalone write failed: {type(e).__name__}")

