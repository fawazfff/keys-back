#!/usr/bin/env python3
"""Keys Back — lend a spare key, and your agent takes it back itself.

Your personal agent lives on a Fly Sprite and keeps the house manual:
door code, Wi-Fi, how the cat is fed, which plants get watered. When you
go away you lend a spare key to the cat sitter, the cleaner, a guest —
only the rooms they need, only until Sunday. They sign in with WorkOS,
ask the agent, and it answers for their rooms and no others. On Monday
the agent takes the key back itself: the WorkOS organization membership
is deactivated, their sessions are revoked, and the board shows the key
back on its hook with a dated audit line as proof.

Everyone has lent access they never took back: the ex-roommate who still
has the Wi-Fi and alarm code, the cleaner from two years ago, the sitter
with a photo of your door code. Keys Back makes every lend expire by
itself.

It also carries the integrated Last Price fee haggle (haggle.py): Rosa,
the house manager, sets the cleaning fee / deposit at $120, you haggle
her down (a good argument lands around $95; Deepgram voice when the
connector is live, typed haggle as a labelled demo fallback), and DEAL
locks the agreed fee onto the key board and into the house notebook. Her
floor is guarded in code and never sent to the client. Keys Back shares
its Sprite with the standalone Last Price game, which the shared launcher
proxies at /last-price; this app's own paths stay root-relative.

Honest scope: seeded demo house, invented codes, labelled everywhere.
WorkOS is reached through a Sprites custom API connector, a small
hand-written wrapper (workos_client.py); there is no native WorkOS
connector in this setup. See README.

Python stdlib only. Run:  python3 app.py   (PORT env, default 8080)
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import haggle
import policy
import workos_client

BASE = Path(__file__).resolve().parent

# Real photographs, self-hosted under photos/ (never hotlinked). All four
# are Pexels License (free to use); credits live in photos/CREDITS.md,
# the evidence JSON and README, not in the visible UI. The whitelist below is the only static-file route: no directory
# listing, no path traversal.
PHOTOS = {
    "hotel-key-rack.webp": {
        "author": "Alex Gonzo",
        "source": "https://www.pexels.com/photo/a-row-of-bells-hanging-on-a-wooden-shelf-27101225/",
        "license": "Pexels License (free to use)",
        "alt": "Brass hotel keys with gold tassels hanging in numbered "
               "wooden pigeonholes, rooms 115 to 129",
    },
    "handing-over-keys.webp": {
        "author": "Alena Darmel",
        "source": "https://www.pexels.com/photo/a-person-giving-a-bundle-of-keys-to-another-person-7642000/",
        "license": "Pexels License (free to use)",
        "alt": "One person handing a small bunch of house keys into "
               "another person's open hand",
    },
    "key-pegboard.webp": {
        "author": "halilibrahimxq",
        "source": "https://www.pexels.com/photo/a-variety-of-keys-hanging-on-hooks-18101862/",
        "license": "Pexels License (free to use)",
        "alt": "Rows of spare keys hanging on numbered hooks on a "
               "pegboard wall, in warm sunlight",
    },
    "key-in-door.webp": {
        "author": "Henry Acevedo",
        "source": "https://www.pexels.com/photo/key-in-door-20270229/",
        "license": "Pexels License (free to use)",
        "alt": "A key left in the lock of a wooden door, with a second "
               "key hanging from its ring",
    },
}


def _env(*names: str, default: str = "") -> str:
    for name in names:
        if os.environ.get(name):
            return os.environ[name]
    return default


DATA_DIR = Path(_env("KEYS_BACK_DATA_DIR", default=str(BASE / "data")))
DEMO_PIN = _env("KEYS_BACK_PIN", default="2468")
SECRET = _env("KEYS_BACK_SECRET") or secrets.token_hex(32)
MAX_LEND_DAYS = 30  # WorkOS invitations expire in 1-30 days


def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


LOCAL_FALLBACK = ("Local fallback (labelled): rooms kept on this board "
                  "only, no WorkOS call made")


def _role_fields(role: str, resources: list[str], assignment: str) -> dict:
    return {"workos_user_id": None,
            "workos_borrower_role": policy.workos_role_slug(role),
            "workos_room_roles": policy.workos_room_roles(resources),
            "workos_role_assignment": assignment}


def seed_keys(today: dt.date) -> list[dict]:
    """The invented demo house, dated relative to first boot so the board
    always shows one key out, one coming, and two already back."""
    def d(offset: int) -> str:
        return (today + dt.timedelta(days=offset)).isoformat()
    return [
        {"id": "key-maya", "person": "Maya R.", "email": "maya@example.com",
         "role": "cat_sitter", "resources": policy.ROLE_PRESETS["cat_sitter"],
         "starts_on": d(-1), "ends_on": d(2), "status": "lent",
         "note": "Away for the weekend. Miso, plants, help yourself to tea.",
         "workos_invitation_id": None, "workos_membership_id": None,
         "workos_action": "seeded demo key", "created_by": "owner (seed)",
         **_role_fields("cat_sitter", policy.ROLE_PRESETS["cat_sitter"],
                        LOCAL_FALLBACK + " (seeded demo key)")},
        {"id": "key-leo", "person": "Leo P.", "email": "leo@example.com",
         "role": "cleaner", "resources": policy.ROLE_PRESETS["cleaner"],
         "starts_on": d(3), "ends_on": d(3), "status": "lent",
         "note": "Thursday clean, 10am. Bathroom and kitchen.",
         "workos_invitation_id": None, "workos_membership_id": None,
         "workos_action": "seeded demo key", "created_by": "owner (seed)",
         **_role_fields("cleaner", policy.ROLE_PRESETS["cleaner"],
                        LOCAL_FALLBACK + " (seeded demo key)")},
        {"id": "key-priya", "person": "Priya S.", "email": "priya@example.com",
         "role": "guest", "resources": policy.ROLE_PRESETS["guest"],
         "starts_on": d(-6), "ends_on": d(-4), "status": "expired",
         "note": "Crashed after the late train.",
         "workos_invitation_id": None, "workos_membership_id": None,
         "workos_action": "seeded demo key, already back",
         "created_by": "owner (seed)",
         **_role_fields("guest", policy.ROLE_PRESETS["guest"],
                        LOCAL_FALLBACK + " (seeded demo key, already back)")},
        {"id": "key-tom", "person": "Tom W.", "email": "tom@example.com",
         "role": "flatmate", "resources": policy.ROLE_PRESETS["flatmate"],
         "starts_on": d(-90), "ends_on": d(30), "status": "revoked",
         "note": "Moved out. Key taken back early, Wi-Fi password changed.",
         "workos_invitation_id": None, "workos_membership_id": None,
         "workos_action": "seeded demo key, taken back early",
         "created_by": "owner (seed)",
         **_role_fields("flatmate", policy.ROLE_PRESETS["flatmate"],
                        LOCAL_FALLBACK + " (seeded demo key, taken back early)")},
    ]


class KeysBack:
    """House manual + key board + expiry sweep + audit log, on disk.

    Persistence is the point of the Sprite: the board, the clock offset
    and the append-only audit log survive sleeps and restarts, and the
    expiry sweep runs on every read, so a key whose end date passed while
    the Sprite slept is taken back at the next wake, not forgotten.
    """

    def __init__(self, data_dir: Path = DATA_DIR):
        self.data_dir = Path(data_dir)
        self.lock = threading.Lock()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.audit_path = self.data_dir / "audit.jsonl"
        self.state_path = self.data_dir / "house.json"
        self.state = self._load_state()

    # ---------- persistence ----------
    def _load_state(self) -> dict:
        if self.state_path.exists():
            try:
                state = json.loads(self.state_path.read_text())
                if isinstance(state, dict) and isinstance(state.get("keys"), list):
                    # Drop/repair malformed keys: one bad record on disk
                    # must not 500 the whole board forever.
                    clean = []
                    for key in state["keys"]:
                        if not isinstance(key, dict):
                            continue
                        if key.get("role") not in policy.ROLE_PRESETS:
                            key["role"] = "custom"
                        key["resources"] = [r for r in key.get("resources", [])
                                            if r in policy.RESOURCES
                                            and r not in policy.NEVER_LENT] \
                            if isinstance(key.get("resources"), list) else []
                        for field, fallback in (
                                ("id", "key-" + uuid.uuid4().hex[:10]),
                                ("person", "Someone"), ("email", ""),
                                ("starts_on", dt.date.today().isoformat()),
                                ("ends_on", dt.date.today().isoformat()),
                                ("status", "lent"), ("note", ""),
                                ("workos_action", ""), ("created_by", "")):
                            if not isinstance(key.get(field), str) or not key[field]:
                                key[field] = fallback
                        if key["status"] not in ("lent", "expired", "revoked"):
                            key["status"] = "lent"
                        try:
                            dt.date.fromisoformat(key["starts_on"])
                            dt.date.fromisoformat(key["ends_on"])
                        except ValueError:
                            continue
                        clean.append(key)
                    state["keys"] = clean
                    state.setdefault("house_name", "14 Maple Terrace (demo house)")
                    state.setdefault("owner_name", "Sam (owner)")
                    if not isinstance(state.get("clock_offset_days"), int) \
                            or isinstance(state.get("clock_offset_days"), bool):
                        state["clock_offset_days"] = 0
                    state["clock_offset_days"] = max(
                        -365, min(3650, state["clock_offset_days"]))
                    state.setdefault("clock_offset_days", 0)
                    state.setdefault("last_take_back", None)
                    lp = state.get("last_price")
                    if not (isinstance(lp, dict)
                            and isinstance(lp.get("price"), (int, float))
                            and lp.get("status") in ("haggling", "deal", "closed")
                            # A haggle persisted before the fee moved to
                            # dollars (different opening/floor) is reset
                            # rather than shown in the wrong currency.
                            and lp.get("start_price") == haggle.START_PRICE
                            and lp.get("floor_price") == haggle.FLOOR_PRICE):
                        state["last_price"] = haggle.new_fee()
                    else:  # backfill fields added after first boot
                        for field, value in haggle.new_fee().items():
                            lp.setdefault(field, value)
                        lp["price"] = haggle.guard_price(
                            lp, lp["price"]) if isinstance(
                                lp.get("floor_price"), (int, float)) else lp["price"]
                        if not isinstance(lp.get("history"), list):
                            lp["history"] = []
                        if not isinstance(lp.get("used_categories"), dict):
                            lp["used_categories"] = {}
                        for f in ("patience", "round"):
                            if not isinstance(lp.get(f), (int, float)):
                                lp[f] = 100 if f == "patience" else 0
                    for key in state["keys"]:  # backfill pre-role-map keys
                        for field, value in _role_fields(
                                key.get("role", "custom"),
                                key.get("resources", []),
                                LOCAL_FALLBACK).items():
                            key.setdefault(field, value)
                    return state
            except ValueError:
                pass  # corrupt state: reseed; audit log is the record
        state = {"house_name": "14 Maple Terrace (demo house)",
                 "owner_name": "Sam (owner)",
                 "clock_offset_days": 0,
                 "last_take_back": None,
                 "last_price": haggle.new_fee(),
                 "keys": seed_keys(dt.date.today())}
        self.state = state
        self._save_state()
        return state

    def _save_state(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1))
        tmp.replace(self.state_path)

    def audit(self, event: str, actor: str, detail: str,
              key: dict | None = None) -> dict:
        entry = {"ts": iso_now(), "event": event, "actor": actor,
                 "mode": workos_client.mode(), "detail": detail,
                 "key_id": (key or {}).get("id", ""),
                 "person": (key or {}).get("person", "")}
        with open(self.audit_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return entry

    def audit_count(self) -> int:
        if not self.audit_path.exists():
            return 0
        with open(self.audit_path, encoding="utf-8") as fh:
            return sum(1 for _ in fh)

    def audit_entries(self, limit: int = 50) -> list[dict]:
        if limit <= 0 or not self.audit_path.exists():
            return []
        out = []
        for line in self.audit_path.read_text(encoding="utf-8").splitlines()[-limit:]:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return list(reversed(out))

    # ---------- clock ----------
    def today(self) -> dt.date:
        return dt.date.today() + dt.timedelta(
            days=int(self.state.get("clock_offset_days", 0)))

    def advance_clock(self, days: int, actor: str) -> dict:
        """Demo time travel, owner-only and audit-logged, so a judge can
        watch Sunday's key come back on Monday without waiting."""
        if days < 1 or days > 31:
            return {"error": "Advance 1-31 days at a time."}
        with self.lock:
            self.state["clock_offset_days"] = int(
                self.state.get("clock_offset_days", 0)) + days
            taken = self._sweep_locked(actor)
            self._save_state()
            self.audit("clock_advanced", actor,
                       f"demo clock +{days}d to {self.today().isoformat()}; "
                       f"{len(taken)} key(s) taken back by expiry")
            return {"today": self.today().isoformat(),
                    "taken_back": [t["person"] for t in taken],
                    "taken_back_details": taken}

    # ---------- keys ----------
    def _workos_take_back(self, key: dict) -> str:
        """Deactivate/revoke in WorkOS when ids are linked. Returns a
        plain record of what actually happened; failures are reported,
        never hidden, and the local key still closes."""
        room_roles = ", ".join(
            key.get("workos_room_roles")
            or policy.workos_room_roles(key.get("resources", []))) or "none"
        if workos_client.mode() != "workos":
            return (f"{LOCAL_FALLBACK}; room roles ({room_roles}) were "
                    "never assigned in WorkOS")
        try:
            if key.get("workos_membership_id"):
                workos_client.deactivate_membership(key["workos_membership_id"])
                return ("WorkOS membership deactivated, so the room roles "
                        f"({room_roles}) open nothing now and that person's "
                        "sign-ins for the house were revoked")
            if key.get("workos_invitation_id"):
                workos_client.revoke_invitation(key["workos_invitation_id"])
                return ("WorkOS invitation revoked (key never picked up); "
                        f"room roles ({room_roles}) were never assigned")
            return (f"{LOCAL_FALLBACK}: no WorkOS membership/invitation "
                    "linked to this key, so the room roles "
                    f"({room_roles}) were closed on this board only")
        except Exception as exc:  # WorkOS unreachable: say so plainly
            return (f"WorkOS take-back failed ({exc}); key closed on this "
                    "board, WorkOS retry still needed")

    def _sweep_locked(self, actor: str = "agent") -> list[dict]:
        """The hero moment: take back every key whose time is up, by
        itself. Idempotent: a key transitions to expired exactly once,
        with one audit line, a KEY BACK stamp on the board, and a
        last_take_back record so the page can show what the agent did
        while nobody was watching (e.g. while the Sprite slept)."""
        today = self.today().isoformat()
        taken = []
        for key in self.state["keys"]:
            if key.get("status") == "lent" and today > key["ends_on"]:
                key["status"] = "expired"
                key["workos_action"] = self._workos_take_back(key)
                detail = {"key_id": key["id"], "person": key["person"],
                          "email": key["email"],
                          "role_label": policy.ROLE_LABELS[key["role"]],
                          "ends_on": key["ends_on"], "stamp": "KEY BACK",
                          "reason": "time_up",
                          "workos_action": key["workos_action"]}
                taken.append(detail)
                extra = ("" if key["workos_action"].startswith(
                    LOCAL_FALLBACK) else f" {key['workos_action']}")
                self.audit("key_expired_taken_back", actor,
                           f"KEY BACK: {key['person']}'s "
                           f"{policy.ROLE_LABELS[key['role']]} spare key "
                           f"ended {key['ends_on']}; the agent took it back "
                           f"itself.{extra}", key)
        if taken:
            self.state["last_take_back"] = {
                "board_date": today, "reason": "time_up", "keys": taken}
            self._save_state()
        return taken

    def board(self) -> dict:
        with self.lock:
            self._sweep_locked()
            today = self.today().isoformat()
            keys = []
            for key in self.state["keys"]:
                status_now = policy.key_status(key, today)
                keys.append({**key,
                             "status_now": status_now,
                             "stamp": ("KEY BACK" if status_now in
                                       ("expired", "revoked") else None),
                             "role_label": policy.ROLE_LABELS[key["role"]],
                             "workos_borrower_role": key.get(
                                 "workos_borrower_role")
                                 or policy.workos_role_slug(key["role"]),
                             "workos_room_roles": key.get("workos_room_roles")
                                 or policy.workos_room_roles(key["resources"]),
                             "resource_labels": [policy.RESOURCES[r]["label"]
                                                 for r in key["resources"]]})
            order = {"active": 0, "scheduled": 1, "expired": 2, "revoked": 3}
            keys.sort(key=lambda k: (order[k["status_now"]], k["ends_on"]))
            return {"house_name": self.state["house_name"],
                    "owner_name": self.state["owner_name"],
                    "today": today,
                    "clock_offset_days": int(self.state.get("clock_offset_days", 0)),
                    "keys": keys,
                    "last_take_back": self.state.get("last_take_back"),
                    "last_price": self._last_price_view_locked(),
                    "keys_out": sum(1 for k in keys if k["status_now"] == "active"),
                    "keys_back": sum(1 for k in keys
                                     if k["status_now"] in ("expired", "revoked"))}

    def find_key(self, email: str | None) -> dict | None:
        """The most relevant key for an email: active first, then the
        latest scheduled/returned one, so refusals can name the reason."""
        if not email:
            return None
        today = self.today().isoformat()
        matches = [k for k in self.state["keys"]
                   if k["email"].lower() == email.strip().lower()]
        if not matches:
            return None
        rank = {"active": 0, "scheduled": 1, "expired": 2, "revoked": 3}
        matches.sort(key=lambda k: (rank[policy.key_status(k, today)],
                                    k["ends_on"]))
        return matches[0]

    def lend(self, person, email, role, resources,
             starts_on, ends_on, note, actor: str) -> tuple[int, dict]:
        if resources is None:
            resources = []
        if not all(isinstance(v, str) for v in
                   (person, email, role, starts_on, ends_on)) \
                or not isinstance(resources, list) \
                or not all(isinstance(r, str) for r in resources) \
                or not (note is None or isinstance(note, str)):
            return 400, {"error": "That lend form arrived mangled. "
                                  "Name, email, rooms and dates, plainly."}
        resources = list(dict.fromkeys(resources))  # dedupe, keep order
        person = " ".join(person.split())[:60]
        email = email.strip().lower()[:254]
        if not person:
            return 400, {"error": "Whose key is it? Add a name."}
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) \
                or ".." in email or email.split("@")[-1].startswith((".", "-")) \
                or email.split("@")[-1].endswith((".", "-")):
            return 400, {"error": "That email does not look like an email. "
                                  "WorkOS sends the invitation there."}
        try:
            start = dt.date.fromisoformat(starts_on)
            end = dt.date.fromisoformat(ends_on)
        except ValueError:
            return 400, {"error": "Dates must be YYYY-MM-DD."}
        problem = policy.validate_lend(role, resources, starts_on, ends_on)
        if problem:
            return 400, {"error": problem}
        if end < self.today():
            return 400, {"error": "That key would already be back: its last "
                                  "day has passed. Pick a last day from "
                                  "today onwards."}
        if start < self.today():
            return 400, {"error": "That key would already be out: its first "
                                  "day has passed. Pick a first day from "
                                  "today onwards, so nobody gets in earlier "
                                  "than you meant."}
        if (end - start).days + 1 > MAX_LEND_DAYS:
            return 400, {"error": f"A spare key runs at most {MAX_LEND_DAYS} days "
                                  "(WorkOS invitations expire in 1-30 days). "
                                  "Lend it again if they are staying longer."}
        if (end - self.today()).days > MAX_LEND_DAYS:
            return 400, {"error": "A spare key can be lent at most "
                                  f"{MAX_LEND_DAYS} days ahead (WorkOS "
                                  "invitations expire in 1-30 days). Lend "
                                  "it nearer the day."}
        # One live key per person for overlapping dates: a duplicate lend
        # is refused plainly here, not by leaking WorkOS's raw
        # "email already invited" error as a 502.
        with self.lock:
            clash = next((k for k in self.state["keys"]
                          if k["email"].lower() == email
                          and k.get("status") == "lent"
                          and k["starts_on"] <= ends_on
                          and k["ends_on"] >= starts_on
                          and k["ends_on"] >= self.today().isoformat()),
                         None)
        if clash is not None:
            return 409, {"error": f"{clash['person']} already holds a spare "
                                  f"key for {clash['starts_on']} to "
                                  f"{clash['ends_on']}. Take that key back "
                                  "first, or pick dates that do not overlap."}
        if workos_client.mode() == "workos":
            # WorkOS holds one live invitation per email for the house,
            # so even a non-overlapping next stay (weekly cleaner, a
            # guest coming back) cannot be invited until the first key
            # comes back. Say that here, plainly, instead of letting
            # WorkOS refuse it after the form is filled in.
            with self.lock:
                invited = next((k for k in self.state["keys"]
                                if k["email"].lower() == email
                                and k.get("status") == "lent"
                                and k.get("workos_invitation_id")
                                and not k.get("workos_user_id")
                                and k["ends_on"] >= self.today().isoformat()),
                               None)
            if invited is not None:
                return 409, {"error": f"{invited['person']} already has a "
                                      f"spare key out for "
                                      f"{invited['starts_on']} to "
                                      f"{invited['ends_on']}, and WorkOS "
                                      "keeps one live invitation per person "
                                      "for this house. Lend the next stay "
                                      "after that key comes back."}
        borrower_role = policy.workos_role_slug(role)
        room_roles = policy.workos_room_roles(resources)
        all_roles = policy.workos_roles_for_key(role, resources)
        key = {"id": "key-" + uuid.uuid4().hex[:10], "person": person,
               "email": email, "role": role, "resources": list(resources),
               "starts_on": starts_on, "ends_on": ends_on, "status": "lent",
               "note": (note or "").strip()[:200],
               "workos_invitation_id": None, "workos_membership_id": None,
               "workos_action": "", "created_by": actor,
               **_role_fields(role, resources, LOCAL_FALLBACK)}
        # Lend in WorkOS first when configured, so a failed invitation or
        # role assignment does not leave a key on the board that nobody
        # can pick up.
        if workos_client.mode() == "workos" and workos_client.org_id():
            known = next((k for k in self.state["keys"]
                          if k["email"].lower() == email
                          and k.get("workos_user_id")), None)
            try:
                if known is not None:
                    # Returning borrower (the cat sitter is back): assign
                    # who-they-are + room roles to their membership now.
                    # WorkOS reactivates a deactivated membership with
                    # exactly these roles.
                    membership = workos_client.create_membership(
                        known["workos_user_id"], all_roles)
                    key["workos_user_id"] = known["workos_user_id"]
                    key["workos_membership_id"] = membership.get("id")
                    key["workos_role_assignment"] = (
                        "WorkOS roles assigned on lend: "
                        + ", ".join(all_roles))
                    key["workos_action"] = (
                        f"WorkOS membership roles assigned for {email}: "
                        + ", ".join(all_roles))
                else:
                    # New borrower: the invitation carries who they are
                    # (one role); room roles are assigned to the
                    # membership when they pick the key up by signing in.
                    invite = workos_client.send_invitation(
                        email, borrower_role,
                        expires_in_days=(end - self.today()).days + 1)
                    key["workos_invitation_id"] = invite.get("id")
                    key["workos_role_assignment"] = (
                        "WorkOS invitation sent with role "
                        f"{borrower_role}; room roles "
                        f"({', '.join(room_roles)}) are assigned to their "
                        "membership when they sign in and pick the key up")
                    key["workos_action"] = key["workos_role_assignment"]
            except Exception as exc:
                if "already invited" in str(exc).lower() or \
                        "email_already" in str(exc).lower():
                    return 409, {"error": f"{email} already has a WorkOS "
                                          "invitation for this house. Take "
                                          "their current key back first, or "
                                          "lend once that invitation is "
                                          "revoked."}
                return 502, {"error": "WorkOS lend failed, key not lent: "
                                      f"{exc}"}
        elif workos_client.mode() == "workos":
            key["workos_action"] = (
                f"{LOCAL_FALLBACK}: WorkOS sign-in is configured but "
                "WORKOS_ORG_ID is unset, so no invitation was sent and "
                f"the room roles ({', '.join(room_roles)}) live on this "
                "board only")
            key["workos_role_assignment"] = key["workos_action"]
        else:
            key["workos_action"] = (
                f"{LOCAL_FALLBACK} (demo mode): no invitation sent; in "
                f"real mode {borrower_role} goes on the invitation and "
                f"{', '.join(room_roles)} on their membership")
            key["workos_role_assignment"] = key["workos_action"]
        with self.lock:
            self._sweep_locked()
            self.state["last_take_back"] = None  # new lend, new story
            self.state["keys"].append(key)
            self._save_state()
            extra = ("" if key["workos_action"].startswith(LOCAL_FALLBACK)
                     else f" {key['workos_action']}")
            rooms = ", ".join(policy.RESOURCES[r]["label"]
                              for r in key["resources"])
            self.audit("key_lent", actor,
                       f"{person} ({policy.ROLE_LABELS[role]}) "
                       f"{starts_on} to {ends_on}: {rooms}.{extra}",
                       key)
        return 201, {"key": {**key, "status_now": policy.key_status(
            key, self.today().isoformat())}}

    def take_back(self, key_id: str, actor: str) -> tuple[int, dict]:
        with self.lock:
            self._sweep_locked()
            key = next((k for k in self.state["keys"] if k["id"] == key_id), None)
            if key is None:
                return 404, {"error": "No such key on the board."}
            if key.get("status") in ("expired", "revoked"):
                return 409, {"error": f"That key is already back ({key['status']})."}
            key["status"] = "revoked"
            key["workos_action"] = self._workos_take_back(key)
            self.state["last_take_back"] = {
                "board_date": self.today().isoformat(),
                "reason": "taken_early",
                "keys": [{"key_id": key["id"], "person": key["person"],
                          "email": key["email"],
                          "role_label": policy.ROLE_LABELS[key["role"]],
                          "ends_on": key["ends_on"], "stamp": "KEY BACK",
                          "reason": "taken_early",
                          "workos_action": key["workos_action"]}]}
            self._save_state()
            extra = ("" if key["workos_action"].startswith(LOCAL_FALLBACK)
                     else f" {key['workos_action']}")
            self.audit("key_taken_back_early", actor,
                       f"KEY BACK: {key['person']}'s spare key taken back "
                       f"early, before {key['ends_on']}.{extra}", key)
            return 200, {"key": {**key, "status_now": "revoked"}}

    def link_sign_in(self, email: str, user_id: str) -> dict:
        """Borrower picked their key up: match the WorkOS sign-in to the
        spare key and assign its roles (who they are + one per room) to
        their membership. A key whose time is already up gets nothing:
        signing in after take-back must not resurrect it."""
        with self.lock:
            self._sweep_locked()
            key = self.find_key(email)
            if key is None or not user_id:
                return {"linked": False, "reason": "no spare key for email"}
            status = policy.key_status(key, self.today().isoformat())
            if status in ("expired", "revoked"):
                self.audit("workos_roles_not_assigned", email,
                           f"signed in after the key came back ({status}); "
                           "no room roles assigned", key)
                return {"linked": False, "reason": f"key already {status}"}
            key["workos_user_id"] = user_id
            roles = policy.workos_roles_for_key(key["role"],
                                                key["resources"])
            try:
                membership_id = (key.get("workos_membership_id")
                                 or workos_client.find_membership_id(user_id))
                if not membership_id:
                    raise RuntimeError("no WorkOS membership found for "
                                       "this sign-in yet")
                workos_client.assign_membership_roles(membership_id, roles)
            except Exception as exc:
                key["workos_role_assignment"] = (
                    f"{LOCAL_FALLBACK}: WorkOS room-role assignment "
                    f"failed ({exc}); the agent still answers only for "
                    "the rooms on this key")
                self._save_state()
                self.audit("workos_room_roles_failed", email,
                           key["workos_role_assignment"], key)
                return {"linked": True, "roles_assigned": False,
                        "reason": str(exc)}
            key["workos_membership_id"] = membership_id
            key["workos_borrower_role"] = policy.workos_role_slug(key["role"])
            key["workos_room_roles"] = policy.workos_room_roles(
                key["resources"])
            key["workos_role_assignment"] = (
                "WorkOS roles assigned on pickup: " + ", ".join(roles))
            self._save_state()
            self.audit("workos_room_roles_assigned", email,
                       f"{key['person']} picked the key up; WorkOS roles "
                       f"assigned: {', '.join(roles)}", key)
            return {"linked": True, "roles_assigned": True, "roles": roles}

    def ask(self, email: str | None, is_owner: bool, question) -> dict:
        question = str(question or "")[:500]
        """The agent answers from the house manual, filtered by the key
        the asker actually holds right now."""
        with self.lock:
            self._sweep_locked()
            if re.search(r"\b(leave|return|drop off|hand back)\b.*\bkey\b",
                         question.lower()):
                return {"answer": "The agent takes your access back "
                                  "itself after your key's last day. "
                                  "For the physical key, ask the owner "
                                  "where to leave it — that part is "
                                  "not in this house manual.",
                        "resource": None, "allowed": False}
            resource = policy.classify_question(question)
            if resource is None:
                if re.search(r"\bdogs?\b", question.lower()):
                    return {"answer": "No dog notes in this house manual — "
                                      "it keeps Miso the cat's feeding "
                                      "times, plus door, Wi-Fi, kitchen, "
                                      "plants, bathroom and heating. Ask "
                                      "the owner where the dog things live.",
                            "resource": None, "allowed": False}
                return {"answer": "I don't have a note on that in the house "
                                  "manual — it keeps door, Wi-Fi, cat, "
                                  "kitchen, plants, bathroom and heating. "
                                  "Ask the owner about that one, or ask me "
                                  "about one of those.",
                        "resource": None, "allowed": False}
            label = policy.RESOURCES[resource]["label"]
            if is_owner:
                self.audit("agent_answered", "owner", f"owner asked: {label}")
                return {"answer": policy.RESOURCES[resource]["note"],
                        "resource": resource, "allowed": True,
                        "reason": "You own the house."}
            key = self.find_key(email)
            allowed, reason = policy.can_access(
                key, resource, self.today().isoformat())
            who = key["person"] if key else (email or "stranger")
            self.audit("agent_answered" if allowed else "agent_refused",
                       who, f"asked about {label}: {reason}", key)
            if allowed:
                return {"answer": policy.RESOURCES[resource]["note"],
                        "resource": resource, "allowed": True, "reason": reason}
            return {"answer": f"Sorry — {reason}", "resource": resource,
                    "allowed": False, "reason": reason}

    # ---------- Last Price fee haggle ----------
    def _last_price_view_locked(self) -> dict:
        """Client-safe haggle state for the board: agreed/current fee,
        never Rosa's floor. Voice labelling is honest about which input
        is live right now."""
        view = haggle.public_view(self.state["last_price"])
        view["deepgram_configured"] = deepgram_configured()
        view["deepgram_voice_blocked"] = deepgram_voice_blocked()
        view["voice_mode"] = (
            "deepgram_live" if deepgram_configured()
            and not deepgram_voice_blocked() else "typed_demo_fallback")
        if deepgram_voice_blocked():
            view["voice_note"] = DEEPGRAM_BLOCKED_NOTE
        view["typed_haggle"] = "labelled demo fallback"
        view["standalone_path"] = "/last-price"
        return view

    def _record_last_price_deal_locked(self, result: dict, actor: str) -> None:
        """DEAL locks the agreed fee: it is already in persisted state
        (house.json via _save_state); this writes the dated notebook line
        that proves it, exactly once per deal."""
        game = self.state["last_price"]
        if result.get("status") != "deal" or game.get("_deal_recorded"):
            return
        game["_deal_recorded"] = True
        self.audit("last_price_deal", actor,
                   f"DEAL locked: Rosa (house manager) agreed the "
                   f"cleaning fee/deposit at ${result['price']:,} "
                   f"(opened at ${result['start_price']:,}, saved "
                   f"${result['start_price'] - result['price']:,}); "
                   "agreed fee recorded on the key board")

    def haggle_fee(self, text: str, actor: str,
                   input_mode: str = "typed_demo_fallback") -> tuple[int, dict]:
        """One haggle round with Rosa over the cleaning fee/deposit."""
        text = str(text or "")[:2000]
        actor = str(actor or "guest").strip()[:40] or "guest"
        with self.lock:
            self._sweep_locked()
            result = haggle.haggle(self.state["last_price"], text, actor)
            if not result.get("ok"):
                status = 400 if not (text or "").strip() else 409
                return status, {**result, "input_mode": input_mode,
                                "last_price": self._last_price_view_locked()}
            self._record_last_price_deal_locked(result, actor)
            self._save_state()  # persist price/agreed fee across sleeps
            return 200, {**result, "input_mode": input_mode,
                         "last_price": self._last_price_view_locked()}

    def haggle_deal(self, actor: str) -> tuple[int, dict]:
        """DEAL button: lock the agreed fee at Rosa's current price."""
        with self.lock:
            self._sweep_locked()
            result = haggle.accept_deal(self.state["last_price"], actor)
            if not result.get("ok"):
                return 409, {**result,
                             "last_price": self._last_price_view_locked()}
            self._record_last_price_deal_locked(result, actor)
            self._save_state()
            return 200, {**result,
                         "last_price": self._last_price_view_locked()}

    def reset_demo(self, actor: str) -> dict:
        with self.lock:
            self.state = {"house_name": self.state["house_name"],
                          "owner_name": self.state["owner_name"],
                          "clock_offset_days": 0,
                          "last_take_back": None,
                          "last_price": haggle.new_fee(),
                          "keys": seed_keys(dt.date.today())}
            self._save_state()
            self.audit("demo_reset", actor,
                       "demo house reseeded; audit log kept")
        return self.board()


HOUSE = KeysBack()
AUTH_STATES: set[str] = set()


# ---------- sessions (WorkOS mode) ----------
def make_session(email: str, user_id: str = "") -> str:
    payload = base64.urlsafe_b64encode(json.dumps(
        {"email": email, "user_id": user_id,
         "exp": time.time() + 8 * 3600}).encode()).decode()
    sig = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def read_session(cookie_header: str) -> dict | None:
    for part in cookie_header.split(";"):
        name, _, value = part.strip().partition("=")
        if name == "keys_back_session" and "." in value:
            payload, sig = value.rsplit(".", 1)
            expected = hmac.new(SECRET.encode(), payload.encode(),
                                hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected):
                return None
            try:
                data = json.loads(base64.urlsafe_b64decode(payload))
            except ValueError:
                return None
            if isinstance(data.get("exp"), (int, float)) \
                    and data["exp"] > time.time():
                return data
    return None


# ---------- Deepgram voice for the Last Price fee haggle ----------
# Same Sprites connector gateway shape as the standalone Last Price app:
# the key stays in the connector, only DEEPGRAM_CONNECTION_ID is read here.
# Without it, typed haggle is the labelled demo fallback and no Deepgram
# call is faked. Env is read per call so tests (and a connector going live
# on the shared Sprite) need no restart-time constants.
def deepgram_configured() -> bool:
    return bool(_env("DEEPGRAM_CONNECTION_ID"))


def deepgram_voice_blocked() -> bool:
    """Operator-labelled verified blocker: the Deepgram connector's
    access prefix is 'last-price' but this Sprite is named 'keys-back',
    so the gateway answers 403 "sprite name must start with
    'last-price'". The connection id is wired anyway so one dashboard
    edit (connector access prefix last-price -> keys-back, or add
    keys-back) plus unsetting DEEPGRAM_VOICE_BLOCKED makes voice live.
    Until then typed haggle is the labelled demo fallback and evidence
    says voice is blocked, never that it is live."""
    return deepgram_configured() and _env(
        "DEEPGRAM_VOICE_BLOCKED").strip().lower() in ("1", "true", "yes")


DEEPGRAM_BLOCKED_NOTE = (
    "Deepgram voice is blocked: the connector access prefix is "
    "'last-price' but this Sprite is 'keys-back' (gateway 403: sprite "
    "name must start with 'last-price'). Typed haggle is the labelled "
    "demo fallback until the connector prefix is changed to keys-back "
    "(or keys-back is added) in the dashboard.")


def _deepgram_gateway(path: str) -> str:
    base = _env("GATEWAY_BASE",
                default="http://sprite.internal/v1/gateway").rstrip("/")
    return f"{base}/deepgram/{_env('DEEPGRAM_CONNECTION_ID')}{path}"


def deepgram_stt(audio_bytes: bytes, content_type: str | None) -> str:
    """Transcribe haggle audio via the Deepgram connector, or raise."""
    model = _env("DEEPGRAM_STT_MODEL", default="nova-3")
    req = urllib.request.Request(
        _deepgram_gateway(f"/v1/listen?model={model}&smart_format=true&punctuate=true"),
        data=audio_bytes, method="POST",
        headers={"Content-Type": content_type or "audio/webm"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Deepgram STT returned HTTP {exc.code}") from exc
    except Exception as exc:
        raise RuntimeError(f"Deepgram STT unreachable: {exc}") from exc
    try:
        transcript = payload["results"]["channels"][0]["alternatives"][0][
            "transcript"].strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Deepgram STT returned no transcript") from exc
    if not transcript:
        raise RuntimeError("Rosa could not hear that — please speak again")
    return transcript


def deepgram_tts(text: str) -> tuple[bytes | None, str | None]:
    """Rosa's voice via Deepgram; (None, None) on failure, never faked."""
    model = _env("DEEPGRAM_TTS_MODEL", default="aura-2-thalia-en")
    req = urllib.request.Request(
        _deepgram_gateway(f"/v1/speak?model={model}"),
        data=json.dumps({"text": text}).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read(), resp.headers.get("Content-Type", "audio/mpeg")
    except Exception:
        return None, None


def attach_voice(result: dict) -> dict:
    """Add Rosa's Deepgram voice to a haggle result when the connector is
    live; otherwise label the typed demo fallback plainly."""
    if deepgram_voice_blocked():
        result["voice_mode"] = "typed_demo_fallback"
        result["voice_note"] = DEEPGRAM_BLOCKED_NOTE
    elif deepgram_configured() and result.get("reply"):
        audio, mime = deepgram_tts(result["reply"])
        if audio:
            result["audio_b64"] = base64.b64encode(audio).decode()
            result["audio_mime"] = mime
            result["voice_mode"] = "deepgram_tts"
        else:
            result["voice_mode"] = "deepgram_tts_failed"
            result["voice_note"] = ("Deepgram TTS failed — read Rosa's "
                                    "reply on screen (labelled fallback)")
    else:
        result["voice_mode"] = "typed_demo_fallback"
    return result


def evidence() -> dict:
    board = HOUSE.board()
    return {
        "app": "Keys Back",
        "pitch": "Lend a spare key for the weekend; your agent takes it "
                 "back itself on Monday.",
        "mode": workos_client.mode(),  # "workos" (real) or "demo" (PIN)
        "workos_integration": "WorkOS via a Sprites custom API connector: "
                              "a hand-written wrapper (workos_client.py) "
                              "around the public WorkOS REST API, reached "
                              "through the connector gateway which injects "
                              "the API key. There is no native WorkOS "
                              "connector in this setup (see README).",
        "native_sprites_workos_connector": False,
        "workos_gateway_mode": workos_client.gateway_mode(),
        "workos_connection_configured": bool(workos_client.connection_id()),
        "workos_api_key_configured": bool(workos_client.api_key()),
        "workos_client_id_configured": bool(workos_client.client_id()),
        "workos_org_configured": bool(workos_client.org_id()),
        # Connection id redacted: evidence never prints connector ids.
        "workos_api_base": workos_client.api_base().replace(
            workos_client.connection_id(), "<connection_id>")
        if workos_client.connection_id() else workos_client.api_base(),
        "workos_known_blockers": workos_client.known_blockers(),
        "demo_pin_fallback": workos_client.auth_exchange_blocked(),
        "demo_pin_fallback_note": ("Sign-in exchange is blocked by the "
            "connector body-injection limit (Bearer injected, "
            "client_secret body field not), so the labelled demo PIN "
            "picker is restored alongside WorkOS mode for judges; "
            "invitations/roles/revocation still run live via the "
            "gateway." if workos_client.auth_exchange_blocked() else None),
        "secret_location": (
            "WorkOS API key lives in the Sprites custom API connector; "
            "no real WorkOS key is in this Sprite's environment"
            if workos_client.gateway_mode() else
            "server environment only; never sent to the browser"
            if workos_client.api_key() else "not configured (demo PIN)"),
        "owner_allowlist_configured": bool(_env("KEYS_BACK_OWNER_EMAILS")),
        "seeded_demo_house": True,
        "today_on_board": board["today"],
        "clock_offset_days": board["clock_offset_days"],
        "keys_out_now": board["keys_out"],
        "keys_back": board["keys_back"],
        "audit_entries": HOUSE.audit_count(),
        "pages": ["/", "/rooms", "/lend", "/haggle-fee", "/notebook"],
        "photos": [{"file": f"/photos/{name}", **meta}
                   for name, meta in PHOTOS.items()],
        "photos_self_hosted": True,
        "never_lent": sorted(policy.NEVER_LENT),
        "role_presets": policy.ROLE_PRESETS,
        "rooms_mapped_to_workos_roles": True,
        "workos_role_mapping": policy.workos_role_mapping(),
        "role_assignment": "borrower role on the WorkOS invitation; "
                           "room roles assigned to the membership "
                           "(role_slugs) on pickup/sign-in, or on lend "
                           "for a borrower whose WorkOS user is known; "
                           "take-back/expiry deactivates the membership "
                           "(sessions revoked) or revokes the invitation",
        "local_fallback_labelled": True,
        "last_take_back": board["last_take_back"],
        "last_price": {
            "module": "Last Price fee haggle (integrated into Keys Back)",
            "integrated": True,
            "seller": board["last_price"]["seller"],
            "item_name": board["last_price"]["item_name"],
            "start_price": board["last_price"]["start_price"],
            "current_price": board["last_price"]["price"],
            "status": board["last_price"]["status"],
            "agreed_fee": board["last_price"]["agreed_fee"],
            "agreed_at": board["last_price"]["agreed_at"],
            "saved": board["last_price"]["saved"],
            "floor_guard": "enforced in haggle.py guard_price(); the floor "
                           "value is never sent to the client",
            "deepgram_configured": deepgram_configured(),
            "deepgram_voice_blocked": deepgram_voice_blocked(),
            "voice": (DEEPGRAM_BLOCKED_NOTE if deepgram_voice_blocked()
                      else "Deepgram voice (STT+TTS via the Sprites "
                           "connector gateway) when DEEPGRAM_CONNECTION_ID "
                           "is configured; typed haggle is a labelled "
                           "demo fallback"),
            "typed_haggle": "labelled demo fallback",
            "endpoints": ["POST /api/haggle", "POST /api/haggle/deal",
                          "POST /api/haggle/voice"],
            "shared_sprite": "Keys Back and the standalone Last Price game "
                             "share one Sprite via the shared-launcher "
                             "proxy: Keys Back at /, standalone Last Price "
                             "at /last-price. This integrated module lives "
                             "in Keys Back and its paths stay root-relative.",
            "standalone_path": "/last-price",
        },
        "real_locks_or_codes": False,
    }


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="description" content="__DESC__">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Keys Back">
<meta property="og:title" content="__TITLE__">
<meta property="og:description" content="__DESC__">
<meta property="og:url" content="https://keys-back-cav23.sprites.app__PATH__">
<meta property="og:image" content="https://keys-back-cav23.sprites.app/og.svg">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#33200f">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@500;600;700&family=Space+Grotesk:wght@400;500;700&display=swap" rel="stylesheet">
<style>
/* Hallmark · custom · Keys Back: hotel key wall (Pinterest refs keys-back-1/2, editorial-1) · walnut panel, brass oval tags on hooks, Cormorant Garamond + Space Grotesk */
/* critique: wall is the interface; tags hang, never sit in cards; one big key, sparse type */
:root{
--walnut:#4a3018;--walnut-deep:#33200f;--walnut-dark:#241608;--hole:#1c1006;
--brass:#c39a45;--brass-bright:#dcb45e;--brass-light:#eed49a;--brass-dark:#8a6414;
--brass-dull:#9a7c46;--engrave:#3a270e;
--cream:#f4e8cf;--cream-dim:#d8c49a;--paper:#fbf3df;--paper-line:#d9c08a;
--ink:#2e2118;--muted:#6b5942;--red:#a83226;--red-deep:#7a2a1e;--green:#3f6b4a;
--shadow:rgba(12,6,2,.55);--shadow-soft:rgba(12,6,2,.35);
--serif:"Cormorant Garamond",Georgia,serif;
--sans:"Space Grotesk",system-ui,sans-serif}
*{box-sizing:border-box}
html,body{overflow-x:clip}
body{margin:0;font-family:var(--sans);color:var(--cream);
background-color:var(--walnut);
background-image:repeating-linear-gradient(90deg,transparent 0 218px,var(--walnut-deep) 218px 220px);
-webkit-font-smoothing:antialiased}
main{max-width:1240px;margin:0 auto;padding:22px 36px 56px;display:grid;gap:26px;
grid-template-columns:minmax(0,1fr)}
main>*{min-width:0}
:focus-visible{outline:3px solid var(--brass-bright);outline-offset:3px}
a{color:var(--brass-light)}
/* header: plain type on the panel */
.topbar{display:flex;align-items:baseline;gap:18px;border-bottom:1px solid var(--brass-dark);
padding-bottom:14px}
.house-mark{display:none}
.topbar .where{font-size:13px;color:var(--cream-dim);margin:0;order:2}
.topbar h1{margin:0;font-family:var(--serif);font-size:34px;font-weight:600;
letter-spacing:.01em;line-height:1;color:var(--cream)}
.topbar .today{margin-left:auto;text-align:right;font-size:13px;color:var(--cream-dim);
line-height:1.5;white-space:nowrap}
.topbar .today b{color:var(--cream);font-weight:500}
nav.pages{display:flex;gap:28px;flex-wrap:wrap;align-items:baseline}
nav.pages a{color:var(--cream-dim);text-decoration:none;font-size:15px;padding:6px 0;
border-bottom:2px solid transparent;transition:color .15s ease,border-color .15s ease}
nav.pages a:hover{color:var(--cream)}
nav.pages a.active{color:var(--cream);border-bottom-color:var(--brass-bright)}
nav.pages a.cross{margin-left:auto;color:var(--brass-light)}
/* hero: sparse Swiss type, one big key, negative space (ref 2) */
.greeting{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,.85fr);
gap:40px;align-items:center}
.greeting h2{font-family:var(--serif);font-size:62px;line-height:1.02;font-weight:600;
margin:0 0 18px;max-width:11em;color:var(--cream);overflow-wrap:break-word}
.greeting h2 em{font-style:normal;color:var(--cream)}
.greeting p{margin:0;font-size:17px;line-height:1.6;color:var(--cream-dim);max-width:34em}
.greeting p b{color:var(--cream);font-weight:500}
.cta-row{display:flex;gap:14px;flex-wrap:wrap;margin-top:26px}
.cta-row a{display:inline-flex;align-items:center;min-height:52px;text-decoration:none;
font-weight:500;font-size:16px;padding:13px 24px;background:var(--brass);
color:var(--engrave);transition:transform .15s ease,background .15s ease}
.cta-row a svg{display:none}
.cta-row a.alt{background:transparent;color:var(--cream);
box-shadow:inset 0 0 0 1.5px var(--cream-dim)}
.cta-row a:hover{background:var(--brass-bright)}
.cta-row a.alt:hover{background:transparent;color:var(--brass-light);
box-shadow:inset 0 0 0 1.5px var(--brass-bright)}
.cta-row a:active{transform:translateY(1px)}
.hero-key{display:grid;place-items:center;padding:30px 0}
.hero-key svg{width:min(300px,70vw);height:auto;filter:drop-shadow(18px 24px 18px var(--shadow-soft))}
/* real photographs on the walnut panel: framed like the key rack itself */
.photo{margin:0;min-width:0}
.photo img{display:block;width:100%;height:100%;object-fit:cover;background:var(--walnut-deep);
border:1px solid var(--brass-dark);box-shadow:14px 22px 24px var(--shadow-soft)}
.photo figcaption{font-size:12.5px;line-height:1.55;color:var(--cream-dim);
margin-top:9px}
.photo figcaption a{color:var(--cream-dim)}
.card .photo figcaption{color:var(--muted)}
.card .photo figcaption a{color:var(--muted)}
.hero-photo{position:relative;justify-self:end;width:min(364px,100%)}
.hero-photo img{aspect-ratio:4/5;object-position:center 32%}
.hero-photo .hero-tag{position:absolute;left:-34px;bottom:34px;width:118px;
transform:rotate(-6deg);filter:drop-shadow(10px 14px 12px var(--shadow-soft))}
.wide-photo img{aspect-ratio:4/5;object-position:center 30%}
.lend-top{display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:28px;align-items:start;margin-bottom:20px}
.lend-photo img{aspect-ratio:3/2;object-position:center 42%}
.notebook-grid{display:grid;grid-template-columns:minmax(0,1fr) 252px;gap:30px;align-items:start}
.notebook-photo img{aspect-ratio:3/4;object-position:center 40%}
.locked-grid{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:34px;align-items:start}
.page-head h2{font-family:var(--serif);font-size:52px;line-height:1.05;font-weight:600;
margin:10px 0 12px;color:var(--cream)}
.page-head p{margin:0;font-size:16.5px;line-height:1.6;color:var(--cream-dim);max-width:38em}
.page-head:empty{display:none}
.banner{border-left:3px solid var(--brass);padding:6px 0 6px 16px;font-size:14px;
line-height:1.6;color:var(--cream-dim);max-width:72ch}
.banner b{color:var(--cream);font-weight:500}
.banner.error{border-left-color:var(--red)}
.banner button{margin-left:8px;min-height:38px;padding:6px 14px}
section>h2,.sec-head h2{font-family:var(--serif);font-size:30px;font-weight:600;margin:0;
color:var(--cream)}
.sec-head{display:flex;align-items:baseline;justify-content:space-between;gap:16px;
border-top:1px solid var(--brass-dark);padding-top:22px;margin-bottom:8px}
.sec-head .meta,.meta{font-size:13px;color:var(--cream-dim);line-height:1.55}
.card{background:var(--paper);color:var(--ink);border-radius:4px;padding:26px;
box-shadow:0 14px 30px var(--shadow-soft)}
.card h2{font-family:var(--serif);font-size:30px;font-weight:600;margin:0 0 6px;color:var(--ink)}
.card .sub{margin:0 0 16px;font-size:15px;color:var(--muted);line-height:1.6;max-width:62ch}
.card .meta{color:var(--muted)}
/* KEY BACK stamp moment */
.hero{display:none;background:var(--paper);color:var(--ink);border-radius:4px;
padding:30px 22px;text-align:center;box-shadow:0 14px 30px var(--shadow-soft)}
.hero.show{display:block}
.hero .bigstamp{display:inline-block;border:4px solid var(--red);color:var(--red);
font-weight:700;padding:6px 20px;font-size:34px;transform:rotate(-3deg);
animation:slam .45s cubic-bezier(.22,1,.36,1)}
.hero p{margin:16px auto 0;font-size:16px;line-height:1.6;max-width:52ch}
.hero .meta{color:var(--muted)}
@keyframes slam{0%{transform:rotate(-3deg) scale(1.6)}
60%{transform:rotate(-3deg) scale(.96)}100%{transform:rotate(-3deg) scale(1)}}
/* the wall of hooks: brass oval tags hanging in rows (ref 1) */
.board-panel{background:transparent}
.hooks{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:64px 34px;
padding:58px 6px 18px}
.key{position:relative;text-align:center;background:var(--brass);color:var(--engrave);
border-radius:50% 50% 50% 50%/16% 16% 16% 16%;
padding:52px 28px 38px;min-height:372px;display:flex;flex-direction:column;
box-shadow:inset 0 0 0 2px var(--brass-dark),inset 0 0 0 9px var(--brass),
inset 0 0 0 10.5px var(--brass-dark),14px 22px 24px var(--shadow-soft);
transform:rotate(var(--tilt,-1.1deg));transform-origin:50% -44px;
transition:transform .3s cubic-bezier(.22,1,.36,1)}
.key:nth-child(even){--tilt:1.2deg}
.key:hover{transform:rotate(0deg)}
/* the hook peg sticking out of the panel */
.key::before{content:"";position:absolute;top:-46px;left:50%;width:78px;height:11px;
margin-left:-14px;border-radius:6px;background:var(--brass-bright);
box-shadow:0 5px 7px var(--shadow-soft),inset 0 -3px 0 var(--brass-dark)}
.key::after{content:"";position:absolute;top:-52px;left:calc(50% + 52px);width:21px;height:21px;
border-radius:50%;background:var(--brass-light);
box-shadow:inset 0 -4px 0 var(--brass-dark),0 5px 7px var(--shadow-soft)}
.key .ring{position:absolute;top:-34px;left:50%;margin-left:-17px;width:34px;height:44px;
border:5px solid var(--brass-light);border-radius:50%;
box-shadow:0 3px 5px var(--shadow-soft)}
.key .tagno{font-size:13px;color:var(--engrave);margin:0 0 4px}
.key .top{display:block}
.key .avatar{display:none}
.key b{font-family:var(--serif);font-size:31px;font-weight:600;line-height:1.05;
display:block;text-shadow:0 1px 0 var(--brass-light)}
.key .who .meta{display:block;color:var(--engrave);font-size:14px;margin-top:3px}
.pill{display:block;font-size:13.5px;font-weight:500;margin-top:10px;color:var(--engrave)}
.countdown{font-family:var(--serif);font-size:25px;font-weight:600;margin:14px 0 2px;
line-height:1.15;text-shadow:0 1px 0 var(--brass-light)}
.countdown span{display:block;font-family:var(--sans);font-size:12.5px;font-weight:400;
margin-top:5px;line-height:1.5}
.countdown.urgent{color:var(--red-deep)}
.rooms{font-size:14.5px;margin-top:14px;line-height:1.65}
.room-tags{display:block}
.room-tags span{display:inline}
.room-tags span+span::before{content:" · "}
.key .meta{color:var(--engrave);font-size:13px}
.key.expired,.key.revoked{background:var(--brass-dull);
box-shadow:inset 0 0 0 2px var(--brass-dark),inset 0 0 0 9px var(--brass-dull),
inset 0 0 0 10.5px var(--brass-dark),14px 22px 24px var(--shadow-soft)}
.key .actions{display:grid;gap:9px;margin-top:auto;padding-top:18px;justify-items:center}
.stamp{display:inline-block;border:3px solid var(--red-deep);color:var(--red-deep);background:rgba(251,243,223,.55);font-weight:700;
padding:3px 12px;transform:rotate(-3deg);font-size:14px;margin-top:12px;
animation:stampin .4s cubic-bezier(.22,1,.36,1)}
@keyframes stampin{0%{transform:rotate(-3deg) scale(1.5)}
100%{transform:rotate(-3deg) scale(1)}}
.board-empty{grid-column:1/-1;color:var(--cream-dim);text-align:center;
padding:40px 16px;font-size:16px;line-height:1.7}
.skeleton{border:2px solid var(--brass-dark);border-radius:50%/11%;color:var(--cream-dim);
text-align:center;padding:70px 30px;font-size:14px;min-height:300px;display:grid;
place-items:center;animation:pulse 1.2s ease-in-out infinite alternate}
@keyframes pulse{from{opacity:.5}to{opacity:1}}
/* glance: plain numbers on the panel, no cards */
.glance{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px;
border-top:1px solid var(--brass-dark);border-bottom:1px solid var(--brass-dark);
padding:20px 0}
.stat{display:flex;align-items:baseline;gap:14px}
.stat .n{font-family:var(--serif);font-size:46px;font-weight:600;line-height:1;color:var(--cream)}
.stat.day .n{font-size:32px}
.stat .t{font-size:13.5px;line-height:1.45;color:var(--cream-dim)}
/* rooms: smaller oval tags on the same wall */
.room-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:58px 30px;
padding:52px 6px 10px}
.room-tile{position:relative;text-align:center;width:min(216px,100%);margin:0 auto;background:var(--brass);color:var(--engrave);
border-radius:50% 50% 50% 50%/20% 20% 20% 20%;padding:40px 22px 30px;min-height:218px;
display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;
box-shadow:inset 0 0 0 2px var(--brass-dark),inset 0 0 0 8px var(--brass),
inset 0 0 0 9.5px var(--brass-dark),12px 18px 20px var(--shadow-soft);
transform:rotate(var(--tilt,-1deg));transform-origin:50% -40px}
.room-tile:nth-child(even){--tilt:1.1deg}
.room-tile::before{content:"";position:absolute;top:-42px;left:50%;width:66px;height:10px;
margin-left:-12px;border-radius:5px;background:var(--brass-bright);
box-shadow:0 5px 7px var(--shadow-soft),inset 0 -3px 0 var(--brass-dark)}
.room-tile::after{content:"";position:absolute;top:-47px;left:calc(50% + 44px);width:19px;
height:19px;border-radius:50%;background:var(--brass-light);
box-shadow:inset 0 -4px 0 var(--brass-dark),0 5px 7px var(--shadow-soft)}
.room-tile .ring{position:absolute;top:-30px;left:50%;margin-left:-15px;width:30px;height:38px;
border:4.5px solid var(--brass-light);border-radius:50%}
.room-tile .ricon{display:grid;place-items:center}
.room-tile svg{width:34px;height:34px;stroke:var(--engrave);fill:none;stroke-width:1.6;
stroke-linecap:round;stroke-linejoin:round}
.room-tile b{font-family:var(--serif);font-size:25px;font-weight:600;display:block;
line-height:1.1;text-shadow:0 1px 0 var(--brass-light)}
.room-tile .rstate{font-size:13px;line-height:1.55;display:block;margin-top:4px}
.room-tile .rstate b{font-family:var(--sans);font-size:13px;font-weight:700;display:inline}
.locked{margin-top:44px;border-top:1px solid var(--brass-dark);padding-top:22px}
.locked h3{margin:0 0 14px;font-family:var(--serif);font-size:26px;font-weight:600;
color:var(--cream)}
.locked ul{list-style:none;margin:0;padding:0;display:grid;
grid-template-columns:minmax(0,1fr);gap:0}
.locked li{display:flex;align-items:baseline;gap:10px;font-size:15px;color:var(--cream);
border-bottom:1px solid var(--brass-dark);padding-bottom:12px;flex-wrap:wrap}
.locked svg{width:16px;height:16px;stroke:var(--brass-light);fill:none;stroke-width:1.8;
stroke-linecap:round;flex:none;align-self:center}
.locked li .meta{color:var(--cream-dim)}
.locked li span:last-child{margin-left:auto;font-size:13px;color:var(--brass-light)}
.locked .meta{color:var(--cream-dim)}
/* forms: a cream sheet, flat */
button{font:inherit;min-height:48px;border:1.5px solid var(--paper-line);
background:var(--paper);padding:11px 18px;cursor:pointer;color:var(--ink);font-weight:500;
transition:transform .15s ease,background .15s ease,opacity .15s ease}
button:hover:not(:disabled){background:var(--cream)}
button:active:not(:disabled){transform:translateY(1px)}
button:disabled{opacity:.55;cursor:wait}
button.primary{background:var(--walnut);border-color:var(--walnut);color:var(--cream);
padding:13px 22px}
button.primary:hover:not(:disabled){background:var(--walnut-deep)}
button.takeback,button.askas{min-height:44px;padding:9px 16px;font-size:13.5px;
background:var(--walnut-deep);border-color:var(--walnut-deep);color:var(--cream);width:100%;
max-width:192px}
button.takeback{background:transparent;border-color:var(--red-deep);color:var(--red-deep)}
button.takeback:hover:not(:disabled){background:var(--paper)}
button.askas:hover:not(:disabled){background:var(--walnut-dark)}
button .spin{display:inline-block;width:14px;height:14px;margin-right:8px;vertical-align:-2px;
border:2.5px solid currentColor;border-top-color:transparent;border-radius:50%;
animation:spin .7s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
select,input,textarea{font:inherit;min-height:50px;padding:12px 14px;
border:1.5px solid var(--paper-line);border-radius:2px;background:var(--paper);
width:100%;color:var(--ink)}
label{font-size:14px;font-weight:500;display:grid;gap:7px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
form{display:grid;gap:18px}
.pick-label{font-size:14px;font-weight:500;margin:0}
.pick-label .meta{color:var(--muted)}
/* lend room picker: oval tags, bright when on the key */
.checks{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:52px 26px;
padding:46px 4px 6px}
.checks label.room-pick{position:relative;text-align:center;width:min(216px,100%);margin:0 auto;background:var(--walnut);
color:var(--cream-dim);border-radius:50% 50% 50% 50%/20% 20% 20% 20%;
padding:44px 20px 34px;min-height:208px;display:flex;flex-direction:column;
align-items:center;justify-content:center;gap:7px;cursor:pointer;font-weight:400;
box-shadow:inset 0 0 0 2px var(--brass-dark),10px 16px 18px var(--shadow-soft);
transition:transform .2s ease,background .2s ease,color .2s ease}
.checks label.room-pick::before{content:"";position:absolute;top:-40px;left:50%;width:62px;
height:10px;margin-left:-11px;border-radius:5px;background:var(--brass-bright);
box-shadow:0 5px 7px var(--shadow-soft),inset 0 -3px 0 var(--brass-dark)}
.checks label.room-pick::after{content:"";position:absolute;top:-45px;left:calc(50% + 41px);
width:18px;height:18px;border-radius:50%;background:var(--brass-light);
box-shadow:inset 0 -4px 0 var(--brass-dark),0 5px 7px var(--shadow-soft)}
.checks label.room-pick:has(input:checked){background:var(--brass);color:var(--engrave);
box-shadow:inset 0 0 0 2px var(--brass-dark),inset 0 0 0 8px var(--brass),
inset 0 0 0 9.5px var(--brass-dark),10px 16px 18px var(--shadow-soft)}
.checks label.room-pick:active{transform:scale(.98)}
.checks label.room-pick input{position:absolute;opacity:0;width:1px;height:1px;min-height:0}
.checks label.room-pick:has(input:focus-visible){outline:3px solid var(--brass-bright);
outline-offset:3px}
.checks .tick{display:none}
.checks .ricon{display:grid;place-items:center}
.checks .ricon svg{width:32px;height:32px;stroke:currentColor;fill:none;stroke-width:1.6;
stroke-linecap:round;stroke-linejoin:round}
.checks label.room-pick b{font-family:var(--serif);font-size:24px;font-weight:600;
display:block;line-height:1.1}
.checks label.room-pick .meta{color:inherit;font-size:12.5px}
.checks .onoff{font-size:13px;font-weight:500}
.role-chips{display:flex;flex-wrap:wrap;gap:9px}
.role-chips button{min-height:46px;padding:9px 17px;border-radius:999px}
.role-chips button[aria-pressed="true"]{background:var(--walnut);border-color:var(--walnut);color:var(--cream)}
.date-presets{display:flex;flex-wrap:wrap;gap:9px;align-items:center}
.date-presets .meta{color:var(--muted)}
.date-presets button{min-height:44px;padding:8px 15px;border-radius:999px}
.date-presets button[aria-pressed="true"]{background:var(--walnut);border-color:var(--walnut);color:var(--cream)}
.authbox label{max-width:440px}
.askrow{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px}
#answer{font-size:15.5px;line-height:1.65;border-left:3px solid var(--brass);
padding:6px 0 6px 16px;min-height:52px}
#answer.refused{border-left-color:var(--red)}
.clock{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:10px;align-items:center}
.clock .meta{color:var(--muted)}
#msg{font-size:14px;line-height:1.5;min-height:20px;margin:0}
a.btn{display:inline-flex;align-items:center;min-height:50px;background:var(--walnut);
color:var(--cream);padding:12px 20px;text-decoration:none;font-weight:500}
/* notebook ledger on the cream sheet */
.audit div{padding:12px 0;font-size:14.5px;line-height:1.6;
border-bottom:1px solid var(--paper-line)}
.audit div:last-child{border-bottom:0}
.audit .meta{color:var(--muted)}
/* Rosa's fee: cream sheet, price engraved big */
.haggle{position:relative}
.haggle .price-row{display:flex;align-items:baseline;gap:16px;flex-wrap:wrap;margin:8px 0 12px}
.haggle .price{font-family:var(--serif);font-size:76px;font-weight:600;line-height:1;
display:inline-block;color:var(--ink)}
.haggle .opened{font-size:14px;color:var(--muted)}
.haggle .pill{display:inline;margin:0;color:var(--muted);font-size:14px}
.haggle .agreed{display:none;background:var(--green);color:var(--paper);border-radius:2px;
padding:14px 17px;font-size:15.5px;line-height:1.55;margin-bottom:14px}
.haggle .agreed.show{display:block}
.haggle .agreed a{color:var(--brass-light)}
#haggle-reply{font-family:var(--serif);font-size:22px;line-height:1.5;
border-left:3px solid var(--brass);padding:6px 0 6px 16px;min-height:52px}
.haggle .row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px;margin-top:12px}
.haggle .btnrow{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}
.haggle .dealbtn{background:var(--red);border:1.5px solid var(--red-deep);color:var(--paper);
font-weight:700;padding:13px 24px}
.haggle .dealbtn:hover:not(:disabled){background:var(--red-deep)}
.haggle .dealbtn:disabled{opacity:.5}
.haggle .micbtn{font-weight:500}
.haggle .micbtn.recording{background:var(--red);color:var(--paper);border-color:var(--red-deep);
animation:pulse .7s ease-in-out infinite alternate}
.haggle .fallback-tag{display:inline-block;font-size:13px;font-weight:500;color:var(--muted);
border-bottom:2px solid var(--brass);padding-bottom:2px}
.haggle .meta{color:var(--muted)}
.haggle a{color:var(--walnut)}
.agreed-strip{display:none;margin-top:16px;color:var(--brass-light);font-size:15px;
line-height:1.6}
.agreed-strip.show{display:block}
.patiencebar{height:6px;background:var(--paper-line);margin-top:14px}
.patiencebar>div{height:100%;background:var(--green);
transition:transform .6s cubic-bezier(.22,1,.36,1);transform-origin:0 50%}
.haggle .price.pop{animation:pricepop .45s cubic-bezier(.22,1,.36,1)}
@keyframes pricepop{35%{transform:scale(1.1) rotate(-1.5deg);color:var(--red)}}
footer{font-size:13.5px;color:var(--cream-dim);line-height:1.7;max-width:82ch;
border-top:1px solid var(--brass-dark);padding-top:20px}
footer a{color:var(--brass-light)}
footer button{padding:9px 14px;font-size:13px;margin-top:10px;min-height:44px}
#toast{position:fixed;left:50%;bottom:18px;transform:translate(-50%,160%);visibility:hidden;
max-width:min(92vw,520px);background:var(--paper);color:var(--ink);
border-left:4px solid var(--brass);padding:14px 18px;font-size:14.5px;line-height:1.55;
box-shadow:0 12px 30px var(--shadow);opacity:0;
transition:transform .3s cubic-bezier(.22,1,.36,1),opacity .3s ease;z-index:50;
pointer-events:none}
#toast.show{transform:translate(-50%,0);opacity:1;visibility:visible}
/* tablet */
@media(max-width:1020px){
main{padding:20px 26px 48px}
.greeting{grid-template-columns:minmax(0,1fr) minmax(0,.7fr);min-height:380px;gap:24px}
.greeting h2{font-size:52px}
.hooks{grid-template-columns:repeat(2,minmax(0,1fr));gap:60px 36px;padding-inline:26px}
.room-grid{grid-template-columns:repeat(2,minmax(0,1fr));padding-inline:26px}
.checks{grid-template-columns:repeat(2,minmax(0,1fr));padding-inline:26px}
.locked ul{grid-template-columns:1fr}
.page-head h2{font-size:44px}
.hero-photo{width:min(340px,100%)}
.locked-grid{grid-template-columns:minmax(0,1fr) 240px}}
/* phone */
@media(max-width:640px){
main{padding:16px 18px 44px;gap:22px}
.topbar{flex-wrap:wrap;gap:6px 14px}
.topbar h1{font-size:30px}
.topbar .where{order:3;width:100%}
.topbar .today{margin-left:auto}
nav.pages{gap:16px}
nav.pages a{font-size:14.5px}
nav.pages a.cross{display:none}
.greeting{grid-template-columns:minmax(0,1fr);min-height:0;gap:8px;padding-top:8px}
.greeting h2{font-size:41px}
.greeting p{font-size:16px}
.hero-key{padding:26px 0 6px}
.hero-key svg{width:min(210px,58vw)}
.hero-photo{justify-self:stretch;width:100%;margin-top:14px}
.hero-photo img{aspect-ratio:5/4;object-position:center 28%}
.hero-photo .hero-tag{left:auto;right:10px;bottom:16px;width:92px}
.lend-top,.notebook-grid,.locked-grid{grid-template-columns:minmax(0,1fr);gap:18px}
.lend-photo img{aspect-ratio:16/10}
.notebook-photo img{aspect-ratio:21/9;object-position:center 42%}
.wide-photo img{aspect-ratio:16/10;object-position:center 32%}
.page-head h2{font-size:40px}
.hooks{grid-template-columns:minmax(0,1fr);gap:58px;padding:54px 18px 8px}
.key{min-height:0;padding:54px 34px 42px}
.room-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:52px 16px;padding:50px 2px 6px}
.room-tile{padding:42px 14px 30px;min-height:224px}
.room-tile b{font-size:21px}
.checks{grid-template-columns:repeat(2,minmax(0,1fr));gap:50px 16px;padding:44px 2px 4px}
.checks label.room-pick{padding:40px 12px 28px;min-height:212px}
.checks label.room-pick b{font-size:20px}
.glance{grid-template-columns:1fr;gap:12px}
.stat .n{font-size:38px}
.grid2{grid-template-columns:1fr}
.clock{grid-template-columns:1fr 1fr}
.clock .meta{grid-column:1/-1}
.askrow,.haggle .row{grid-template-columns:1fr}
.askrow button,.haggle .row button{width:100%}
.card{padding:20px}
.haggle .price{font-size:60px}
.sec-head{flex-wrap:wrap}}
@media(prefers-reduced-motion:reduce){
.hero .bigstamp,.haggle .price.pop,.stamp,.skeleton,.haggle .micbtn.recording{animation:none}
*{transition:none!important}}
</style></head><body class="page-__PAGEKEY__">
<main>
<div class="topbar">
 <div class="house-mark" aria-hidden="true"><svg viewBox="0 0 24 24">
  <path d="M4 11.5 12 4l8 7.5"/><path d="M6.5 10v9h11v-9"/>
  <circle cx="12" cy="14" r="1.6"/><path d="M12 15.6V18"/></svg></div>
 <div><p class="where" id="housename">Your home</p><h1>Keys Back</h1></div>
 <div class="today" id="todaymeta"></div>
</div>

<nav class="pages" aria-label="Keys Back pages">__NAV__</nav>
<div class="page-head" id="pagehead">__PAGEHEAD__</div>
<!--page:board-->
<div class="greeting">
 <div>
 <h2>The spare key you lent for the weekend still works months later.</h2>
 <p>Keys Back lends it with an end date, for only the rooms they need —
 <b>and takes it back itself</b> when the time is up. Watch Maya's tag:
 her key comes back on its own.</p>
 <div class="cta-row">
  <a href="/lend">Lend a spare key</a>
  <a class="alt" href="#board">Who's holding one</a>
 </div>
 </div>
 <figure class="photo hero-photo">
 <img src="/photos/hotel-key-rack.webp" width="900" height="1350"
  alt="Brass hotel keys with gold tassels hanging in numbered wooden pigeonholes, rooms 115 to 129"
  fetchpriority="high" decoding="async">
 <svg class="hero-tag" viewBox="0 0 300 380" aria-hidden="true">
 <rect x="118" y="34" width="118" height="15" rx="7" style="fill:var(--brass-bright)"/>
 <circle cx="242" cy="41" r="17" style="fill:var(--brass-light)"/>
 <ellipse cx="128" cy="86" rx="34" ry="46" fill="none" style="stroke:var(--brass-light)" stroke-width="9"/>
 <g transform="rotate(7 105 210)">
  <ellipse cx="105" cy="215" rx="72" ry="118" style="fill:var(--brass)"/>
  <ellipse cx="105" cy="215" rx="58" ry="104" fill="none" style="stroke:var(--brass-dark)" stroke-width="2.5"/>
  <circle cx="105" cy="128" r="11" style="fill:var(--walnut-deep)"/>
  <text x="105" y="205" text-anchor="middle" font-size="21" style="fill:var(--engrave);font-family:var(--sans)">No. 01</text>
  <text x="105" y="252" text-anchor="middle" font-size="40" font-weight="600" style="fill:var(--engrave);font-family:var(--serif)">Maya</text>
  <text x="105" y="284" text-anchor="middle" font-size="17" style="fill:var(--engrave);font-family:var(--sans)">back Sunday</text>
 </g>
 <g transform="rotate(11 218 200)">
  <circle cx="218" cy="130" r="36" fill="none" style="stroke:var(--brass)" stroke-width="13"/>
  <rect x="211" y="160" width="14" height="172" rx="7" style="fill:var(--brass)"/>
  <rect x="225" y="276" width="28" height="13" rx="4" style="fill:var(--brass)"/>
  <rect x="225" y="306" width="21" height="13" rx="4" style="fill:var(--brass)"/>
 </g></svg>
</figure>
</div>
<section class="hero" id="hero" aria-live="polite"></section>

<section class="board-panel" id="board" aria-label="People with spare keys">
 <div class="sec-head"><h2>People with a spare key</h2>
 <span class="meta" id="boardmeta">checking the hooks…</span></div>
 <div class="hooks" id="hooks"><div class="skeleton">Hanging the keys on their hooks…</div></div>
</section>

<section class="glance-wrap" aria-label="Home at a glance">
 <div class="glance" id="glance"></div>
 <div class="agreed-strip" id="agreedstrip" aria-live="polite"></div>
</section>
<!--/page-->
<div class="banner" id="banner">Checking the house…</div>
<!--page:board-->

<section class="card" id="pincard-board"><h2>Owner actions</h2>
<p class="sub">Taking a key back early is owner-only. In this demo house
the owner's PIN stands in for signing in.</p>
<div class="authbox"></div>
<h3 style="font-family:var(--serif);font-size:24px;margin:22px 0 6px">Fast-forward the house calendar <span class="meta">(demo)</span></h3>
<p class="sub" style="margin-bottom:12px">Jump past a key's last day and watch the agent take it back itself.
For real, the same check runs on the real date whenever the Sprite wakes up.</p>
<div class="clock"><span class="meta" id="clockmeta"></span>
<button id="plus1" type="button">Tomorrow →</button>
<button id="plus3" type="button">+3 days →</button></div>
<p class="meta" id="msg-board"></p></section>
<!--/page-->
<!--page:rooms-->
<section class="board-panel" aria-label="Rooms in this house">
 <div class="sec-head"><h2>Who can open what</h2>
 <span class="meta">right now</span></div>
 <div class="room-grid" id="roomgrid"><div class="skeleton">Labelling the hooks…</div></div>
 <div class="locked">
  <h3>Never lent, to anyone</h3>
  <div class="locked-grid">
  <div><ul id="lockedlist"></ul>
  <p class="meta" style="margin:14px 0 0">These have no spare key at all — that is
  in the code, not just this page. No lend can include them.</p></div>
  <figure class="photo wide-photo">
   <img src="/photos/key-pegboard.webp" width="1200" height="1500" decoding="async"
    alt="Rows of spare keys hanging on numbered hooks on a pegboard wall, in warm sunlight">
  </figure>
  </div>
 </div>
</section>

<section class="card ask-card"><h2>Ask the house agent</h2>
<p class="sub">It keeps the house manual and answers for the rooms on your
spare key, and no others. Try asking about Miso, then the alarm code.</p>
<label id="aslabel">Who's asking?
<select id="as"></select></label>
<div class="askrow" style="margin-top:10px">
<input id="question" maxlength="500" placeholder="e.g. How do I feed Miso? / What's the alarm code?">
<button class="primary" id="askbtn" type="button">Ask</button></div>
<div id="answer" style="margin-top:10px">The agent keeps the house manual.
It answers for the rooms on your spare key, and no others.</div></section>

<!--/page-->
<!--page:haggle-->
<section class="card haggle" id="hagglecard"><h2>Haggle the deposit / cleaning fee</h2>
<p class="sub">Rosa, the house manager, opens at $120. Make a fair case —
a good argument lands around $95 — then press DEAL and the agreed fee
locks onto the key board and into the house notebook.</p>
<div class="price-row"><span class="price" id="haggle-price">$120</span>
<span class="opened" id="haggle-opened">Rosa opened at $120</span>
<span class="pill scheduled-p" id="haggle-status">Haggling</span></div>
<div class="agreed" id="haggle-agreed" aria-live="polite"></div>
<div id="haggle-reply">Rosa is waiting…</div>
<div class="patiencebar" aria-hidden="true"><div id="haggle-patience" style="width:100%"></div></div>
<p class="meta" id="haggle-meta" style="margin:8px 0 0"></p>
<div class="btnrow">
<button class="micbtn" id="haggle-mic" type="button">Talk to Rosa (Deepgram voice)</button>
<button class="dealbtn" id="haggle-deal" type="button">DEAL — lock this fee</button>
</div>
<p class="meta" id="haggle-voicenote" style="margin:8px 0 0"></p>
<div style="margin-top:12px"><span class="fallback-tag">DEMO FALLBACK — typed haggle</span>
<div class="row"><input id="haggle-text" maxlength="2000"
 placeholder="e.g. Hi Rosa, I'm a regular guest and I'll leave the apartment tidy — could you do $95?">
<button class="primary" id="haggle-send" type="button">Haggle</button></div>
<p class="meta" style="margin:8px 0 0">Typing is the labelled demo fallback.
When the Deepgram connector is live on this Sprite, talk to Rosa instead and
she answers in her own voice. The full standalone Last Price game shares this
Sprite at <a href="/last-price/"><b>/last-price</b></a>.</p></div></section>

<!--/page-->
<!--page:lend-->
<section class="card lend-card">
<div class="lend-top"><div>
<h2>Who gets it, and until when</h2>
<p class="sub">Pick the person, pick their rooms, pick the last day.
The agent takes the key back after that day, by itself.</p>
<p class="meta" style="line-height:1.9">1. Their invite goes to their email.<br>
2. The key opens only the rooms you tap below.<br>
3. After the last day, it stops working — no chasing.</p></div>
<figure class="photo lend-photo">
 <img src="/photos/handing-over-keys.webp" width="1400" height="934" fetchpriority="high" decoding="async"
  alt="One person handing a small bunch of house keys into another person's open hand">
</figure></div>
<form id="lend">
<div class="grid2">
<label>Name<input id="l-person" maxlength="60" placeholder="e.g. Ana M." required></label>
<label>Their email (where their invite goes)<input id="l-email" type="email" placeholder="ana@example.com" required></label>
</div>
<div>
<p class="pick-label" style="margin-bottom:9px">Who are they to the house?</p>
<div class="role-chips" id="l-role" role="group" aria-label="Who are they to the house?"></div>
</div>
<label>Note on the hook<input id="l-note" maxlength="200" placeholder="e.g. Weekend away, cat + plants"></label>
<p class="pick-label">Rooms on this key <span class="meta">— tap a room to add or remove it</span></p>
<div class="checks" id="l-rooms"></div>
<p class="meta" style="margin:0">The alarm, the documents drawer and family photos are never
lent, to anyone, so they are not rooms you can tap above.</p>
<div class="grid2">
<label>Starts<input id="l-start" type="date" required></label>
<label>Back after (agent takes it back)<input id="l-end" type="date" required></label>
</div>
<div class="date-presets" id="date-presets">
<span class="meta">Back after:</span>
<button type="button" data-days="0">Tonight</button>
<button type="button" data-days="1">Tomorrow</button>
<button type="button" data-days="3">In 3 days</button>
<button type="button" data-days="7">In a week</button>
</div>
<div class="authbox"></div>
<button class="primary" type="submit">Lend this key</button>
<p id="msg"></p>
</form></section>

<!--/page-->

<!--page:notebook-->
<section class="card notebook-card">
<div class="notebook-grid">
<div class="audit" id="audit"><p class="meta">Opening the notebook…</p></div>
<figure class="photo notebook-photo">
 <img src="/photos/key-in-door.webp" width="900" height="1350" decoding="async"
  alt="A key left in the lock of a wooden door, with a second key hanging from its ring">
</figure>
</div>
<div style="margin-top:16px"><div class="authbox"></div>
<button id="reset" type="button">Reset the demo house (owner only)</button>
<p class="meta" id="msg-notebook"></p></div></section>

<!--/page-->
<footer>Seeded demo house: invented people, invented codes, no real lock is
touched. For real, WorkOS keeps who's who — lending sends that person an
invite, each room is a role on their membership, and taking the key back
switches that membership off. WorkOS is reached through a Sprites custom
API connector; there is no native WorkOS connector here.
<br><a href="/notebook">House notebook</a> · <a href="/api/evidence">Evidence (JSON)</a> ·
<a href="/last-price/">Last Price! game (shares this Sprite)</a></footer>
<div id="toast" role="status" aria-live="polite"></div>
</main>
<script>
let MODE="demo", ME=null, BOARD=null, PRESETS={}, authSig="", HAGGLE_MSG="", PIN_FALLBACK=false;
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const has=id=>!!$(id);
let toastTimer=null;
function toast(text){const t=$("toast");if(!t||!text)return;t.textContent=text;
 t.classList.add("show");clearTimeout(toastTimer);
 toastTimer=setTimeout(()=>t.classList.remove("show"),5200);}
function say(text){toast(text);["msg","msg-board","msg-notebook"].forEach(id=>{
 if(has(id))$(id).textContent=text;});}
const STATUS={active:"Key out",scheduled:"Not yet",expired:"Key back, time up",revoked:"Key back, taken early"};
const ROLE_LABEL={cat_sitter:"Cat sitter",cleaner:"Cleaner",guest:"Guest",
flatmate:"Roommate",landlord:"Landlord",custom:"Someone else"};
const NOTEBOOK={key_lent:"Spare key lent",key_expired_taken_back:"Key back — time up",
key_taken_back_early:"Key back — taken early",agent_answered:"Agent answered",
agent_refused:"Agent said no",clock_advanced:"Calendar fast-forwarded (demo)",
demo_reset:"Demo house reset",workos_room_roles_assigned:"Picked their key up",
workos_room_roles_failed:"Room roles kept on the board only",
workos_roles_not_assigned:"Signed in after the key came back",
last_price_deal:"Last Price deal locked"};
const ROOMS={
 front_door:{label:"Front door",sub:"door code & the sticky top lock",tint:"t-sage",
  icon:'<path d="M6 21V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17"/><path d="M4 21h16"/><circle cx="15" cy="12" r="1.3"/>'},
 wifi:{label:"Wi-Fi",sub:"network name & password",tint:"t-sky",
  icon:'<path d="M3 10a13 13 0 0 1 18 0"/><path d="M6.5 13.5a8 8 0 0 1 11 0"/><path d="M9.8 17a3.6 3.6 0 0 1 4.4 0"/><circle cx="12" cy="19.6" r=".6"/>'},
 cat:{label:"Miso the cat",sub:"feeding times & litter",tint:"t-blush",
  icon:'<circle cx="12" cy="13.5" r="5.5"/><path d="M8 9.5 6.8 5l4 2.2M16 9.5 17.2 5l-4 2.2"/><path d="M10 13.5h.01M14 13.5h.01"/>'},
 kitchen:{label:"Kitchen",sub:"fridge, tea & the hot oven",tint:"t-butter",
  icon:'<path d="M6 3v7a2 2 0 0 0 2 2v9"/><path d="M6 3v4M10 3v4M8 3v9"/><path d="M17 3c-1.8 1.6-2.5 4-2.5 6.5 0 2 .8 3 2.5 3V21"/>'},
 plants:{label:"Plants",sub:"fern, tomato & the cactus",tint:"t-mint",
  icon:'<path d="M12 21v-8"/><path d="M12 13c0-3.5-2.8-5.5-7-5.5 0 4.2 2 7 7 5.5Z"/><path d="M12 10c0-3.5 2.8-5.5 7-5.5 0 4.2-2 7-7 5.5Z"/>'},
 bathroom:{label:"Bathroom",sub:"towels & the slow shower",tint:"t-lilac",
  icon:'<path d="M4 12h16v2a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5v-2Z"/><path d="M7 12V6a3 3 0 0 1 6 0"/><path d="M6 21l1-2M18 21l-1-2"/>'},
 boiler:{label:"Heating",sub:"thermostat & the timer",tint:"t-peach",
  icon:'<path d="M12 3.5c2.5 3.2 5 5.9 5 9.3a5 5 0 0 1-10 0c0-3.4 2.5-6.1 5-9.3Z"/><path d="M9.5 14.5a2.6 2.6 0 0 0 2.5 2.7"/>'}};
const LOCKED=[["Alarm","alarm code"],["Documents drawer","passports & papers"],
 ["Family photos","the photo archive"]];
const AVATAR_TINTS=["#dce9dc","#f3e5c3","#f2dcd0","#d9e6ee","#e5def0","#f6ddc8"];
const initials=name=>{const w=String(name||"?").trim().split(/ +/).filter(Boolean);
 return (w.map(x=>[...x][0]).join("").slice(0,2)||"?").toUpperCase();};
const tintFor=name=>AVATAR_TINTS[[...name].reduce((a,c)=>a+c.charCodeAt(0),0)%AVATAR_TINTS.length];
const shortAction=t=>{t=String(t||"");
 if(t.startsWith("Local fallback")||t.startsWith("seeded demo key"))return "";
 return t;};
const fmtDay=iso=>new Date(iso+"T12:00:00").toLocaleDateString("en-GB",
 {weekday:"short",day:"numeric",month:"short"});
const daysBetween=(a,b)=>Math.round((new Date(b+"T12:00:00")-new Date(a+"T12:00:00"))/864e5);
function countdown(k){
 const left=daysBetween(BOARD.today,k.ends_on), starts=daysBetween(BOARD.today,k.starts_on);
 if(k.status_now==="active")return{urgent:left<=1,
  big:left<=0?"Back after today":left===1?"Back tomorrow":`Back in ${left} days`,
  small:`last day ${fmtDay(k.ends_on)} · out since ${fmtDay(k.starts_on)}`};
 if(k.status_now==="scheduled")return{urgent:false,
  big:starts<=1?"Starts tomorrow":`Starts in ${starts} days`,
  small:`${fmtDay(k.starts_on)} to ${fmtDay(k.ends_on)} · not out yet`};
 return{urgent:false,big:"Back on its hook",
  small:`was due back ${fmtDay(k.ends_on)}`};
}
function busy(btn,text){if(!btn)return()=>{};
 const old=btn.innerHTML;btn.disabled=true;btn.setAttribute("aria-busy","true");
 btn.innerHTML=`<span class="spin" aria-hidden="true"></span>${text}`;
 return()=>{btn.disabled=false;btn.removeAttribute("aria-busy");btn.innerHTML=old;};}
function showLoadError(){
 const b=$("banner");if(!b)return;
 b.className="banner error";
 b.innerHTML=`<b>The board didn't load.</b> The house agent may be waking up — `+
  `nothing has moved. <button type="button" id="retry-load">Try again</button>`;
 const r=$("retry-load");if(r)r.onclick=()=>{b.className="banner";
  b.textContent="Checking the house…";refresh();};
}
async function api(path,opts){const r=await fetch(path,opts);
 return{status:r.status,body:await r.json().catch(()=>({}))};}
function pinPayload(){if(MODE!=="demo"&&!PIN_FALLBACK)return{};
 const el=document.querySelector(".pin-input");
 return{pin:(el&&el.value)||sessionStorage.pin||""};}
let lastBoardSig="";
function refresh(){return refreshInner().catch(showLoadError);}
async function refreshInner(){
 const ev=(await api("/api/evidence")).body; MODE=ev.mode; PIN_FALLBACK=!!ev.demo_pin_fallback; PRESETS=ev.role_presets||{};
 ME=(await api("/api/me")).body;
 BOARD=(await api("/api/board")).body;
 const b=$("banner"); if(b){
 if(MODE==="workos"){b.className="banner real";
  b.innerHTML=`<b>Real house mode.</b> WorkOS invites, room roles and
   take-backs run live through a Sprites custom API connector.`
   +((ev.workos_known_blockers&&ev.workos_known_blockers.length)
     ?`<br><b>Known blocker:</b> ${esc(ev.workos_known_blockers.join(" "))}`:"");}
 else{b.className="banner";
  b.innerHTML=`<b>Demo house — invented people, invented codes.</b>
   The owner's PIN stands in for WorkOS sign-in here.`;}}
 if(has("housename"))$("housename").textContent=BOARD.house_name;
 if(has("todaymeta"))$("todaymeta").innerHTML=`Today at the house<br><b>${esc(BOARD.today)}</b>`;
 if(has("boardmeta"))$("boardmeta").textContent=`${BOARD.keys_out} out · ${BOARD.keys_back} back`;
 if(has("glance"))$("glance").innerHTML=`
  <div class="stat out"><span class="n">${BOARD.keys_out}</span>
   <span class="t">spare key${BOARD.keys_out===1?"":"s"} out right now</span></div>
  <div class="stat back"><span class="n">${BOARD.keys_back}</span>
   <span class="t">back on their hooks</span></div>
  <div class="stat day"><span class="n">${esc(fmtDay(BOARD.today))}</span>
   <span class="t">today at the house${BOARD.clock_offset_days?` (demo +${BOARD.clock_offset_days}d)`:""}</span></div>`;
 renderHaggle(BOARD.last_price);
 const hero=$("hero"), back=BOARD.last_take_back;
 if(hero){
 if(back&&back.keys&&back.keys.length){
  hero.className="hero show";
  hero.innerHTML=back.keys.map(k=>`<div class="bigstamp">KEY BACK</div>
   <p><b>${back.reason==="time_up"
     ?`Your agent took ${esc(k.person)}'s spare key back itself.`
     :`${esc(k.person)}'s spare key is back on its hook.`}</b><br>
   ${esc(k.role_label)} · last day was ${esc(k.ends_on)}.<br>
   ${shortAction(k.workos_action)?`<span class="meta">${esc(shortAction(k.workos_action))}</span><br>`:""}
   ${k.email?`<button class="askas" data-ask="${esc(k.email)}">Ask the agent as ${esc(k.person.split(" ")[0])} — it will say no now</button>`:""}</p>`).join("");
 }else{hero.className="hero";hero.innerHTML="";}}
 if(has("hooks"))$("hooks").innerHTML=BOARD.keys.length?BOARD.keys.map((k,ki)=>{
  const c=countdown(k);return `
  <article class="key ${k.status_now}">
   <span class="ring" aria-hidden="true"></span>
   <p class="tagno">No. ${String(ki+1).padStart(2,"0")}</p>
   <div class="top">
    <span class="who"><b>${esc(k.person)}</b>
     <span class="meta">${esc(k.role_label)}</span></span>
    <span class="pill ${k.status_now}-p">${STATUS[k.status_now]}</span></div>
   <p class="countdown${c.urgent?" urgent":""}">${esc(c.big)}<span>${esc(c.small)}</span></p>
   <div class="rooms">Rooms on this key<br>
    <span class="room-tags">${k.resource_labels.map(r=>`<span>${esc(r)}</span>`).join("")}</span><br>
   ${k.note?`<span class="meta">“${esc(k.note)}”</span>`:""}
   ${shortAction(k.workos_role_assignment)?`<br><span class="meta">${esc(shortAction(k.workos_role_assignment))}</span>`:""}</div>
   ${k.stamp
     ?`<div><span class="stamp">${esc(k.stamp)}</span>${shortAction(k.workos_action)?`<br><span class="meta">${esc(shortAction(k.workos_action))}</span>`:""}</div>`:""}
   <div class="actions">
   ${k.status_now==="active"||k.status_now==="scheduled"
     ?`<button class="takeback" data-take="${esc(k.id)}">Take this key back now</button>`:""}
    <button class="askas" data-ask="${esc(k.email)}">Ask the agent as ${esc(k.person.split(" ")[0])}</button>
   </div>
  </article>`;}).join("")
  :`<div class="board-empty">No keys on the board.<br>
    <a href="/lend">Lend the first spare key</a> — it will hang here with its end date.</div>`;
 document.querySelectorAll("[data-ask]").forEach(btn=>btn.onclick=()=>{
  sessionStorage.askAs=btn.dataset.ask;location.href="/rooms";});
 document.querySelectorAll("[data-take]").forEach(btn=>btn.onclick=async()=>{
  if(btn.disabled)return;const done=busy(btn,"Taking the key back…");
  const{status,body}=await api(`/api/keys/${btn.dataset.take}/take-back`,
   {method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify(pinPayload())});
  done();
  say(status===200?`Key back — ${body.key.person}'s spare key is on its hook.`:
   (body.error||"Could not take that key back."));
  refresh();});
 if(has("roomgrid"))$("roomgrid").innerHTML=Object.entries(ROOMS).map(([room,meta])=>{
  const holders=BOARD.keys.filter(k=>k.status_now==="active"&&k.resources.includes(room));
  const coming=BOARD.keys.filter(k=>k.status_now==="scheduled"&&k.resources.includes(room));
  const state=holders.length
   ?`Open to ${holders.map(k=>`<b>${esc(k.person)}</b> until ${esc(k.ends_on)}`).join(", ")}`
   :coming.length?`Lent to ${esc(coming[0].person)} from ${esc(coming[0].starts_on)}`
   :"Nobody has this on a key";
  return `<div class="room-tile ${meta.tint}">
   <span class="ring" aria-hidden="true"></span>
   <span class="ricon"><svg viewBox="0 0 24 24">${meta.icon}</svg></span>
   <span><b>${meta.label}</b><span class="rstate">${state}</span></span></div>`;
 }).join("");
 if(has("lockedlist"))$("lockedlist").innerHTML=LOCKED.map(([name,sub])=>`<li>
  <svg viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="9" rx="2"/>
  <path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>
  ${name} <span class="meta">${sub}</span><span>no key</span></li>`).join("");
 const as=$("as"), keep=as?as.value:"";
 if(as&&MODE==="workos"&&!PIN_FALLBACK){
  $("aslabel").style.display="none";
 }else if(as){
  const people=[["owner",BOARD.owner_name],
   ...BOARD.keys.map(k=>[k.email,`${k.person} (${k.role_label}, ${STATUS[k.status_now].toLowerCase()})`]),
   ["stranger@example.com","A stranger with the link"]];
  as.innerHTML=people.map(([v,t])=>`<option value="${esc(v)}">${esc(t)}</option>`).join("");
  const want=keep&&people.some(([v])=>v===keep)?keep:sessionStorage.askAs;
  if(people.some(([v])=>v===want)) as.value=want;
  if(sessionStorage.askAs&&as.value===sessionStorage.askAs)
   sessionStorage.removeItem("askAs");
 }
 const role=$("l-role");
 if(role&&!role.children.length){
  role.dataset.value=Object.keys(PRESETS)[0]||"guest";
  role.innerHTML=Object.keys(PRESETS).map(r=>
   `<button type="button" data-role="${r}" aria-pressed="${r===role.dataset.value}">${ROLE_LABEL[r]||r}</button>`).join("");
  role.querySelectorAll("button").forEach(btn=>btn.onclick=()=>{
   role.dataset.value=btn.dataset.role;
   role.querySelectorAll("button").forEach(b=>
    b.setAttribute("aria-pressed",String(b===btn)));
   renderRooms();});
  renderRooms();
  $("l-start").value=BOARD.today;
  const end=new Date(BOARD.today+"T12:00:00"); end.setDate(end.getDate()+2);
  $("l-end").value=end.toISOString().slice(0,10);
  document.querySelectorAll("#date-presets button").forEach(btn=>
   btn.onclick=()=>{
    const d=new Date(BOARD.today+"T12:00:00");
    d.setDate(d.getDate()+Number(btn.dataset.days));
    $("l-end").value=d.toISOString().slice(0,10);
    document.querySelectorAll("#date-presets button").forEach(b=>
     b.setAttribute("aria-pressed",String(b===btn)));});
 }
 const sig=MODE+"|"+PIN_FALLBACK+"|"+(ME&&ME.email||"");
 if(sig!==authSig){authSig=sig;
  document.querySelectorAll(".authbox").forEach(box=>{box.innerHTML=MODE==="workos"
   ?(ME&&ME.email?`<p class="meta">Signed in as <b>${esc(ME.email)}</b> ·
      <a href="/auth/logout">sign out</a></p>`
     :`<a class="btn" href="/auth/login">Sign in with WorkOS</a>
       <p class="meta">Only the owner lends spare keys or takes them back.</p>`
       +(PIN_FALLBACK?`<label>Owner's demo PIN (fallback while sign-in exchange is connector-blocked)<input class="pin-input" inputmode="numeric" placeholder="••••" value="${esc(sessionStorage.pin||"")}"></label><p class="meta">Demo house only (default 2468). Invitations and take-backs still run live in WorkOS.</p>`:""))
   :`<label>Owner's demo PIN<input class="pin-input" inputmode="numeric" placeholder="••••"
      value="${esc(sessionStorage.pin||"")}"></label>
     <p class="meta">Demo house only (default 2468). Wrong PIN, no key moves.</p>`;});
  document.querySelectorAll(".pin-input").forEach(pin=>pin.oninput=()=>{
   sessionStorage.pin=pin.value;
   document.querySelectorAll(".pin-input").forEach(o=>{if(o!==pin)o.value=pin.value;});});
 }
 if(has("clockmeta"))$("clockmeta").textContent=`Today at the house: ${BOARD.today}`+
  (BOARD.clock_offset_days?` (fast-forwarded +${BOARD.clock_offset_days} days for the demo)`:"");
 if(has("audit")){const au=(await api("/api/audit?limit=50")).body.entries||[];
 $("audit").innerHTML=au.length?au.map(e=>
  `<div><b>${esc(NOTEBOOK[e.event]||e.event)}</b> — ${esc(e.detail)}<br>
   <span class="meta">${esc(e.ts)} · by ${esc(e.actor)}</span></div>`).join("")
  :`<p class="meta">Nothing in the notebook yet. Lend a spare key or ask the agent.</p>`;}
}
function renderRooms(){
 if(!has("l-rooms")||!has("l-role"))return;
 const preset=PRESETS[$("l-role").dataset.value]||[];
 $("l-rooms").innerHTML=Object.entries(ROOMS).map(([room,meta])=>{
  const on=preset.includes(room);
  return `<label class="room-pick ${meta.tint}">
   <input type="checkbox" value="${room}" ${on?"checked":""}>
   <span class="ricon"><svg viewBox="0 0 24 24">${meta.icon}</svg></span>
   <span><b>${meta.label}</b>
    <span class="meta">${meta.sub}</span><br>
    <span class="onoff">${on?"On this key":"Not on this key"}</span></span>
  </label>`;}).join("");
 document.querySelectorAll("#l-rooms input").forEach(input=>
  input.onchange=()=>{input.closest("label").querySelector(".onoff").textContent=
   input.checked?"On this key":"Not on this key";});
}
if(has("askbtn"))$("askbtn").onclick=async()=>{
 if($("askbtn").disabled)return;const done=busy($("askbtn"),"Asking…");
 const payload={question:$("question").value};
 if(MODE==="demo"||PIN_FALLBACK) payload.as=$("as").value;
 const{body}=await api("/api/ask",{method:"POST",
  headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
 const box=$("answer"); box.textContent=body.answer||body.error||"";
 box.className=body.allowed?"":"refused"; box.id="answer";
 done(); refresh();
};
if(has("question"))$("question").addEventListener("keydown",e=>{
 if(e.key==="Enter")$("askbtn").click();});
if(has("lend"))$("lend").onsubmit=async e=>{e.preventDefault();
 const submitBtn=e.target.querySelector('[type="submit"]');
 if(submitBtn.disabled)return;const done=busy(submitBtn,"Lending the key…");
 const payload={...pinPayload(),person:$("l-person").value,email:$("l-email").value,
  role:$("l-role").dataset.value,note:$("l-note").value,
  resources:[...document.querySelectorAll("#l-rooms input:checked")].map(i=>i.value),
  starts_on:$("l-start").value,ends_on:$("l-end").value};
 const{status,body}=await api("/api/keys",{method:"POST",
  headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
 say(status===201
  ?`Spare key lent to ${body.key.person} until ${body.key.ends_on}.`
  :(body.error||"Could not lend that spare key."));
 if(status===201){$("l-person").value="";$("l-email").value="";$("l-note").value="";}
 done(); refresh();};
async function advance(days,btn){
 const done=busy(btn,"Moving the calendar…");
 const{status,body}=await api("/api/clock/advance",{method:"POST",
  headers:{"Content-Type":"application/json"},
  body:JSON.stringify({...pinPayload(),days})});
 say(status===200
  ?`Today at the house: ${body.today}.`+(body.taken_back.length
    ?` KEY BACK — the agent took back: ${body.taken_back.join(", ")}. Ask as them now and it will say no.`
    :" No spare keys were due back.")
  :(body.error||"The calendar refused to move."));
 done(); refresh();}
if(has("plus1"))$("plus1").onclick=e=>advance(1,e.target);
if(has("plus3"))$("plus3").onclick=e=>advance(3,e.target);
if(has("reset"))$("reset").onclick=async e=>{
 if(e.target.disabled)return;const done=busy(e.target,"Resetting the house…");
 const{status,body}=await api("/api/reset",{method:"POST",
  headers:{"Content-Type":"application/json"},body:JSON.stringify(pinPayload())});
 say(status===200?"Demo house reset. Maya the cat sitter has her spare key again, and Rosa is back at $120.":
  (body.error||"Reset refused."));
 if(status===200){HAGGLE_MSG="";sessionStorage.removeItem("askAs");}
 done(); refresh();};
const dollars=n=>"$"+Number(n).toLocaleString("en-US");
let lastFee=null;
function renderHaggle(lp){
 if(!lp) return;
 const stripOnly=$("agreedstrip");
 if(stripOnly){
  if(lp.agreed_fee!=null){stripOnly.className="agreed-strip show";
   stripOnly.innerHTML=`<b>Cleaning fee / deposit agreed with Rosa (house manager): ${dollars(lp.agreed_fee)}</b>`+
    ` (opened ${dollars(lp.start_price)}, saved ${dollars(lp.saved)}) — locked on this board.`;}
  else{stripOnly.className="agreed-strip";stripOnly.innerHTML="";}}
 if(!has("haggle-price")) return;
 if(lastFee!==null&&lp.price!==lastFee){const el=$("haggle-price");
  el.classList.remove("pop");void el.offsetWidth;el.classList.add("pop");}
 lastFee=lp.price;
 if(has("haggle-patience"))$("haggle-patience").style.width=(lp.patience??100)+"%";
 $("haggle-price").textContent=dollars(lp.agreed_fee??lp.price);
 $("haggle-opened").textContent=`Rosa opened at ${dollars(lp.start_price)}`+
  (lp.round?` · round ${lp.round}`:"")+(lp.status==="haggling"?` · patience ${lp.patience}`:"");
 const pill=$("haggle-status");
 pill.textContent=lp.status==="deal"?"Deal locked":lp.status==="closed"?"Haggle closed":"Haggling";
 pill.className="pill "+(lp.status==="deal"?"active-p":lp.status==="closed"?"expired-p":"scheduled-p");
 const agreed=$("haggle-agreed");
 if(lp.agreed_fee!=null){
  agreed.className="agreed show";
  agreed.innerHTML=`<b>Agreed fee locked on the key board: ${dollars(lp.agreed_fee)}</b>`+
   ` — you saved ${dollars(lp.saved)} off Rosa's ${dollars(lp.start_price)}.`+
   (lp.agreed_at?`<br><span style="opacity:.85">Locked ${esc(lp.agreed_at)} · in the <a href="/notebook">house notebook</a>.</span>`:"");
 }else{agreed.className="agreed";agreed.innerHTML="";}
 $("haggle-reply").textContent=HAGGLE_MSG||lp.last_reply||lp.greeting||"Rosa (house manager) is waiting…";
 $("haggle-deal").disabled=lp.status!=="haggling";
 $("haggle-deal").textContent=lp.status==="deal"?`DEAL LOCKED — ${dollars(lp.agreed_fee)}`
  :`DEAL — lock ${dollars(lp.price)}`;
 $("haggle-voicenote").textContent=lp.voice_mode==="deepgram_live"
  ?"Deepgram voice is live on this Sprite — tap Talk to Rosa and haggle out loud; she replies in her own voice."
  :(lp.voice_note||"Deepgram voice is not configured on this Sprite yet, so the mic is off and typed haggle is the labelled demo fallback.");
}
function speakRosa(r){
 if(r&&r.audio_b64){try{const a=new Audio(`data:${r.audio_mime||"audio/mpeg"};base64,${r.audio_b64}`);
  const pr=a.play();if(pr)pr.catch(()=>{});}catch(e){}}
}
async function hagglePost(path,payload){
 const doneSend=has("haggle-send")?busy($("haggle-send"),"Rosa is thinking…"):()=>{};
 if(has("haggle-deal"))$("haggle-deal").disabled=true;
 const{status,body}=await api(path,{method:"POST",
  headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
 HAGGLE_MSG=body.reply||body.error||"";
 $("haggle-meta").textContent=[(body.reasons||[]).join(" · "),
  body.drop>0?`dropped ${dollars(body.drop)}`:"",
  body.input_mode?`input: ${body.input_mode}`:"",
  body.voice_note||""].filter(Boolean).join(" · ");
 speakRosa(body); doneSend();
 refresh();
}
if(has("haggle-send"))$("haggle-send").onclick=()=>{const t=$("haggle-text").value.trim();
 if(t){hagglePost("/api/haggle",{text:t});$("haggle-text").value="";}
 else toast("Say something to Rosa first — try the example in the box.");};
if(has("haggle-text"))$("haggle-text").addEventListener("keydown",e=>{if(e.key==="Enter")$("haggle-send").click();});
if(has("haggle-deal"))$("haggle-deal").onclick=()=>hagglePost("/api/haggle/deal",{});
let haggleRecorder=null,haggleChunks=[];
if(has("haggle-mic"))$("haggle-mic").onclick=async()=>{
 if(haggleRecorder&&haggleRecorder.state==="recording"){haggleRecorder.stop();return;}
 if(!(BOARD&&BOARD.last_price&&BOARD.last_price.voice_mode==="deepgram_live")){
  HAGGLE_MSG=(BOARD&&BOARD.last_price&&BOARD.last_price.voice_note)||"Deepgram voice is not live yet — use the typed demo fallback below.";
  renderHaggle(BOARD.last_price);return;}
 try{
  if(!navigator.mediaDevices||!window.MediaRecorder)
   throw new Error("this browser cannot record audio");
  const stream=await navigator.mediaDevices.getUserMedia({audio:true});
  haggleRecorder=new MediaRecorder(stream);haggleChunks=[];
  haggleRecorder.ondataavailable=e=>haggleChunks.push(e.data);
  haggleRecorder.onstop=async()=>{
   stream.getTracks().forEach(t=>t.stop());
   $("haggle-mic").classList.remove("recording");
   $("haggle-mic").textContent="Rosa is listening…";
   const blob=new Blob(haggleChunks,{type:haggleRecorder.mimeType||"audio/webm"});
   const r=await fetch("/api/haggle/voice",{method:"POST",
    headers:{"Content-Type":blob.type},body:blob});
   const body=await r.json().catch(()=>({}));
   HAGGLE_MSG=body.reply||body.error||"";
   $("haggle-meta").textContent=[body.transcript?`you said: “${body.transcript}”`:"",
    (body.reasons||[]).join(" · "),body.voice_note||""].filter(Boolean).join(" · ");
   speakRosa(body);
   $("haggle-mic").textContent="Talk to Rosa (Deepgram voice)";
   refresh();};
  haggleRecorder.start();$("haggle-mic").classList.add("recording");
  $("haggle-mic").textContent="Talk now — tap again to send";
 }catch(e){HAGGLE_MSG="Microphone unavailable: "+e.message+" — the typed demo fallback is below.";
  if(BOARD)renderHaggle(BOARD.last_price);}
};
refresh(); setInterval(refresh,8000);
</script></body></html>"""

# ---------- multi-page site: Board / Rooms / Lend / Haggle Fee / Notebook --
PAGES = {
    "board": {"path": "/", "nav": "Board",
              "title": "Keys Back — Board: who holds a spare key right now",
              "desc": "Lend a spare key for the weekend; your agent takes "
                      "it back itself on Monday. See every key out, every "
                      "key back, and the KEY BACK stamp as proof.",
              "head": ""},
    "rooms": {"path": "/rooms", "nav": "Rooms",
              "title": "Keys Back — Rooms: who can open what",
              "desc": "Each spare key opens only its rooms. Ask the house "
                      "agent as the cat sitter, the cleaner or a stranger "
                      "and watch it answer — or refuse.",
              "head": "<h2>Rooms in this house</h2><p>A spare key is not "
                      "access to the house. It is a named person, a short "
                      "list of rooms, and an end date.</p>"},
    "lend": {"path": "/lend", "nav": "Lend",
             "title": "Keys Back — Lend a spare key",
             "desc": "Pick the person, pick their rooms, pick the last "
                     "day. The agent takes the key back after that day, "
                     "by itself.",
             "head": "<h2>Lend a spare key</h2><p>For the cat sitter, the "
                     "cleaner, a guest — only the rooms they need, only "
                     "until the day you pick.</p>"},
    "haggle": {"path": "/haggle-fee", "nav": "Haggle Fee",
               "title": "Keys Back — Haggle the cleaning fee with Rosa",
               "desc": "Rosa, the house manager, sets the cleaning fee "
                       "and deposit at $120. Haggle her down toward $95, "
                       "press DEAL, and the agreed fee locks onto the "
                       "key board.",
               "head": "<h2>Haggle the fee</h2><p>The Last Price fee "
                       "haggle, built into Keys Back. Her floor is guarded "
                       "in code; she will not cross it for any argument.</p>"},
    "notebook": {"path": "/notebook", "nav": "Notebook",
                 "title": "Keys Back — The house notebook",
                 "desc": "Every lend and take-back, dated — the proof a "
                         "spare key came back.",
                 "head": "<h2>The house notebook</h2><p>Every lend, "
                         "take-back, refusal and agreed fee, dated. This "
                         "is the proof a key came back.</p>"},
}
PAGE_ROUTES = {v["path"]: k for k, v in PAGES.items()}
PAGE_ROUTES["/haggle"] = "haggle"  # friendly alias, canonical is /haggle-fee

FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect width="64" height="64" fill="#33200f"/>
<rect x="26" y="6" width="26" height="6" rx="3" fill="#dcb45e"/>
<circle cx="54" cy="9" r="5" fill="#eed49a"/>
<ellipse cx="30" cy="38" rx="17" ry="24" fill="#c39a45"/>
<ellipse cx="30" cy="38" rx="13" ry="20" fill="none" stroke="#8a6414" stroke-width="2"/>
<circle cx="30" cy="22" r="3.5" fill="#33200f"/>
<text x="30" y="46" text-anchor="middle" font-family="Georgia,serif" font-size="17"
 font-weight="600" fill="#3a270e">01</text>
</svg>"""

OG_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630">
<rect width="1200" height="630" fill="#5d4028"/>
<g fill="#3d2817"><circle cx="80" cy="80" r="9"/><circle cx="220" cy="80" r="9"/>
<circle cx="360" cy="80" r="9"/><circle cx="500" cy="80" r="9"/><circle cx="640" cy="80" r="9"/>
<circle cx="780" cy="80" r="9"/><circle cx="920" cy="80" r="9"/><circle cx="1060" cy="80" r="9"/>
<circle cx="80" cy="550" r="9"/><circle cx="220" cy="550" r="9"/><circle cx="360" cy="550" r="9"/>
<circle cx="500" cy="550" r="9"/><circle cx="640" cy="550" r="9"/><circle cx="780" cy="550" r="9"/>
<circle cx="920" cy="550" r="9"/><circle cx="1060" cy="550" r="9"/></g>
<g transform="rotate(-3 300 300)"><rect x="150" y="150" width="300" height="320" rx="26"
 fill="#fdf6e3" stroke="#c99b3f" stroke-width="8"/>
<circle cx="300" cy="205" r="24" fill="#46301e" stroke="#c99b3f" stroke-width="8"/>
<text x="300" y="330" text-anchor="middle" font-family="Georgia,serif" font-size="54"
 font-weight="700" fill="#46301e">Maya R.</text>
<text x="300" y="395" text-anchor="middle" font-family="system-ui,sans-serif" font-size="36"
 fill="#7a6a58">cat sitter · back Sunday</text></g>
<text x="540" y="285" font-family="Georgia,serif" font-size="96" font-weight="700"
 fill="#f7ecd2">Keys Back</text>
<text x="545" y="360" font-family="system-ui,sans-serif" font-size="42" fill="#e8d9b8">
Lend a spare key. Your agent</text>
<text x="545" y="415" font-family="system-ui,sans-serif" font-size="42" fill="#e8d9b8">
takes it back itself.</text>
<g transform="rotate(-3 830 510)"><rect x="640" y="460" width="380" height="100" rx="14"
 fill="none" stroke="#e88a76" stroke-width="9"/>
<text x="830" y="530" text-anchor="middle" font-family="system-ui,sans-serif" font-size="58"
 font-weight="900" letter-spacing="4" fill="#e88a76">KEY BACK</text></g>
</svg>"""


def render_page(page: str) -> str:
    """One real page of the site: only this page's sections are served,
    with its own title/meta/nav active state."""
    meta = PAGES[page]
    nav = "".join(
        f'<a href="{v["path"]}"'
        f'{" class=\"active\" aria-current=\"page\"" if k == page else ""}>'
        f'{v["nav"]}</a>'
        for k, v in PAGES.items())
    nav += '<a class="cross" href="/last-price/">Last Price!</a>'
    html = re.sub(r"<!--page:(\w+)-->(.*?)<!--/page-->",
                  lambda m: m.group(2) if m.group(1) == page else "",
                  PAGE, flags=re.S)
    return (html.replace("__TITLE__", meta["title"])
                .replace("__DESC__", meta["desc"])
                .replace("__PATH__", meta["path"])
                .replace("__NAV__", nav)
                .replace("__PAGEHEAD__", meta["head"])
                .replace("__PAGEKEY__", page))


def render_404() -> str:
    html = render_page("board")
    html = re.sub(r"<!--page:board-->.*?<!--/page-->", "", html, flags=re.S)
    # render_page already stripped other pages; swap the board body for a
    # plain not-found with the nav still on top.
    start = html.index('<div class="banner"')
    end = html.index("<footer>")
    body = ('<section class="card"><h2>No key for this door</h2>'
            '<p class="sub">That page is not in this house. The board, '
            'rooms, lend form, fee haggle and notebook are up top.</p>'
            '<div class="cta-row"><a href="/">Back to the board</a>'
            '<a class="alt" href="/rooms">See the rooms</a></div></section>')
    html = html[:start] + body + html[end:]
    return html.replace(PAGES["board"]["title"],
                        "Keys Back — no key for this door (404)")



class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep Sprite logs readable
        pass

    def send_json(self, status: int, payload: dict):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, status: int, html: str):
        body = html.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def read_json(self) -> dict | None:
        """A JSON object, {} for an empty body, None for mangled input
        (non-object JSON used to crash the handler and drop the socket)."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length < 0 or length > 65536:
            return None
        if not length:
            return {}
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def public_origin(self) -> str:
        public = _env("KEYS_BACK_PUBLIC_URL")
        if public:
            return public.rstrip("/")
        proto = self.headers.get("X-Forwarded-Proto", "http")
        return f"{proto}://{self.headers.get('Host', 'localhost:8080')}"

    def owner(self, payload: dict) -> tuple[str | None, str]:
        """Who is lending/taking back, or (None, error). Real mode: the
        allowlisted WorkOS owner only. A key holder cannot lend keys."""
        if workos_client.mode() == "workos":
            session = read_session(self.headers.get("Cookie", ""))
            if not session and workos_client.auth_exchange_blocked():
                pin = payload.get("pin", "")
                if isinstance(pin, (str, int)) and str(pin) == DEMO_PIN:
                    return "owner (demo PIN fallback, sign-in exchange blocked)", ""
                if pin:
                    return None, "Wrong demo PIN. No key moved."
            if not session:
                return None, "Sign in with WorkOS first. The link alone lends no keys."
            if not workos_client.owner_allowed(session.get("email")):
                return None, (f"{session.get('email')} holds at most a spare "
                              "key here. Only the owner lends keys.")
            return session["email"], ""
        pin = payload.get("pin", "")
        if not isinstance(pin, (str, int)) or str(pin) != DEMO_PIN:
            return None, "Wrong demo PIN. No key moved."
        return "owner (demo PIN)", ""

    def do_GET(self):
        parsed = urlparse(self.path)
        path, qs = parsed.path, parse_qs(parsed.query)
        if path in PAGE_ROUTES:
            self.send_html(200, render_page(PAGE_ROUTES[path]))
        elif path.rstrip("/") in PAGE_ROUTES and path != "/":
            self.send_response(308)
            self.send_header("Location", path.rstrip("/"))
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path.startswith("/photos/") and path[8:] in PHOTOS:
            photo = BASE / "photos" / path[8:]
            # Repo copy ships base64 text (the GitHub snapshot push is
            # UTF-8 only); decode it when the .webp itself is absent.
            body = (photo.read_bytes() if photo.exists() else
                    base64.b64decode(
                        (BASE / "photos" / (path[8:] + ".b64")).read_text()))
            self.send_response(200)
            self.send_header("Content-Type", "image/webp")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        elif path in ("/favicon.svg", "/favicon.ico"):
            body = FAVICON_SVG.encode()
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        elif path == "/og.svg":
            body = OG_SVG.encode()
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        elif path in ("/api/health", "/health"):
            self.send_json(200, {"ok": True, "app": "Keys Back",
                                 "mode": workos_client.mode()})
        elif path == "/api/evidence":
            self.send_json(200, evidence())
        elif path == "/api/board":
            self.send_json(200, HOUSE.board())
        elif path == "/api/audit":
            try:
                limit = int(qs.get("limit", ["50"])[0])
            except ValueError:
                limit = 50
            limit = max(1, min(limit, 500))
            self.send_json(200, {"entries": HOUSE.audit_entries(limit)})
        elif path == "/api/me":
            session = read_session(self.headers.get("Cookie", ""))
            self.send_json(200, {"email": (session or {}).get("email"),
                                 "mode": workos_client.mode()})
        elif path == "/auth/login":
            if workos_client.mode() != "workos":
                html = render_page("lend").replace(
                    "Lend a spare key</h2>",
                    "Demo house — no WorkOS sign-in here</h2>", 1)
                return self.send_html(400, html)
            if len(AUTH_STATES) > 1000:
                AUTH_STATES.clear()
            state = secrets.token_urlsafe(24)
            AUTH_STATES.add(state)
            url = workos_client.authorize_url(
                f"{self.public_origin()}/auth/callback", state)
            self.send_response(302)
            self.send_header("Location", url)
            self.end_headers()
        elif path == "/auth/callback":
            self.handle_callback(qs)
        elif path == "/auth/logout":
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Set-Cookie",
                             "keys_back_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
            self.end_headers()
        elif path.startswith(("/api/", "/auth/")):
            self.send_json(404, {"error": "not found"})
        else:
            self.send_html(404, render_404())

    def do_HEAD(self):
        self.do_GET()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Allow", "GET, POST, HEAD, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def handle_callback(self, qs: dict):
        code = qs.get("code", [""])[0]
        state = qs.get("state", [""])[0]
        if workos_client.mode() != "workos" or not code or state not in AUTH_STATES:
            return self.send_json(400, {"error": "bad auth callback (missing code or state)"})
        AUTH_STATES.discard(state)
        try:
            tokens = workos_client.exchange_code(code)
            user = tokens.get("user") or {}
            if not user.get("email") and tokens.get("access_token"):
                user = workos_client.fetch_userinfo(tokens["access_token"])
        except Exception as exc:
            return self.send_json(502, {"error": f"WorkOS verification failed: {exc}"})
        email = user.get("email")
        if not email:
            return self.send_json(502, {"error": "WorkOS returned no email for this user"})
        # Picking the key up: assign who-they-are + room roles to their
        # WorkOS membership, so take-back can deactivate the real thing.
        if user.get("id"):
            HOUSE.link_sign_in(email, user["id"])
        cookie = (f"keys_back_session={make_session(email, user.get('id', ''))}; "
                  "Path=/; Max-Age=28800; HttpOnly; SameSite=Lax")
        self.send_response(302)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def handle_haggle_voice(self, qs: dict):
        """Deepgram voice haggle: raw audio in, transcript haggled, Rosa's
        reply spoken back when the connector is live. No connector, no
        fake call — the typed demo fallback is named instead."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > 10 * 1024 * 1024:
            return self.send_json(413, {"ok": False,
                                        "error": "That voice clip is too big."})
        audio = self.rfile.read(length) if length else b""
        if deepgram_voice_blocked():
            return self.send_json(502, {
                "ok": False, "voice_mode": "typed_demo_fallback",
                "error": DEEPGRAM_BLOCKED_NOTE})
        if not deepgram_configured():
            return self.send_json(400, {
                "ok": False, "voice_mode": "typed_demo_fallback",
                "error": "Deepgram connector not configured on this Sprite "
                         "yet — use the typed haggle (labelled demo "
                         "fallback) below."})
        if not audio:
            return self.send_json(400, {"ok": False,
                                        "error": "No audio received."})
        actor = (qs.get("name") or ["guest"])[0].strip()[:40] or "guest"
        try:
            transcript = deepgram_stt(audio, self.headers.get("Content-Type"))
        except RuntimeError as exc:
            return self.send_json(502, {"ok": False, "error": str(exc)})
        status, result = HOUSE.haggle_fee(transcript, actor,
                                          input_mode="voice_deepgram")
        return self.send_json(status, attach_voice(result))

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/haggle/voice":
            return self.handle_haggle_voice(parse_qs(parsed.query))
        payload = self.read_json()
        if payload is None:
            return self.send_json(400, {"error": "Send a JSON object, plainly."})
        if path == "/api/ask":
            if workos_client.mode() == "workos" and not (
                    workos_client.auth_exchange_blocked()
                    and not read_session(self.headers.get("Cookie", ""))):
                # Identity comes from the WorkOS session, never from a
                # field the browser can type. (Demo picker only while
                # sign-in exchange is connector-blocked, labelled in UI.)
                session = read_session(self.headers.get("Cookie", ""))
                email = (session or {}).get("email")
                is_owner = workos_client.owner_allowed(email)
            else:
                as_who = payload.get("as", "")
                as_who = as_who if isinstance(as_who, str) else ""
                is_owner = as_who == "owner"
                email = None if is_owner else as_who
            question = payload.get("question", "")
            return self.send_json(200, HOUSE.ask(
                email, is_owner,
                question if isinstance(question, str) else ""))
        if path in ("/api/haggle", "/api/haggle/deal"):
            # Guest-facing like /api/ask: the borrower haggles the fee.
            raw_actor = payload.get("name") or payload.get("as") or "guest"
            actor = (raw_actor.strip()[:40]
                     if isinstance(raw_actor, str) else "guest") or "guest"
            if path == "/api/haggle/deal":
                status, result = HOUSE.haggle_deal(actor)
            else:
                text = payload.get("text") or ""
                status, result = HOUSE.haggle_fee(
                    text if isinstance(text, str) else "", actor,
                    input_mode="typed_demo_fallback")
            return self.send_json(status, attach_voice(result))
        if path == "/api/keys":
            who, error = self.owner(payload)
            if who is None:
                return self.send_json(401, {"error": error})
            status, result = HOUSE.lend(
                payload.get("person", ""), payload.get("email", ""),
                payload.get("role", "custom"), payload.get("resources"),
                payload.get("starts_on", ""), payload.get("ends_on", ""),
                payload.get("note", ""), who)
            return self.send_json(status, result)
        if path == "/api/clock/advance":
            who, error = self.owner(payload)
            if who is None:
                return self.send_json(401, {"error": error})
            days = payload.get("days", 0)
            if not isinstance(days, int) or isinstance(days, bool):
                return self.send_json(400, {"error": "Advance a whole number "
                                                    "of days, 1-31."})
            result = HOUSE.advance_clock(days, who)
            return self.send_json(400 if "error" in result else 200, result)
        if path == "/api/reset":
            who, error = self.owner(payload)
            if who is None:
                return self.send_json(401, {"error": error})
            return self.send_json(200, {"board": HOUSE.reset_demo(who)})
        parts = path.strip("/").split("/")
        if len(parts) == 4 and parts[:2] == ["api", "keys"] and parts[3] == "take-back":
            who, error = self.owner(payload)
            if who is None:
                return self.send_json(401, {"error": error})
            status, result = HOUSE.take_back(parts[2], who)
            return self.send_json(status, result)
        self.send_json(404, {"error": "not found"})


def main():
    port = int(os.environ.get("PORT", "8080"))
    board = HOUSE.board()
    print(f"Keys Back on :{port}  mode={workos_client.mode()}  "
          f"board date={board['today']} keys_out={board['keys_out']}  "
          f"audit={HOUSE.audit_path}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
