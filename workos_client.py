"""WorkOS AuthKit + Organizations via a Sprites custom API connector.

Read this honestly: there is no native WorkOS connector in the setup
this was built for, so this module is a hand-written wrapper around
the public WorkOS REST API using only urllib. Nothing here goes through a
Sprites connector gateway and no credential is injected by Sprites. That
is the handicap of the WorkOS partner slot, stated in the README and in
/api/evidence (native_sprites_workos_connector: false).

Why WorkOS is still the hero of this concept: a spare key IS an
organization membership. Lending a key sends a WorkOS invitation with a
role (cat-sitter, cleaner, guest...) and an expiry. Taking the key back
deactivates that membership, which per WorkOS revokes the member's
sessions for the organization and any pending invitations for their
email. Identity, role, invitation and revocation are the product; there
is no version of Keys Back without them.

Real mode (WORKOS_API_KEY + WORKOS_CLIENT_ID set):
  GET  /auth/login    -> 302 to AuthKit hosted login on api.workos.com
  GET  /auth/callback -> exchange the code server-side (client_secret is
                         the WorkOS API key, from the server environment
                         only), verify the user, set a signed session
                         cookie. The session email is then matched to a
                         spare key (or the owner allowlist).
  Lend                -> POST /user_management/invitations
                         (email, organization_id, role_slug = who they are
                         to the house: cat-sitter/cleaner/guest/...,
                         expires_in_days 1-30) when WORKOS_ORG_ID is set.
                         An invitation carries one role, so the room roles
                         (room-cat, room-kitchen, ...; see policy.py) are
                         assigned to the membership as role_slugs when the
                         borrower picks the key up by signing in. Lending
                         again to someone whose WorkOS user we already know
                         assigns the full role list on lend instead, via
                         POST /user_management/organization_memberships
                         (which also reactivates a deactivated membership
                         with the new roles, per WorkOS docs).
  Take back / expiry  -> PUT /user_management/organization_memberships/
                         {id}/deactivate when a membership id is linked
                         (room roles then open nothing; sessions revoked),
                         else POST /user_management/invitations/{id}/revoke
                         for a still-pending invitation.

The API key is never sent to the browser or written to the audit log. It
does live in this server's environment, so for production run Keys Back
apart from the agent's own shell (separate service / secret manager) and
give the agent only the ask endpoint. See README "Honest caveats".

Demo mode (key/client id missing): a labelled local PIN stands in for the
owner, and a person picker stands in for key holders. /api/evidence
always reports which mode is live.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

DEFAULT_API_BASE = "https://api.workos.com"


def _env(*names: str) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def api_base() -> str:
    return (os.environ.get("WORKOS_API_BASE", DEFAULT_API_BASE).rstrip("/")
            or DEFAULT_API_BASE)


def api_key() -> str:
    """WorkOS API key (also the AuthKit client_secret). Server env only."""
    return _env("WORKOS_API_KEY")


def client_id() -> str:
    return _env("WORKOS_CLIENT_ID")


def org_id() -> str:
    """The WorkOS organization that represents this house."""
    return _env("WORKOS_ORG_ID", "KEYS_BACK_ORG_ID")


def mode() -> str:
    """'workos' when the custom wrapper is configured, else 'demo' (PIN)."""
    return "workos" if api_key() and client_id() else "demo"


def authorize_url(redirect_uri: str, state: str) -> str:
    """AuthKit hosted-login URL. Needs only the non-secret client id."""
    params = {
        "response_type": "code",
        "client_id": client_id(),
        "redirect_uri": redirect_uri,
        "provider": "authkit",
        "state": state,
    }
    base = os.environ.get("WORKOS_AUTHORIZE_BASE", api_base()).rstrip("/")
    return f"{base}/user_management/authorize?" + urllib.parse.urlencode(params)


def _request_json(url: str, *, data: dict | None = None, headers: dict | None = None,
                  method: str | None = None, timeout: float = 15.0) -> dict:
    body = None
    hdrs = {"Accept": "application/json", **(headers or {})}
    if data is not None:
        body = json.dumps(data).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url, data=body, headers=hdrs,
        method=method or ("POST" if data is not None else "GET"))
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (WorkOS API base from env)
        raw = resp.read().decode()
        return json.loads(raw) if raw else {}


def _bearer() -> dict:
    return {"Authorization": f"Bearer {api_key()}"}


def exchange_code(code: str) -> dict:
    """Exchange an AuthKit authorization code for tokens, server-side."""
    return _request_json(f"{api_base()}/user_management/authenticate", data={
        "client_id": client_id(),
        "client_secret": api_key(),
        "grant_type": "authorization_code",
        "code": code,
    })


def fetch_userinfo(access_token: str) -> dict:
    """Verify who logged in via WorkOS userinfo (custom wrapper call)."""
    return _request_json(
        f"{api_base()}/user_management/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )


def send_invitation(email: str, role_slug: str, expires_in_days: int) -> dict:
    """Lend a key in WorkOS terms: invite this email to the house org
    with this role. Invitations expire in 1-30 days (WorkOS limit), which
    is why Keys Back caps a lend at 30 days."""
    payload = {
        "email": email,
        "organization_id": org_id(),
        "role_slug": role_slug,
        "expires_in_days": max(1, min(30, int(expires_in_days))),
    }
    return _request_json(f"{api_base()}/user_management/invitations",
                         data=payload, headers=_bearer())


def revoke_invitation(invitation_id: str) -> dict:
    """Take back a key that was never picked up."""
    return _request_json(
        f"{api_base()}/user_management/invitations/{invitation_id}/revoke",
        data={}, headers=_bearer())


def deactivate_membership(membership_id: str) -> dict:
    """Take the key back: deactivate the organization membership.

    WorkOS: this sets the membership inactive, revokes the user's
    sessions for that organization, and revokes pending invitations for
    their email. The record stays, so the owner can see who used to hold
    a key and lend to them again later.
    """
    return _request_json(
        f"{api_base()}/user_management/organization_memberships/"
        f"{membership_id}/deactivate",
        data={}, headers=_bearer(), method="PUT")


def assign_membership_roles(membership_id: str, role_slugs: list[str]) -> dict:
    """Put the spare key's roles on the membership: who they are to the
    house plus one role per room (role_slugs replaces the whole set).
    Needs Multiple Roles enabled in the WorkOS dashboard."""
    return _request_json(
        f"{api_base()}/user_management/organization_memberships/"
        f"{membership_id}",
        data={"role_slugs": list(role_slugs)}, headers=_bearer(),
        method="PUT")


def create_membership(user_id: str, role_slugs: list[str]) -> dict:
    """Assign the key's roles on lend to a borrower we already know.
    WorkOS: creating a membership for an inactive one reactivates it with
    exactly these roles, which is how a returning cat sitter gets a fresh
    spare key without a new invitation."""
    return _request_json(
        f"{api_base()}/user_management/organization_memberships",
        data={"user_id": user_id, "organization_id": org_id(),
              "role_slugs": list(role_slugs)},
        headers=_bearer())


def find_membership(user_id: str) -> dict | None:
    """This user's membership in the house org, if any."""
    if not user_id or not org_id():
        return None
    query = urllib.parse.urlencode(
        {"user_id": user_id, "organization_id": org_id()})
    result = _request_json(
        f"{api_base()}/user_management/organization_memberships?{query}",
        headers=_bearer())
    for membership in result.get("data", []):
        if membership.get("organization_id") == org_id():
            return membership
    return None


def find_membership_id(user_id: str) -> str | None:
    membership = find_membership(user_id)
    return membership.get("id") if membership else None


def owner_allowed(email: str | None) -> bool:
    """Only allowlisted WorkOS users are the house owner. Everyone else
    who logs in is, at most, a key holder matched by email."""
    allow = [e.strip().lower()
             for e in _env("KEYS_BACK_OWNER_EMAILS").split(",") if e.strip()]
    if not allow:
        return False
    return bool(email) and email.strip().lower() in allow
