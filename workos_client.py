"""WorkOS AuthKit + Organizations via a Sprites custom API connector.

Read this honestly: there is no native WorkOS connector in the setup
this was built for, so this module is a hand-written wrapper around
the public WorkOS REST API using only urllib, reached through a Sprites
custom API connector gateway (WORKOS_CONNECTION_ID): the gateway injects
the WorkOS API key as the Bearer credential, so no real WorkOS key lives
in this Sprite's environment. That is still a custom connector, not a
native one, stated in the README and in /api/evidence
(native_sprites_workos_connector: false).

Two honest limits of the gateway shape, both surfaced in /api/evidence
via operator-set flags until the dashboard side is fixed:
  * AuthKit code exchange needs client_secret in the request body. In
    gateway mode this module sends no secret (there is none on the
    Sprite); the connector must inject it, or WorkOS answers
    invalid_client and the callback reports that failure plainly.
  * Invitations need an API key with user_creds:read/write scopes. If
    the connector's key lacks them, lend fails with insufficient_scope
    and no key is put on the board (WORKOS_INVITATIONS_BLOCKED=1 labels
    this in evidence; unset it once the key has the scopes).

Why WorkOS is still the hero of this concept: a spare key IS an
organization membership. Lending a key sends a WorkOS invitation with a
role (cat-sitter, cleaner, guest...) and an expiry. Taking the key back
deactivates that membership, which per WorkOS revokes the member's
sessions for the organization and any pending invitations for their
email. Identity, role, invitation and revocation are the product; there
is no version of Keys Back without them.

Real mode (WORKOS_CLIENT_ID + WORKOS_CONNECTION_ID for the gateway, or
WORKOS_API_KEY for a direct key in the server environment):
  GET  /auth/login    -> 302 to AuthKit hosted login on api.workos.com
  GET  /auth/callback -> exchange the code server-side (client_secret is
                         the WorkOS API key: injected by the connector
                         gateway, or from the server environment only in
                         direct-key mode), verify the user, set a signed session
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

The API key is never sent to the browser or written to the audit log. In
gateway mode it never reaches this Sprite at all; in direct-key mode it
lives in this server's environment, so for production prefer the gateway
(or run Keys Back apart from the agent's own shell). See README
"Honest caveats".

Demo mode (no client id, or neither connection id nor API key): a
labelled local PIN stands in for the owner, and a person picker stands
in for key holders. /api/evidence always reports which mode is live.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_API_BASE = "https://api.workos.com"


def _env(*names: str) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def connection_id() -> str:
    """Sprites custom API connector id for WorkOS (not a secret key)."""
    return _env("WORKOS_CONNECTION_ID")


def gateway_mode() -> bool:
    """True when WorkOS is reached via the Sprites connector gateway,
    which injects the API key; no real key is in this environment."""
    return bool(connection_id()) and not api_key()


def api_base() -> str:
    override = os.environ.get("WORKOS_API_BASE", "").strip().rstrip("/")
    if override:
        return override
    if connection_id():
        gateway = (os.environ.get("GATEWAY_BASE", "").strip().rstrip("/")
                   or "http://sprite.internal/v1/gateway")
        return f"{gateway}/custom_api/{connection_id()}"
    return DEFAULT_API_BASE


def api_key() -> str:
    """WorkOS API key (also the AuthKit client_secret). Server env only;
    unset in gateway mode, where the connector holds the key."""
    return _env("WORKOS_API_KEY")


def client_id() -> str:
    return _env("WORKOS_CLIENT_ID")


def org_id() -> str:
    """The WorkOS organization that represents this house."""
    return _env("WORKOS_ORG_ID", "KEYS_BACK_ORG_ID")


def mode() -> str:
    """'workos' when the custom wrapper is configured (gateway connection
    or direct API key, plus client id), else 'demo' (PIN)."""
    return "workos" if client_id() and (api_key() or connection_id()) else "demo"


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


def auth_exchange_blocked() -> bool:
    """True while AuthKit code exchange cannot complete through the
    connector (Bearer injected, client_secret body field not)."""
    return _flag("WORKOS_AUTH_EXCHANGE_BLOCKED")


def known_blockers() -> list[str]:
    """Operator-labelled, verified blockers for /api/evidence. Set the
    env flag while the dashboard side is broken; unset it when fixed.
    Nothing here is guessed at request time."""
    blockers = []
    if _flag("WORKOS_INVITATIONS_BLOCKED"):
        blockers.append(
            "WorkOS invitations are blocked: the connector API key lacks "
            "the user_creds:write scope (create invitation returned 403 "
            "insufficient_scope; list needs user_creds:read). Lend fails "
            "plainly and no key is put on the board until the WorkOS API "
            "key in the connector is given those scopes.")
    if auth_exchange_blocked():
        blockers.append(
            "WorkOS sign-in callback is blocked: the connector gateway "
            "injects the Bearer key but not the client_secret body field "
            "AuthKit code exchange needs (exchange returned 400 "
            "invalid_client). The authorize redirect works; completing "
            "sign-in needs the connector to inject client_secret.")
    return blockers


def authorize_url(redirect_uri: str, state: str) -> str:
    """AuthKit hosted-login URL. Needs only the non-secret client id."""
    params = {
        "response_type": "code",
        "client_id": client_id(),
        "redirect_uri": redirect_uri,
        "provider": "authkit",
        "state": state,
    }
    # Browser-facing: never the sprite.internal gateway. Default to the
    # public WorkOS API host unless explicitly overridden.
    base = (os.environ.get("WORKOS_AUTHORIZE_BASE", "").strip().rstrip("/")
            or DEFAULT_API_BASE)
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
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (WorkOS API base from env)
            raw = resp.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        # Surface WorkOS's own code/message (e.g. insufficient_scope,
        # invalid_client) so failures are reported plainly, not as a
        # bare "HTTP Error 403".
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(
            f"WorkOS HTTP {exc.code}: {detail}") from exc


def _bearer() -> dict:
    # Gateway mode: send no credential at all; the Sprites connector
    # gateway injects the real Bearer key and strips anything we send.
    if gateway_mode():
        return {}
    return {"Authorization": f"Bearer {api_key()}"}


def exchange_code(code: str) -> dict:
    """Exchange an AuthKit authorization code for tokens, server-side.

    Direct-key mode sends client_secret from the server environment.
    Gateway mode has no secret on the Sprite to send: the connector must
    inject the client_secret body field, otherwise WorkOS answers
    invalid_client and the callback surfaces that error (labelled in
    evidence via WORKOS_AUTH_EXCHANGE_BLOCKED until fixed)."""
    payload = {
        "client_id": client_id(),
        "grant_type": "authorization_code",
        "code": code,
    }
    if api_key():
        payload["client_secret"] = api_key()
    return _request_json(f"{api_base()}/user_management/authenticate",
                         data=payload)


def fetch_userinfo(access_token: str) -> dict:
    """Verify who logged in via WorkOS userinfo (custom wrapper call).

    Unavailable in gateway mode: the gateway replaces Authorization with
    the connector's API key, so /user_management/me would not describe
    the signed-in user. The code-exchange response carries the user
    object, which the callback uses instead."""
    if gateway_mode():
        raise RuntimeError(
            "userinfo is unavailable through the connector gateway "
            "(Authorization is replaced with the API key); the exchange "
            "response user object is used instead")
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
        f"{api_base()}/user_management/invitations/"
        f"{urllib.parse.quote(str(invitation_id), safe='')}/revoke",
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
        f"{urllib.parse.quote(str(membership_id), safe='')}/deactivate",
        data={}, headers=_bearer(), method="PUT")


def assign_membership_roles(membership_id: str, role_slugs: list[str]) -> dict:
    """Put the spare key's roles on the membership: who they are to the
    house plus one role per room (role_slugs replaces the whole set).
    Needs Multiple Roles enabled in the WorkOS dashboard."""
    return _request_json(
        f"{api_base()}/user_management/organization_memberships/"
        f"{urllib.parse.quote(str(membership_id), safe='')}",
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
