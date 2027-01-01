"""Who gets which rooms, and what the agent may tell them.

A spare key is not "access to the house". It is a named person, a short
list of rooms/things, and an end date. This module is the whole rulebook:
role presets, question -> resource matching, and the access decision with
a plain-English reason the agent can say out loud.
"""
from __future__ import annotations

import os
import re

# Every lendable thing in the house. `note` is what the agent tells a key
# holder; it is only ever revealed through /api/ask to someone whose key
# is active right now and includes that resource. Demo values are invented
# and labelled as such in the UI and README.
RESOURCES = {
    "front_door": {
        "label": "Front door",
        "note": "Demo door code 4815. Pull the door shut until it clicks; "
                "the top lock sticks if you rush it.",
        "words": ["door", "code", "passcode", "lock", "key", "get in",
                  "enter", "entrance"],
    },
    "wifi": {
        "label": "Wi-Fi",
        "note": "Demo network MapleHouse-5G, password demo-maple-2026. "
                "The router is behind the TV if it sulks.",
        "words": ["wifi", "wi-fi", "wi fi", "wfi", "internet", "interent",
                  "network", "password", "pasword", "passwrd", "router"],
    },
    "cat": {
        "label": "Miso the cat",
        "note": "Miso gets half a tin at 8am and 6pm, water topped up daily. "
                "She will act starved at 5pm. She is lying.",
        "words": ["cat", "kitty", "miso", "feed", "food", "tin", "litter", "pet"],
    },
    "kitchen": {
        "label": "Kitchen",
        "note": "Help yourself to tea and anything in the door of the fridge. "
                "The oven runs 10 degrees hot.",
        "words": ["kitchen", "kichen", "fridge", "oven", "cook", "tea", "food shop"],
    },
    "plants": {
        "label": "Plants",
        "note": "Water the fern and the tomato plant on the sill every other "
                "day. The cactus wants nothing and judges everyone.",
        "words": ["plant", "fern", "tomato", "water", "cactus", "sill"],
    },
    "bathroom": {
        "label": "Bathroom",
        "note": "Spare towels are in the linen closet. The shower needs "
                "30 seconds to run hot.",
        "words": ["bathroom", "bathrom", "shower", "towel", "bath", "toilet", "loo"],
    },
    "boiler": {
        "label": "Heating",
        "note": "Demo heating system is in the utility closet; the "
                "thermostat is in the hallway.",
        "words": ["boiler", "heating", "heatting", "radiator", "hot water", "thermostat"],
    },
    "alarm": {
        "label": "Alarm",
        "note": "Owner-only in this demo. The alarm code is never lent.",
        "words": ["alarm", "burglar", "sensor"],
    },
    "documents": {
        "label": "Documents drawer",
        "note": "Owner-only in this demo. Passports and papers are never lent.",
        "words": ["document", "passport", "paper", "drawer", "certificate"],
    },
    "photos": {
        "label": "Family photos",
        "note": "Owner-only in this demo. The photo archive is never lent.",
        "words": ["photo", "picture", "album", "archive"],
    },
}

# Things no spare key may ever include, whoever asks. Lending one of these
# is refused at lend time, not just hidden in the UI.
NEVER_LENT = {"alarm", "documents", "photos"}

# Role presets: the starting list of rooms for each kind of borrower.
# The owner can trim the list per key; they cannot add a NEVER_LENT item.
ROLE_PRESETS = {
    "cat_sitter": ["front_door", "cat", "kitchen", "wifi", "plants"],
    "cleaner": ["front_door", "kitchen", "bathroom"],
    "guest": ["front_door", "wifi", "kitchen", "bathroom"],
    "flatmate": ["front_door", "wifi", "kitchen", "bathroom", "plants", "boiler"],
    "landlord": ["front_door", "boiler"],
    "custom": ["front_door"],
}

ROLE_LABELS = {
    "cat_sitter": "Cat sitter",
    "cleaner": "Cleaner",
    "guest": "Guest",
    "flatmate": "Roommate",
    "landlord": "Landlord",
    "custom": "Custom",
}


# --- Rooms are real WorkOS roles -------------------------------------------
# Two kinds of WorkOS role ride on one spare key:
#   * who they are to the house (cat-sitter, cleaner, guest, ...), sent on
#     the WorkOS invitation, which carries a single role_slug;
#   * one role per room on the key (room-cat, room-kitchen, ...), assigned
#     to their WorkOS organization membership as role_slugs when they pick
#     the key up (sign in), or straight away on lend if we already know
#     their WorkOS user. Taking the key back deactivates the membership,
#     so those room roles open nothing and their sessions are revoked.
# Never-lent things (alarm, documents, photos) deliberately have NO room
# role: there is nothing to assign, so no lend can ever grant them.
# Every slug below can be renamed from the environment to match the roles
# created in the WorkOS dashboard (see README "WorkOS setup"):
#   WORKOS_ROLE_CAT_SITTER, WORKOS_ROLE_CLEANER, WORKOS_ROLE_GUEST,
#   WORKOS_ROLE_FLATMATE, WORKOS_ROLE_LANDLORD, WORKOS_ROLE_CUSTOM,
#   WORKOS_ROLE_ROOM_FRONT_DOOR, WORKOS_ROLE_ROOM_WIFI, WORKOS_ROLE_ROOM_CAT,
#   WORKOS_ROLE_ROOM_KITCHEN, WORKOS_ROLE_ROOM_PLANTS,
#   WORKOS_ROLE_ROOM_BATHROOM, WORKOS_ROLE_ROOM_BOILER.
WORKOS_BORROWER_ROLES = {
    "cat_sitter": "cat-sitter",
    "cleaner": "cleaner",
    "guest": "guest",
    "flatmate": "flatmate",
    "landlord": "landlord",
    "custom": "custom",
}

WORKOS_ROOM_ROLES = {
    "front_door": "room-front-door",
    "wifi": "room-wifi",
    "cat": "room-cat",
    "kitchen": "room-kitchen",
    "plants": "room-plants",
    "bathroom": "room-bathroom",
    "boiler": "room-boiler",
}

_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _slug_from_env(env_name: str, fallback: str) -> str:
    """Env override for a role slug; a malformed override falls back to the
    built-in name rather than sending WorkOS a slug it will reject."""
    value = os.environ.get(env_name, "").strip().lower()
    return value if _SLUG.match(value) else fallback


def workos_role_slug(role: str) -> str:
    """WorkOS role for who they are: cat_sitter -> cat-sitter (env-tunable)."""
    fallback = WORKOS_BORROWER_ROLES.get(role, role.replace("_", "-"))
    return _slug_from_env(f"WORKOS_ROLE_{role.upper()}", fallback)


def workos_room_role(resource: str) -> str | None:
    """WorkOS role for one room, or None for never-lent things."""
    if resource not in WORKOS_ROOM_ROLES:
        return None
    return _slug_from_env(f"WORKOS_ROLE_ROOM_{resource.upper()}",
                          WORKOS_ROOM_ROLES[resource])


def workos_room_roles(resources: list[str]) -> list[str]:
    """Room roles for a key, in the order the rooms were picked, deduped."""
    roles = []
    for resource in resources or []:
        slug = workos_room_role(resource)
        if slug and slug not in roles:
            roles.append(slug)
    return roles


def workos_roles_for_key(role: str, resources: list[str]) -> list[str]:
    """Every WorkOS role a spare key carries: who they are + their rooms.
    This exact list is assigned to the membership on pickup/lend and stops
    opening anything when the membership is deactivated on take-back."""
    roles = [workos_role_slug(role)]
    for slug in workos_room_roles(resources):
        if slug not in roles:
            roles.append(slug)
    return roles


def workos_role_mapping() -> dict:
    """The live room/borrower -> WorkOS role map, for /api/evidence."""
    return {
        "borrower_roles": {role: workos_role_slug(role)
                           for role in WORKOS_BORROWER_ROLES},
        "room_roles": {room: workos_room_role(room)
                       for room in WORKOS_ROOM_ROLES},
        "never_lent_have_no_workos_role": sorted(NEVER_LENT),
    }


def classify_question(text: str) -> str | None:
    """Map a plain question to a resource, longest keyword wins.

    Whole words only (plurals allowed): substring matching sent
    "carpet" to the cat and "look" to the bathroom. A dog question is
    not a cat question: the manual keeps Miso's notes, no dog's, so
    dog-only questions classify as nothing and the agent says so
    plainly instead of refusing a cat room the asker never asked for.
    """
    # Normal typing/paste variants: curly apostrophes and the several
    # Unicode hyphens people paste in "Wi-Fi" all mean the plain thing.
    lowered = (text or "").lower().replace("\u2019", "'")
    lowered = re.sub(r"[\u2010-\u2015\u2212]", "-", lowered)
    # Explicit pairings beat single keywords: "wifi code" is the Wi-Fi
    # password (not the door code) and "door password" is the door code
    # (not Wi-Fi) — longest-keyword alone got both backwards live.
    if re.search(r"\b(alarm|burglar)\b", lowered):
        return "alarm"
    if re.search(r"\b(wifi|wi-fi|wi fi|internet|network|router)\b", lowered) \
            and re.search(r"\b(code|passcode|password|pasword|passwrd)\b",
                          lowered):
        return "wifi"
    if re.search(r"\b(door|entrance|entry|front)\b", lowered) \
            and re.search(r"\b(code|passcode|password|pasword|passwrd|lock)\b",
                          lowered):
        return "front_door"
    dog_only = bool(re.search(r"\bdogs?\b", lowered)) and not re.search(
        r"\b(cat|kitty|miso)\b", lowered)
    best, best_len = None, 0
    for resource, spec in RESOURCES.items():
        if dog_only and resource == "cat":
            continue
        for word in spec["words"]:
            if re.search(r"\b" + re.escape(word) + r"s?\b", lowered) \
                    and len(word) > best_len:
                best, best_len = resource, len(word)
    return best


def key_status(key: dict, today: str) -> str:
    """Derived status for a stored key on a given ISO date (YYYY-MM-DD).

    Stored statuses are only the terminal ones the owner/agent set
    (revoked, expired). Scheduled/active fall out of the dates, so a key
    cannot quietly stay active past its end date.
    """
    if key.get("status") in ("revoked", "expired"):
        return key["status"]
    if today < key["starts_on"]:
        return "scheduled"
    if today > key["ends_on"]:
        return "expired"
    return "active"


def can_access(key: dict | None, resource: str, today: str) -> tuple[bool, str]:
    """(allowed, reason) for one person asking about one resource."""
    label = RESOURCES[resource]["label"]
    if resource in NEVER_LENT:
        return False, f"{label} is never lent on a spare key."
    if key is None:
        return False, "You do not hold a spare key for this house."
    status = key_status(key, today)
    if status == "scheduled":
        return False, (f"Your key starts on {key['starts_on']}. "
                       "It does not open anything yet.")
    if status == "expired":
        return False, (f"Your key ended on {key['ends_on']} and was taken "
                       "back. It opens nothing now.")
    if status == "revoked":
        return False, "Your key was taken back early. It opens nothing now."
    if resource not in key.get("resources", []):
        rooms = ", ".join(RESOURCES[r]["label"] for r in key.get("resources", []))
        return False, f"That is not on your key. Your key covers: {rooms}."
    return True, f"On your key until {key['ends_on']}."


def validate_lend(role: str, resources: list[str], starts_on: str,
                  ends_on: str) -> str | None:
    """Return a plain error string, or None if the lend is allowed."""
    if not isinstance(role, str) or role not in ROLE_PRESETS:
        return f"Unknown role '{role}'."
    if not isinstance(resources, list) or not all(
            isinstance(r, str) for r in resources):
        return "Rooms must be a plain list of room names."
    if not resources:
        return "A key with no rooms on it opens nothing. Pick at least one."
    unknown = [r for r in resources if r not in RESOURCES]
    if unknown:
        return f"Unknown room(s): {', '.join(unknown)}."
    banned = [RESOURCES[r]["label"] for r in resources if r in NEVER_LENT]
    if banned:
        return f"Never lent, even by the owner here: {', '.join(banned)}."
    if ends_on < starts_on:
        return "The key ends before it starts."
    return None
