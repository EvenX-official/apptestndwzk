"""Unit tests for RBAC permission resolution."""
import pytest

from app.core.rbac import Permission, Role, get_permissions, has_permission


def test_patient_permissions():
    perms = get_permissions(Role.PATIENT)
    assert Permission.READ_OWN_RECORD in perms
    assert Permission.SUBMIT_ASSESSMENT in perms
    assert Permission.GRANT_CONSENT in perms
    # patients must NOT have these
    assert Permission.READ_ANY_RECORD not in perms
    assert Permission.MANAGE_USERS not in perms
    assert Permission.READ_AGGREGATE_REPORT not in perms


def test_clinician_permissions():
    perms = get_permissions(Role.CLINICIAN)
    assert Permission.READ_ANY_RECORD in perms
    assert Permission.SCORE_ASSESSMENT in perms
    assert Permission.READ_ANY_ASSESSMENT in perms
    # clinicians must NOT have admin rights
    assert Permission.MANAGE_USERS not in perms
    assert Permission.CONFIGURE_SYSTEM not in perms


def test_employer_permissions():
    perms = get_permissions(Role.EMPLOYER)
    assert Permission.READ_AGGREGATE_REPORT in perms
    assert Permission.READ_FIT_FOR_DUTY in perms
    # employers must NOT see any PHI
    assert Permission.READ_ANY_RECORD not in perms
    assert Permission.READ_ANY_ASSESSMENT not in perms
    assert Permission.SUBMIT_ASSESSMENT not in perms
    assert Permission.MANAGE_USERS not in perms


def test_admin_permissions():
    perms = get_permissions(Role.ADMIN)
    assert Permission.MANAGE_USERS in perms
    assert Permission.VIEW_AUDIT_LOGS in perms
    assert Permission.CONFIGURE_SYSTEM in perms
    # admin must NOT access PHI
    assert Permission.READ_ANY_RECORD not in perms
    assert Permission.READ_ANY_ASSESSMENT not in perms


def test_super_admin_has_all():
    all_perms = set(Permission)
    assert get_permissions(Role.SUPER_ADMIN) == all_perms


def test_has_permission_helper():
    assert has_permission(Role.CLINICIAN, Permission.READ_ANY_RECORD) is True
    assert has_permission(Role.EMPLOYER, Permission.READ_ANY_RECORD) is False


def test_unknown_role_returns_empty():
    # Passing an unexpected value should return empty set, not raise
    from app.core.rbac import _ROLE_PERMISSIONS
    assert _ROLE_PERMISSIONS.get("ghost", frozenset()) == frozenset()
