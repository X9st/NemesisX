"""Role-based access control: roles, permissions and the permission matrix.

Mirrors docs/02 §2.2. SYSTEM_ADMIN is global and implicitly holds every
permission; workspace-scoped roles are granted through ROLE_PERMISSIONS.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum


class Role(StrEnum):
    """System-wide and workspace-scoped roles."""

    SYSTEM_ADMIN = "SYSTEM_ADMIN"
    WORKSPACE_OWNER = "WORKSPACE_OWNER"
    REDTEAM_OPERATOR = "REDTEAM_OPERATOR"
    SECURITY_AUDITOR = "SECURITY_AUDITOR"


class Permission(StrEnum):
    """Fine-grained permission codes enforced by require_permission()."""

    # Workspace & membership
    WORKSPACE_READ = "workspace:read"
    WORKSPACE_UPDATE = "workspace:update"
    WORKSPACE_DELETE = "workspace:delete"
    WORKSPACE_MANAGE_MEMBERS = "workspace:manage_members"
    MEMBER_READ = "member:read"
    AUDIT_READ = "audit:read"
    # Assets
    ASSET_READ = "asset:read"
    ASSET_WRITE = "asset:write"
    # Secret vault (high-risk, audited)
    VAULT_MANAGE_SECRETS = "vault:manage_secrets"
    # Engagement / finding lifecycle (reserved for Milestones 2-3)
    ENGAGEMENT_CREATE_AND_RUN = "engagement:create_and_run"
    ENGAGEMENT_SWITCH_ACTIVE_MODE = "engagement:switch_active_mode"
    ENGAGEMENT_FORK_BRANCH = "engagement:fork_branch"
    FINDING_TRIAGE_STATUS = "finding:triage_status"
    PLAYBOOK_EXECUTE_RETEST = "playbook:execute_retest"
    EVIDENCE_EXPORT_RAW = "evidence:export_raw"
    # External extensions (skills, MCP servers, custom sandbox tools)
    EXTENSION_MANAGE = "extension:manage"


ALL_PERMISSIONS: frozenset[Permission] = frozenset(Permission)

_OPERATOR_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.WORKSPACE_READ,
        Permission.MEMBER_READ,
        Permission.ASSET_READ,
        Permission.ASSET_WRITE,
        Permission.ENGAGEMENT_CREATE_AND_RUN,
        Permission.ENGAGEMENT_SWITCH_ACTIVE_MODE,
        Permission.ENGAGEMENT_FORK_BRANCH,
        Permission.FINDING_TRIAGE_STATUS,
        Permission.PLAYBOOK_EXECUTE_RETEST,
        Permission.EVIDENCE_EXPORT_RAW,
        Permission.EXTENSION_MANAGE,
    }
)

_AUDITOR_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.WORKSPACE_READ,
        Permission.MEMBER_READ,
        Permission.AUDIT_READ,
        Permission.ASSET_READ,
        Permission.EVIDENCE_EXPORT_RAW,
    }
)

ROLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = {
    Role.WORKSPACE_OWNER: ALL_PERMISSIONS,
    Role.REDTEAM_OPERATOR: _OPERATOR_PERMISSIONS,
    Role.SECURITY_AUDITOR: _AUDITOR_PERMISSIONS,
}

WORKSPACE_ROLES: frozenset[Role] = frozenset(
    {Role.WORKSPACE_OWNER, Role.REDTEAM_OPERATOR, Role.SECURITY_AUDITOR}
)


def permissions_for(role: Role) -> frozenset[Permission]:
    """Return the effective permission set of a role."""
    if role is Role.SYSTEM_ADMIN:
        return ALL_PERMISSIONS
    return ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(role: Role, permission: Permission) -> bool:
    """Return True when the role grants the permission."""
    if role is Role.SYSTEM_ADMIN:
        return True
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


def is_workspace_role(role: Role) -> bool:
    """Return True for roles that can be assigned in workspace_members."""
    return role in WORKSPACE_ROLES
