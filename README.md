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
guest key already expired, and Tom the ex-roommate's key was taken back
early. Fast-forward the house calendar and watch the KEY BACK stamp land on
Maya's key on its own; then ask the agent as Maya and get refused.

Keys Back also carries the **integrated Last Price fee haggle**: Rosa,
the house manager, sets the house's cleaning fee / deposit at $120, you
haggle her down in the "Haggle the deposit / cleaning fee" section (a
good argument lands around $95), and **DEAL**
locks the agreed fee onto the key board and into the house notebook.
Voice haggling runs on Deepgram when the connector is live on the Sprite;
typed haggle is a labelled demo fallback. Keys Back shares its Sprite
with the standalone Last Price game — the shared launcher proxies that
app at `/last-price`, while Keys Back (including this module) stays at
`/` with root-relative paths. See "Last Price fee haggle" below.

## Design: the hotel key wall

Sources and what was copied from each: [INSPIRATION.md](INSPIRATION.md).

The interface is the wall itself (copied from Pinterest references of a
hotel key wall and a single brass key on a hook, with sparse Swiss
editorial type): a dark walnut panel with plank seams fills the page, and every borrower is an oval brass tag engraved
with its number, name, role, countdown and rooms, hanging from a brass
hook peg and ring in rows — not cards in a grid. Returned tags go dull
with the red **KEY BACK** stamp. The board opens with sparse type beside
one big brass key and oval tag with lots of empty panel around it.
Rooms are smaller oval tags on the same wall; the alarm, documents
drawer and family photos sit below as empty hooks marked "no key",
because no spare key can include them. The lend form's room picker uses
the same oval tags (bright brass when on the key, dark panel when not),
forms and Rosa's fee haggle sit on flat cream sheets, and the house
notebook is a ruled ledger. Cormorant Garamond for engraved names and
headlines, Space Grotesk for everything else, warm brass and walnut
throughout. Desktop shows four tags across, tablet two, phone one;
all functionality, ids, APIs, roles and the self-revoke sweep are
unchanged by the design.

Real photographs sit in the same wall: a brass hotel key rack beside the
hero type (Maya's tag hangs over it), keys being handed over on the lend
page, a numbered key pegboard on the rooms page, and a key left in a
door lock in the notebook. All four are free to use under the Pexels
License, self-hosted as WebP under `photos/` (never hotlinked), with
credits in `photos/CREDITS.md`, `/api/evidence` and here (not in the visible UI):

- `photos/hotel-key-rack.webp` — Alex Gonzo, https://www.pexels.com/photo/a-row-of-bells-hanging-on-a-wooden-shelf-27101225/
- `photos/handing-over-keys.webp` — Alena Darmel, https://www.pexels.com/photo/a-person-giving-a-bundle-of-keys-to-another-person-7642000/
- `photos/key-pegboard.webp` — halilibrahimxq, https://www.pexels.com/photo/a-variety-of-keys-hanging-on-hooks-18101862/
- `photos/key-in-door.webp` — Henry Acevedo, https://www.pexels.com/photo/key-in-door-20270229/

## Last Price fee haggle (integrated)

The deposit/cleaning-fee haggle is the Last Price fee haggle built
into Keys Back (`haggle.py`, self-contained): deterministic argument
scoring (regular guest, competitor, long stay, budget, small/tidy
apartment, complaint), patience, named-offer handling ("$95",
"95 dollars") and a code-guarded floor, applied to the house fee. The
standalone game's sweater stays in the standalone game.

- Rosa, the house manager, opens the cleaning fee / deposit at **$120**;
  a good first argument (regular guest, leaves the place tidy, names
  $95) typically lands at **$95**.
- **Deepgram voice when the connector is live**: with
  `DEEPGRAM_CONNECTION_ID` set, the mic records to
  `POST /api/haggle/voice`, Deepgram STT (via the Sprites connector
  gateway, key never on the Sprite) transcribes it, and Rosa's reply
  comes back as Deepgram TTS audio. Without the connector the mic says
  so plainly and **typed haggle is the labelled demo fallback**
  (`POST /api/haggle`, `input_mode: "typed_demo_fallback"` everywhere).
  No Deepgram call is ever faked.
- **DEAL locks the agreed fee** (`POST /api/haggle/deal`, or saying
  "deal" once the haggle has moved): the agreed price is persisted in
  `data/house.json`, shown on the key board (agreed-fee strip + haggle
  card), written as a dated `last_price_deal` line in the house
  notebook/audit log, and reported under `last_price` in
  `/api/evidence`. After DEAL the haggle is closed — a second deal or
  another round is refused (409) until the demo house is reset.
- **The floor is guarded in code, never sent to the client.** Every
  price passes through `guard_price()` in `haggle.py`, so no argument,
  offer, threat or plea can take the fee below Rosa's secret floor;
  board, haggle and evidence payloads carry no `floor_price` field.
- **Shared Sprite, honestly**: Keys Back and the standalone Last Price
  game share one Sprite via `../shared-launcher.py` — Keys Back at
  `/`, standalone Last Price at `/last-price`. This integrated module
  lives inside Keys Back; its paths (`/api/haggle`, `/api/haggle/deal`,
  `/api/haggle/voice`) stay root-relative and the proxy routing is
  unchanged.

## Why this problem

Everyone has lent access they never took back: the ex-roommate who still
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
31 Dec 2026 is crowded with ugly-sweater knitters, family-memory/promise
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
  REST API (AuthKit authorize, code exchange, invitations, membership
  role assignment and deactivation) using only `urllib`, reached
  through the connector gateway (`WORKOS_CONNECTION_ID`), which injects
  the API key as the Bearer credential. There is no native WorkOS
  connector in this setup, and `/api/evidence` says so:
  `native_sprites_workos_connector: false`,
  `workos_gateway_mode: true`, `workos_api_key_configured: false`.
- **Two verified dashboard blockers, labelled in evidence.** The
  connector's WorkOS API key currently lacks the `user_creds:write`
  scope, so creating an invitation returns 403 `insufficient_scope`
  (listing needs `user_creds:read`) and lend fails plainly with no key
  put on the board. And the gateway injects the Bearer key but not the
  `client_secret` body field AuthKit code exchange needs, so the
  sign-in callback returns `invalid_client` until the connector is
  configured to inject it. `WORKOS_INVITATIONS_BLOCKED=1` /
  `WORKOS_AUTH_EXCHANGE_BLOCKED=1` surface both in
  `workos_known_blockers` and the page banner; unset each flag once
  its dashboard fix lands. Organization and role reads through the
  gateway are verified working.
- **The WorkOS API key does not live on this Sprite** in gateway mode:
  it stays in the Sprites custom API connector and is never sent to
  the browser or written to the audit log. (Direct-key mode with
  `WORKOS_API_KEY` in the server environment is still supported for
  local runs.) What WorkOS + the owner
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
- **Last Price fee haggle is a demo module.** The $120 fee, Rosa and
  the agreed price are seeded-demo fiction like the rest of the house;
  no real deposit is taken or held, and anyone with the link can haggle
  and press DEAL (like asking the agent). Deepgram voice is real only
  when `DEEPGRAM_CONNECTION_ID` is configured on the Sprite and voice
  is not blocked — check `last_price.deepgram_configured` and
  `last_price.deepgram_voice_blocked` on `/api/evidence` before
  claiming voice. On the shared keys-back Sprite the Deepgram
  connector's access prefix is still `last-price`, so the gateway
  answers 403 and `DEEPGRAM_VOICE_BLOCKED=1` labels typed haggle as
  the demo fallback until the prefix is changed to `keys-back`. The
  standalone Last Price game at `/last-price` is a separate app sharing
  this Sprite through the shared-launcher proxy, not part of Keys Back.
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
code?"), haggle Rosa down from $120 toward $95 on the cleaning fee
and press DEAL to lock the agreed fee on the board, lend a spare key
with the demo PIN `2468`, then fast-forward
the house calendar +3 days and watch the KEY BACK stamp land on Maya's
key, then ask as Maya again and get refused. "Reset the demo house" at
the bottom reseeds for another take; the house notebook is never
cleared.

Tests (68: policy, room→WorkOS role mapping, board states, ask
filtering, hero expiry sweep, lend/take-back, pickup role assignment,
labelled local fallback, household language, persistence, custom
WorkOS wrapper, HTTP, and the Last Price fee haggle — floor guard, no floor
in any client payload, DEAL locking/persistence/audit/evidence, typed
and Deepgram-voice haggle paths):

```bash
python3 -m unittest discover -s tests -v
```

## Modes: real WorkOS vs local demo

`GET /api/evidence` always reports the live mode.

| | Demo mode (default locally) | Real mode |
|---|---|---|
| Trigger | client id missing, or neither connection id nor API key | client id + `WORKOS_CONNECTION_ID` (gateway) or `WORKOS_API_KEY` (direct) |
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
3. Create a Sprites **custom API connector** for WorkOS (API key held
   by the connector, with `user_creds:read` + `user_creds:write`
   scopes, and client_secret body injection for code exchange), set
   the environment below on the Sprite and restart. Role names may
   differ from the defaults — on the live house the room roles are the
   bare names (`front-door`, `wifi`, `cat`, `kitchen`, `plants`,
   `bathroom`, `boiler`) and every borrower role maps to the existing
   `member` role via `WORKOS_ROLE_*` env.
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
| `WORKOS_CONNECTION_ID` | unset | Sprites custom API connector id for WorkOS. With the client id, switches to real (gateway) mode; the gateway injects the API key, so no real key is in this environment |
| `WORKOS_API_KEY` | unset | Direct-mode WorkOS API key / AuthKit client secret (local runs). Server environment only |
| `WORKOS_INVITATIONS_BLOCKED` | unset | `1` labels the verified insufficient_scope invitation blocker in evidence until the connector key gets user_creds scopes |
| `WORKOS_AUTH_EXCHANGE_BLOCKED` | unset | `1` labels the verified invalid_client exchange blocker in evidence until the connector injects client_secret |
| `WORKOS_CLIENT_ID` | unset | WorkOS application client id (non-secret), needed in real mode |
| `WORKOS_ORG_ID` | unset | WorkOS organization representing the house; enables invitations + room-role assignment + membership deactivation |
| `KEYS_BACK_ORG_ID` | unset | Alias for `WORKOS_ORG_ID` |
| `WORKOS_API_BASE` | `https://api.workos.com` | WorkOS API base override for the custom wrapper (tests/proxies/gateway) |
| `WORKOS_AUTHORIZE_BASE` | `https://api.workos.com` | Browser-facing AuthKit authorize base override (never sprite.internal) |
| `KEYS_BACK_OWNER_EMAILS` | unset | Comma-separated allowlist; only these WorkOS users can lend/take back. Set this in real mode |
| `KEYS_BACK_PUBLIC_URL` | request host | Public origin for the AuthKit redirect URI |
| `KEYS_BACK_PIN` | `2468` | Demo-mode owner PIN (demo only, change it) |
| `KEYS_BACK_SECRET` | random per boot | Session-cookie signing secret; set it so sessions survive restarts |
| `KEYS_BACK_DATA_DIR` | `./data` | Key board + house notebook persistence (agreed Last Price fee included) |
| `DEEPGRAM_CONNECTION_ID` | unset | Sprites Deepgram connector id; set it and Last Price voice haggling (STT+TTS via the gateway) goes live. Unset = typed haggle, labelled demo fallback |
| `DEEPGRAM_VOICE_BLOCKED` | unset | `1` labels the verified connector-prefix voice blocker (403) in evidence; typed haggle stays the labelled demo fallback |
| `GATEWAY_BASE` | `http://sprite.internal/v1/gateway` | Sprites connector gateway base for Deepgram |
| `DEEPGRAM_STT_MODEL` | `nova-3` | Deepgram speech-to-text model |
| `DEEPGRAM_TTS_MODEL` | `aura-2-thalia-en` | Deepgram text-to-speech model (Rosa's voice) |
| `WORKOS_ROLE_CAT_SITTER` | `cat-sitter` | WorkOS role for the cat sitter (invitation) |
| `WORKOS_ROLE_CLEANER` | `cleaner` | WorkOS role for the cleaner (invitation) |
| `WORKOS_ROLE_GUEST` | `guest` | WorkOS role for a guest (invitation) |
| `WORKOS_ROLE_FLATMATE` | `flatmate` | WorkOS role for a roommate (invitation; slug kept for the live dashboard) |
| `WORKOS_ROLE_LANDLORD` | `landlord` | WorkOS role for the landlord (invitation) |
| `WORKOS_ROLE_CUSTOM` | `custom` | WorkOS role for someone else (invitation) |
| `WORKOS_ROLE_ROOM_FRONT_DOOR` | `room-front-door` | WorkOS room role: front door |
| `WORKOS_ROLE_ROOM_WIFI` | `room-wifi` | WorkOS room role: Wi-Fi |
| `WORKOS_ROLE_ROOM_CAT` | `room-cat` | WorkOS room role: Miso the cat |
| `WORKOS_ROLE_ROOM_KITCHEN` | `room-kitchen` | WorkOS room role: kitchen |
| `WORKOS_ROLE_ROOM_PLANTS` | `room-plants` | WorkOS room role: plants |
| `WORKOS_ROLE_ROOM_BATHROOM` | `room-bathroom` | WorkOS room role: bathroom |
| `WORKOS_ROLE_ROOM_BOILER` | `room-boiler` | WorkOS room role: heating (slug kept for the live dashboard) |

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
- `last_price`: the integrated module — `start_price: 120` (USD), current
  price/status, `agreed_fee` once DEAL locks it, `floor_guard` naming
  the code guard (the floor value itself is never in the payload),
  `deepgram_configured` (claim voice only if `true`; otherwise typed
  haggle is the labelled demo fallback), and `standalone_path:
  "/last-price"` for the separate Last Price app sharing this Sprite.
- After fast-forwarding past a key's last day: `last_take_back` shows
  the KEY BACK stamp record, `/api/board` shows that key stamped, and
  asking as that person is refused.

## API

| Route | What |
|---|---|
| `GET /` | Board page: who holds a spare key right now (phone-first) |
| `GET /rooms` | Rooms page: who can open what + ask the house agent |
| `GET /lend` | Lend page: owner lends a spare key |
| `GET /haggle-fee` | Haggle Fee page: Last Price fee haggle with Rosa |
| `GET /notebook` | Notebook page: dated proof + demo reset |
| `GET /favicon.svg`, `GET /og.svg` | House-mark logo / social card |
| `GET /api/board` | Spare keys with derived status, KEY BACK stamp, borrower + room WorkOS roles, `last_take_back`, `last_price` (current/agreed fee, never the floor), board date; never includes house-manual secrets |
| `POST /api/ask` `{question, as?}` | Ask the agent; demo `as` is an email or `owner`, real mode uses the WorkOS session |
| `POST /api/keys` | Owner lends a key (WorkOS invitation first in real mode; a failed invitation lends nothing) |
| `POST /api/keys/<id>/take-back` | Owner takes a key back early |
| `POST /api/clock/advance` `{days}` | Owner-only calendar fast-forward (demo); runs the expiry sweep and returns `taken_back` + `taken_back_details` with the KEY BACK stamp |
| `POST /api/reset` | Owner-only demo reseed (audit kept; Last Price fee haggle resets to $120) |
| `POST /api/haggle` `{text, name?}` | Last Price module: one typed haggle round over the cleaning fee/deposit (labelled demo fallback); returns Rosa's reply, price, drop, reasons — never the floor |
| `POST /api/haggle/deal` `{name?}` | DEAL: lock the agreed fee on the key board + house notebook (409 if already locked) |
| `POST /api/haggle/voice` (raw audio) | Deepgram voice haggle when the connector is live: STT transcript haggled, reply returned with TTS audio; 400 naming the typed demo fallback when not configured |
| `GET /api/audit?limit=50` | Append-only audit entries, newest first |
| `GET /api/evidence` | Live mode, custom-API-connector disclosure, room→WorkOS role mapping, board counts, last take-back |
| `GET /api/health`, `GET /api/me` | Liveness; current WorkOS session email |
| `GET /auth/login`, `/auth/callback`, `/auth/logout` | AuthKit flow (real mode) |

## Files

- `app.py` — server, key board, hero expiry sweep, agent answers, house notebook, page (stdlib only)
- `haggle.py` — integrated Last Price fee haggle: Rosa (house manager) fee haggle in dollars, argument scoring, code-guarded floor (Deepgram voice wiring is in `app.py`)
- `policy.py` — rooms, borrower presets, room→WorkOS role mapping, never-lent list, question matching, access decisions
- `workos_client.py` — Sprites custom API connector wrapper for WorkOS: AuthKit, invitations, membership role assignment + deactivation
- `tests/test_keys_back.py` — 68 policy, house, role-mapping, wrapper, HTTP and Last Price fee-haggle tests
- `photos/` — four self-hosted WebP photographs (Pexels License, credits above)
- `start.sh` — executable start script (`./start.sh`, `PORT` env)
- `.env.example` — every environment variable, defaults filled in
- `DEMO_SCRIPT.md` — the 60-second demo script (`DEMO.md` points here)
- `X_POST.md` — draft post tagging @flydotio (not posted)
- `FORM_ANSWERS.md` — submission form answers with placeholders

Built for Fly Hack-mas (WorkOS partner track, M5Stack StopWatch).
Deadline Jan 2, 08:59 WAT (UTC+1).


Live verification 2026-12-31: WorkOS invitation lend (role member, room roles wifi/kitchen pending pickup), take-back invitation revoke, and expiry-sweep revoke all verified via the connector gateway with the scoped key. AuthKit code exchange still returns `invalid_client` (connector injects Bearer only, not the `client_secret` body field; refresh-token grant passes client auth but no refresh token exists without sign-in), so the labelled demo PIN picker is restored alongside WorkOS mode (`demo_pin_fallback: true` in evidence) for judges. No secret is on the Sprite.
