# Keys Back

**Lend a spare key to the cat sitter, the cleaner, a guest — only the
rooms they need, only until Sunday. Your agent takes it back itself on
Monday.**

Your personal agent lives on a Fly Sprite and keeps the house manual:
door code, Wi-Fi, how the cat is fed, which plants get watered. When you
go away, you lend a spare key from the board. The borrower signs in with
WorkOS, asks the agent, and it answers for their rooms and no others —
Maya the cat sitter gets Miso's feeding times and the Wi-Fi; the alarm
code, documents drawer and family photos are never lent, to anyone, and
that rule is in the code, not just hidden in the form. Rooms are real
WorkOS roles: who they are to the house (`cat-sitter`, `cleaner`,
`guest`, ...) goes on the invitation, and one role per room
(`room-cat`, `room-kitchen`, `room-wifi`, ...) is assigned to their
membership when they pick the key up. When the end date passes, the
agent takes the key back itself: the WorkOS organization membership is
deactivated, so those room roles open nothing and that person's
sessions for the house are revoked, and the board slams a **KEY BACK**
stamp on the key with a dated house-notebook line as proof. Ask as Maya
after that and the agent refuses her. You can also take any key back
early, one tap.

The seeded demo house shows the whole story at a glance: Maya's cat-sitter
key is out until +2 days, Leo the cleaner's key starts in 3 days, Priya's
guest key already expired, and Tom the ex-flatmate's key was taken back
early. Fast-forward the house calendar and watch the KEY BACK stamp land on
Maya's key on its own; then ask the agent as Maya and get refused.

## Design reference

The page layout follows the **Bliss Smart Home App** design on Pinterest:
https://co.pinterest.com/pin/bliss-smart-home-app-design--4011087179024326/
Recreated in CSS only — no assets, images or code copied from the pin.

What was copied from it, adapted to spare keys:

- The calm home-dashboard hierarchy: a greeting header with the house
  name, then soft rounded status cards ("home at a glance": keys out,
  keys back, today at the house) instead of a form-first page.
- The **manage-rooms grid of soft rounded room tiles**: two columns of
  pastel tiles (front door, Wi-Fi, Miso the cat, kitchen, plants,
  bathroom, boiler), each with a line icon and a live status line naming
  who can open it right now. The same tiles are the room picker in the
  lend form — tap a tile to put that room on the key or take it off.
  The alarm, documents drawer and family photos get no tile: they sit in
  a dashed "Never lent, to anyone" list with a lock and "NO KEY", because
  no spare key can include them.
- The **family-members row**: borrowers as a sideways-scrolling row of
  avatar cards with a status dot (green key out, amber not yet, grey key
  back), their role to the house and when the key is due back; tapping a
  person sets "Who's asking?" so you can ask the agent as them. The full
  key cards sit underneath with rooms, notes and take-back.
- Device/status-card language throughout: pill key states, room tags on
  each key, and the house notebook as a dotted activity list. The
  **KEY BACK** stamp stays the loud moment on an otherwise calm page.

Phone-first, solid pastel tints, no gradients. All functionality, ids,
APIs, roles, the self-revoke sweep and the honest custom-connector
wording are unchanged — this was a UI and copy-clarity pass only.

## Why this problem

Everyone has lent access they never took back: the ex-flatmate who still
has the Wi-Fi and alarm code, the cleaner from two years ago, the sitter
with a photo of your door code, the guest on your location sharing.
Access outliving its purpose is the same failure at work — one 2026
roundup of the research reports 47% of former employees still had access
to company apps after leaving, and 56% of those admitted logging in
afterwards (https://littlebigtech.co.uk/blog/the-ex-employee-access-problem-how-many-former-staff-can-still-log-in/).
Companies buy identity platforms to fix that. Homes lend keys on trust
and memory, and memory loses. Keys Back is the home version: every lend
has an end date, and the take-back does not depend on anyone remembering.

## Winner pattern, twisted

Time-boxed access that hands itself over — or back — without a human
remembering is a proven hackathon winner shape. "Clock Wallet", a dead
man's switch that releases crypto to a preselected person if the owner
stops checking in, won the grand prize at the Tokyo Bitcoin Cash
hackathon (https://api.news.ops.bitcoin.com/dead-mans-switch-app-wins-tokyo-hackathon-for-bitcoin-cash-grand-prize/).
"Dead Man's Block", a fail-safe trigger that releases digital wills to
designated beneficiaries, took first place at the Distributed: Markets
hackathon (https://www.nasdaq.com/articles/this-hackathon-winner-can-help-pass-on-your-bitcoins-after-you-die-2017-03-02).

Keys Back twists that pattern from death to everyday life, and reverses
the direction: not "release everything when I vanish" but "lend a little,
for a named person, for named rooms, and take it back on schedule while
I'm on holiday." The nostalgic half is the board of labelled keys on
hooks by the front door and the note on the fridge. The recent half is
identity-per-person-and-purpose: WorkOS now gives even AI agents their
own scoped, revocable identities (https://workos.com/docs/agent-auth);
Keys Back applies the same discipline to the humans around your house.

## Why WorkOS + Sprites are the hero, not bolted on

- **A spare key is a WorkOS organization membership, and rooms are
  WorkOS roles.** The house is the organization. Lending sends a WorkOS
  invitation with who they are to the house (`cat-sitter`, `cleaner`,
  `guest`, `flatmate`, `landlord`) and an expiry. An invitation carries
  one role, so the room roles (`room-front-door`, `room-cat`,
  `room-kitchen`, `room-wifi`, `room-plants`, `room-bathroom`,
  `room-boiler`) are assigned to the membership as `role_slugs` when
  they pick the key up by signing in through AuthKit — or straight away
  on lend when lending again to someone whose WorkOS user is already
  known. Role names live in `policy.py` and every one can be renamed
  from the environment (`WORKOS_ROLE_*`, table below) to match the
  dashboard. The alarm, documents drawer and family photos have no
  room role at all: there is nothing to assign, so no lend can grant
  them. Signing in is how the agent knows who is asking, and the answer
  is filtered by that person's key.
- **Taking the key back is a WorkOS operation with teeth.** The expiry
  sweep runs on every read, so a key whose time ran out while the
  Sprite slept is taken back at the next wake, exactly once: board
  stamps it **KEY BACK**, the house notebook gets a dated line, and
  asking as that person is refused from then on. In real mode that
  take-back deactivates the organization membership — sets it inactive
  so the room roles open nothing, revokes the user's sessions for that
  organization, and revokes pending invitations for their email
  (https://workos.com/blog/organization-membership-deactivate-vs-delete).
  A key that was never picked up has its invitation revoked instead.
  Remove WorkOS and there is no product left, just a list.
- **Sprite persistence is the board and the sweep.** Keys, the demo
  clock offset and the append-only audit log live on disk
  (`data/house.json`, `data/audit.jsonl`). The expiry sweep runs on
  every read, so a key whose end date passed while the Sprite slept is
  taken back at the next wake, exactly once, with an audit line — not
  forgotten because nobody opened the page that day.
- **The agent is the house manual.** Borrowers do not get a document;
  they ask ("How do I feed Miso?") and get the one answer their key
  covers, or a plain refusal naming the reason: not started yet, not on
  your key, already taken back.

## The field, and the lane this runs in

Hack-mas Show & Tell (https://community.fly.io/c/show-tell/20) as of
31 Dec 2026 is crowded with ugly-sweater knitters, auntie memory/promise
agents, GitHub brief filers, deadline/freebie guards, and security gates
that invite attacks on the agent (Unshakeable, Memory Customs,
AgentPatchGate, ZeroTrust ReproLab). The closest neighbour is Bus Factor,
which rehearses what breaks at home if one person cannot be reached
(https://community.fly.io/t/bus-factor-every-night-my-agent-pretends-one-person-cant-be-reached-hack-mas/29465)
— a household-knowledge drill, not lending. Searching the forum for
house sitter / cleaner / guest access / spare key returned no entries.
Nobody in the searchable field is lending time-boxed access to named
people and taking it back; that lane is empty as far as search can tell.

## Honest caveats (read before judging)

- **No native WorkOS connector — the real handicap of this slot.**
  WorkOS is reached through a **Sprites custom API connector**: a small
  hand-written wrapper (`workos_client.py`) around the public WorkOS
  REST API (AuthKit authorize, code exchange, userinfo, invitations,
  membership role assignment and deactivation) using only `urllib`.
  There is no native WorkOS connector in this setup, no credential is
  injected by Sprites, and `/api/evidence` says so:
  `native_sprites_workos_connector: false`. `WORKOS_API_BASE` can point
  the wrapper at a custom-connector gateway URL, but the AuthKit code
  exchange still needs the client secret server-side, so this build
  does not claim the WorkOS key stays off the Sprite.
- **The WorkOS API key lives in this server's environment** (it is the
  AuthKit `client_secret` and the Bearer key for invitations). It is
  never sent to the browser or written to the audit log, but it is on
  the machine running Keys Back. For production, run Keys Back apart
  from the agent's own shell (separate service or secret manager) and
  give the agent only the ask endpoint. What WorkOS + the owner
  allowlist already stop today: a stranger with the link can ask and be
  refused, a key holder cannot lend keys, and only the allowlisted
  owner can lend, take back, move the demo clock or reset.
- **Swap option, weighed honestly.** Box, Pinecone and Deepgram have
  native Sprites connectors, so any of those slots would remove the
  connector handicap. But this concept is identity all the way down —
  invitation, role, session revocation — so swapping partners would
  mean a different product, not the same product with a better
  connector, and the Box lane already has research-airlock entries.
  Keys Back stays in the WorkOS slot and takes the handicap openly; the
  judge from WorkOS is also the judge most likely to recognise
  membership deactivation as the right primitive.
- **Seeded demo house.** Invented people, invented codes (the door code
  and Wi-Fi password on the board are fake and labelled demo). No real
  lock, alarm or account is touched. Production would pair each room
  with the real thing it stands for — smart-lock code, guest Wi-Fi,
  shared album — and rotate the shared secret on take-back, which the
  audit log already records as the moment to do it.
- **Demo clock.** Advancing the board date is owner-only, audit-logged,
  and exists so a judge can watch an expiry in a minute. In real mode
  the same sweep runs against the real date whenever the Sprite wakes;
  moving the demo clock in real mode would expire keys early in this
  app, so treat it as a demo control, not a feature.
- **Membership linking and the labelled local fallback.** Room roles
  are assigned to the real WorkOS membership when the borrower signs
  in and picks the key up (AuthKit callback), or on lend for a known
  borrower; take-back then deactivates that membership. A key whose
  invitation was never accepted gets the invitation revoked. Signing
  in after the key already came back assigns nothing — it cannot
  resurrect the key. Whenever no WorkOS call happens (demo mode, no
  org id, no membership linked, or a failed call), the board and the
  notebook say **"Local fallback (labelled): rooms kept on this board
  only, no WorkOS call made"** instead of pretending.

## Run it

Python 3.10+, standard library only, no installs.

```bash
cd keys-back
./start.sh                # http://localhost:8080 (PORT env to change)
python3 app.py            # same thing, direct
```

Open the page: Maya's key is out, Leo's is coming, two keys are back.
Ask the agent as Maya ("How do I feed Miso?" then "What's the alarm
code?"), lend a spare key with the demo PIN `2468`, then fast-forward
the house calendar +3 days and watch the KEY BACK stamp land on Maya's
key, then ask as Maya again and get refused. "Reset the demo house" at
the bottom reseeds for another take; the house notebook is never
cleared.

Tests (34: policy, room→WorkOS role mapping, board states, ask
filtering, hero expiry sweep, lend/take-back, pickup role assignment,
labelled local fallback, household language, persistence, custom
WorkOS wrapper, HTTP):

```bash
python3 -m unittest discover -s tests -v
```

## Modes: real WorkOS vs local demo

`GET /api/evidence` always reports the live mode.

| | Demo mode (default locally) | Real mode |
|---|---|---|
| Trigger | `WORKOS_API_KEY` or `WORKOS_CLIENT_ID` missing | both set |
| Who is asking | person picker, labelled demo | WorkOS AuthKit session email, matched to a spare key; identity is never taken from a form field |
| Owner actions | local PIN (`KEYS_BACK_PIN`, default `2468`) | allowlisted WorkOS owner only (`KEYS_BACK_OWNER_EMAILS`) |
| Lend / take back | recorded on the board + notebook, labelled local fallback | Invitation with borrower role on lend, room roles assigned to the membership on pickup (or on lend for a known borrower); membership deactivation (room roles open nothing, sessions revoked) or invitation revocation on take-back, when `WORKOS_ORG_ID` is set |

## WorkOS setup (real mode, Sprites custom API connector)

1. In the WorkOS dashboard, create an application with AuthKit enabled
   and an organization for the house. Note the **Client ID**, an **API
   key** and the **organization id**, and set the redirect URI to
   `https://<your-sprite-url>/auth/callback`.
2. Create the roles. Who they are to the house: `cat-sitter`,
   `cleaner`, `guest`, `flatmate`, `landlord`, `custom`. One per room:
   `room-front-door`, `room-wifi`, `room-cat`, `room-kitchen`,
   `room-plants`, `room-bathroom`, `room-boiler`. (No roles for alarm,
   documents or photos — never lent.) Enable **Multiple Roles** so a
   membership can carry who-they-are plus their rooms. If your
   dashboard roles have different names, set the matching
   `WORKOS_ROLE_*` env vars instead of renaming anything in code.
3. Set the environment below on the Sprite and restart with
   `./start.sh`. There is no native connector to create; this is the
   custom API connector wrapper calling WorkOS directly.
4. Lend a spare key to a real email: the invitation goes out through
   the wrapper with the borrower role, they sign in through AuthKit,
   the callback assigns the room roles to their membership, and expiry
   or take-back deactivates it. Lending again to the same person
   assigns the new room roles on lend.
5. Check `/api/evidence` (next section) before recording or submitting.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8080` | Listen port |
| `WORKOS_API_KEY` | unset | WorkOS API key / AuthKit client secret. With the client id, switches to real mode. Server environment only |
| `WORKOS_CLIENT_ID` | unset | WorkOS application client id (non-secret), needed in real mode |
| `WORKOS_ORG_ID` | unset | WorkOS organization representing the house; enables invitations + room-role assignment + membership deactivation |
| `KEYS_BACK_ORG_ID` | unset | Alias for `WORKOS_ORG_ID` |
| `WORKOS_API_BASE` | `https://api.workos.com` | WorkOS API base override for the custom wrapper (tests/proxies/gateway) |
| `WORKOS_AUTHORIZE_BASE` | `WORKOS_API_BASE` | Browser-facing AuthKit authorize base override |
| `KEYS_BACK_OWNER_EMAILS` | unset | Comma-separated allowlist; only these WorkOS users can lend/take back. Set this in real mode |
| `KEYS_BACK_PUBLIC_URL` | request host | Public origin for the AuthKit redirect URI |
| `KEYS_BACK_PIN` | `2468` | Demo-mode owner PIN (demo only, change it) |
| `KEYS_BACK_SECRET` | random per boot | Session-cookie signing secret; set it so sessions survive restarts |
| `KEYS_BACK_DATA_DIR` | `./data` | Key board + house notebook persistence |
| `WORKOS_ROLE_CAT_SITTER` | `cat-sitter` | WorkOS role for the cat sitter (invitation) |
| `WORKOS_ROLE_CLEANER` | `cleaner` | WorkOS role for the cleaner (invitation) |
| `WORKOS_ROLE_GUEST` | `guest` | WorkOS role for a guest (invitation) |
| `WORKOS_ROLE_FLATMATE` | `flatmate` | WorkOS role for a flatmate (invitation) |
| `WORKOS_ROLE_LANDLORD` | `landlord` | WorkOS role for the landlord (invitation) |
| `WORKOS_ROLE_CUSTOM` | `custom` | WorkOS role for someone else (invitation) |
| `WORKOS_ROLE_ROOM_FRONT_DOOR` | `room-front-door` | WorkOS room role: front door |
| `WORKOS_ROLE_ROOM_WIFI` | `room-wifi` | WorkOS room role: Wi-Fi |
| `WORKOS_ROLE_ROOM_CAT` | `room-cat` | WorkOS room role: Miso the cat |
| `WORKOS_ROLE_ROOM_KITCHEN` | `room-kitchen` | WorkOS room role: kitchen |
| `WORKOS_ROLE_ROOM_PLANTS` | `room-plants` | WorkOS room role: plants |
| `WORKOS_ROLE_ROOM_BATHROOM` | `room-bathroom` | WorkOS room role: bathroom |
| `WORKOS_ROLE_ROOM_BOILER` | `room-boiler` | WorkOS room role: boiler & heating |

`.env.example` lists every variable above with the defaults filled in.

## Evidence check (before demo or submission)

```bash
curl -s https://<your-sprite-url>/api/evidence
curl -s https://<your-sprite-url>/api/board
curl -s "https://<your-sprite-url>/api/audit?limit=5"
```

On `/api/evidence`, confirm before claiming anything:

- `mode`: `"workos"` only if the API key + client id are really set;
  `"demo"` means the labelled local fallback, say so.
- `native_sprites_workos_connector: false` and `workos_integration`
  naming the Sprites custom API connector — this honesty is the claim.
- `workos_api_key_configured`, `workos_client_id_configured`,
  `workos_org_configured`, `owner_allowlist_configured`: all `true`
  for a real-mode demo.
- `rooms_mapped_to_workos_roles: true` and `workos_role_mapping`
  showing the borrower + room role names the dashboard must contain.
- `seeded_demo_house: true`, `real_locks_or_codes: false` — invented
  people and codes, always.
- After fast-forwarding past a key's last day: `last_take_back` shows
  the KEY BACK stamp record, `/api/board` shows that key stamped, and
  asking as that person is refused.

## API

| Route | What |
|---|---|
| `GET /` | Phone-first key board page |
| `GET /api/board` | Spare keys with derived status, KEY BACK stamp, borrower + room WorkOS roles, `last_take_back`, board date; never includes house-manual secrets |
| `POST /api/ask` `{question, as?}` | Ask the agent; demo `as` is an email or `owner`, real mode uses the WorkOS session |
| `POST /api/keys` | Owner lends a key (WorkOS invitation first in real mode; a failed invitation lends nothing) |
| `POST /api/keys/<id>/take-back` | Owner takes a key back early |
| `POST /api/clock/advance` `{days}` | Owner-only calendar fast-forward (demo); runs the expiry sweep and returns `taken_back` + `taken_back_details` with the KEY BACK stamp |
| `POST /api/reset` | Owner-only demo reseed (audit kept) |
| `GET /api/audit?limit=50` | Append-only audit entries, newest first |
| `GET /api/evidence` | Live mode, custom-API-connector disclosure, room→WorkOS role mapping, board counts, last take-back |
| `GET /api/health`, `GET /api/me` | Liveness; current WorkOS session email |
| `GET /auth/login`, `/auth/callback`, `/auth/logout` | AuthKit flow (real mode) |

## Files

- `app.py` — server, key board, hero expiry sweep, agent answers, house notebook, page (stdlib only)
- `policy.py` — rooms, borrower presets, room→WorkOS role mapping, never-lent list, question matching, access decisions
- `workos_client.py` — Sprites custom API connector wrapper for WorkOS: AuthKit, invitations, membership role assignment + deactivation
- `tests/test_keys_back.py` — 34 policy, house, role-mapping, wrapper and HTTP tests
- `start.sh` — executable start script (`./start.sh`, `PORT` env)
- `.env.example` — every environment variable, defaults filled in
- `DEMO_SCRIPT.md` — the 60-second demo script (`DEMO.md` points here)
- `X_POST.md` — draft post tagging @flydotio (not posted)
- `FORM_ANSWERS.md` — submission form answers with placeholders

Built for Fly Hack-mas (WorkOS partner track, M5Stack StopWatch).
Deadline Jan 2, 08:59 Lagos.
