"""
Role-Based Access Control.

Roles (least → most privileged within their dimension):
  PATIENT      – can view own records, submit assessments, manage consent
  CLINICIAN    – full patient record access; cannot touch system settings
  ADMIN        – system settings, user management; no PHI access
  EMPLOYER     – de-identified aggregated reports + binary Fit-for-Duty only
  SUPER_ADMIN  – all permissions

The design deliberately prevents EMPLOYER from seeing individual PHI
even if they attempt to call restricted endpoints.
"""
from __future__ import annotations

from enum import Enum
from functools import wraps
from typing import Callable, FrozenSet, Set

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from app.core.security import decode_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")


class Role(str, Enum):
    PATIENT = "patient"
    CLINICIAN = "clinician"
    ADMIN = "admin"
    EMPLOYER = "employer"
    SUPER_ADMIN = "super_admin"


# Permission catalogue
class Permission(str, Enum):
    # Patient records
    READ_OWN_RECORD = "read:own_record"
    READ_ANY_RECORD = "read:any_record"
    WRITE_OWN_RECORD = "write:own_record"
    WRITE_ANY_RECORD = "write:any_record"

    # Assessments
    SUBMIT_ASSESSMENT = "submit:assessment"
    READ_OWN_ASSESSMENT = "read:own_assessment"
    READ_ANY_ASSESSMENT = "read:any_assessment"
    SCORE_ASSESSMENT = "score:assessment"

    # Consent
    GRANT_CONSENT = "grant:consent"
    REVOKE_CONSENT = "revoke:consent"
    USE_CONSENT_TOKEN = "use:consent_token"

    # Reports
    READ_AGGREGATE_REPORT = "read:aggregate_report"
    READ_FIT_FOR_DUTY = "read:fit_for_duty"

    # Administration
    MANAGE_USERS = "manage:users"
    MANAGE_ASSESSMENTS = "manage:assessments"
    VIEW_AUDIT_LOGS = "view:audit_logs"
    CONFIGURE_SYSTEM = "configure:system"


_ROLE_PERMISSIONS: dict[Role, FrozenSet[Permission]] = {
    Role.PATIENT: frozenset({
        Permission.READ_OWN_RECORD,
        Permission.WRITE_OWN_RECORD,
        Permission.SUBMIT_ASSESSMENT,
        Permission.READ_OWN_ASSESSMENT,
        Permission.GRANT_CONSENT,
        Permission.REVOKE_CONSENT,
    }),
    Role.CLINICIAN: frozenset({
        Permission.READ_OWN_RECORD,
        Permission.READ_ANY_RECORD,
        Permission.WRITE_ANY_RECORD,
        Permission.SUBMIT_ASSESSMENT,
        Permission.READ_OWN_ASSESSMENT,
        Permission.READ_ANY_ASSESSMENT,
        Permission.SCORE_ASSESSMENT,
        Permission.USE_CONSENT_TOKEN,
        Permission.READ_FIT_FOR_DUTY,
        Permission.READ_AGGREGATE_REPORT,
    }),
    Role.EMPLOYER: frozenset({
        Permission.READ_AGGREGATE_REPORT,
        Permission.READ_FIT_FOR_DUTY,
    }),
    Role.ADMIN: frozenset({
        Permission.MANAGE_USERS,
        Permission.MANAGE_ASSESSMENTS,
        Permission.VIEW_AUDIT_LOGS,
        Permission.CONFIGURE_SYSTEM,
        Permission.READ_AGGREGATE_REPORT,
    }),
    Role.SUPER_ADMIN: frozenset(Permission),
}


def get_permissions(role: Role) -> FrozenSet[Permission]:
    return _ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in get_permissions(role)


# ── FastAPI dependency helpers ────────────────────────────────────────────────

class TokenData:
    def __init__(self, user_id: str, role: Role, jti: str):
        self.user_id = user_id
        self.role = role
        self.jti = jti


async def get_current_user(token: str = Depends(oauth2_scheme)) -> TokenData:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise credentials_exception
        user_id: str = payload["sub"]
        role = Role(payload["role"])
        jti: str = payload["jti"]
    except Exception:
        raise credentials_exception
    return TokenData(user_id=user_id, role=role, jti=jti)


def require_permission(permission: Permission) -> Callable:
    """FastAPI dependency factory — raises 403 if role lacks the permission."""
    async def dependency(current_user: TokenData = Depends(get_current_user)) -> TokenData:
        if not has_permission(current_user.role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role}' lacks permission '{permission}'",
            )
        return current_user
    return dependency


def require_roles(*roles: Role) -> Callable:
    """FastAPI dependency factory — restricts endpoint to listed roles."""
    async def dependency(current_user: TokenData = Depends(get_current_user)) -> TokenData:
        if current_user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role for this operation",
            )
        return current_user
    return dependency
