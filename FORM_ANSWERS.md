# Keys Back — form answers (draft, not submitted)

Fill the placeholders after deploying and recording. Stop before the
final submit click for Fawaz's go-ahead.

## Name

Fawaz Ibrahim

## Email

fawazsibrahim@gmail.com

## Project name

Keys Back

## One-line pitch

Lend a spare key to the cat sitter, the cleaner, a guest — only the
rooms they need, only until Sunday. Your agent takes it back itself
on Monday.

## What it does

Keys Back is a personal agent on a Fly Sprite that keeps the house
manual (door code, Wi-Fi, how the cat is fed, which plants get
watered) and a board of labelled spare keys. The owner lends a key to
a named person for named rooms until a named date. The borrower signs
in with WorkOS and asks the agent; it answers for their rooms and no
others. The alarm, documents drawer and family photos are never lent
to anyone, enforced in code. When the end date passes, the agent
takes the key back itself — the board stamps it KEY BACK, the house
notebook gets a dated line, and asking as that person is refused from
then on. The owner can also take any key back early, one tap.

Keys Back also has the integrated Last Price fee haggle: Rosa, the
house manager, sets the cleaning fee / deposit at $120, the guest
haggles her down toward $95 (Deepgram voice when the connector is live
on the Sprite, typed
haggle as a labelled demo fallback), and DEAL locks the agreed fee onto
the key board and into the house notebook. Her floor is guarded in code
and never sent to the client. The standalone Last Price game shares
this Sprite at /last-price via the shared-launcher proxy; the module
inside Keys Back is separate and its paths stay root-relative.

Everyone has lent access they never took back: the ex-roommate who
still has the Wi-Fi and alarm code, the cleaner from two years ago,
the sitter with a photo of your door code. Access outliving its
purpose is the problem; every lend here has an end date and the
take-back doesn't depend on anyone remembering.

## How WorkOS and Sprites are used (honest version)

WorkOS is used through a Sprites custom API connector: a small
hand-written wrapper (`workos_client.py`) around the public WorkOS
REST API. There is no native WorkOS connector in this setup, and the
app says so on the page, in the README and at `/api/evidence`
(`native_sprites_workos_connector: false`). This build also does not
claim the WorkOS key stays off the Sprite; it lives in the server
environment and is never sent to the browser.

A spare key is a WorkOS organization membership, and rooms are real
WorkOS roles. Lending sends an invitation with who they are to the
house (cat-sitter, cleaner, guest, flatmate, landlord). One role per
room (room-front-door, room-cat, room-kitchen, room-wifi, room-plants,
room-bathroom, room-boiler) is assigned to their membership when they
sign in and pick the key up, or on lend for a returning borrower.
Role names are in code and renameable from the environment
(`WORKOS_ROLE_*`). Taking the key back — by expiry sweep or early —
deactivates the membership, so the room roles open nothing and that
person's sessions for the house are revoked; a key never picked up
has its invitation revoked instead. The Sprite holds the key board,
the house notebook and the expiry sweep on disk, so a key whose time
ran out while the Sprite slept is taken back at the next wake.

When no WorkOS call happens (demo mode, no org configured, nothing
linked yet, or a failed call), the board says "Local fallback
(labelled): rooms kept on this board only, no WorkOS call made"
instead of pretending.

## Demo instructions for judges

Open [LIVE URL]. The seeded demo house shows four keys: Maya the cat
sitter (key out), Leo the cleaner (not yet), Priya the guest and Tom
the ex-roommate (both KEY BACK). Ask as Maya: "How do I feed Miso?"
is answered, "What's the alarm code?" is refused. Haggle Rosa, the
house manager, down from $120 toward $95 on the cleaning fee / deposit
(talk to her if
Deepgram voice is live, otherwise the typed box is the labelled demo
fallback) and press DEAL — the agreed fee locks onto the board and
into the notebook, and /api/evidence reports it under last_price.
Lend a guest key
with the demo PIN 2468, then fast-forward the house calendar +3 days
and watch the KEY BACK stamp land on Maya's key by itself. Ask as
Maya again: refused. `/api/evidence` shows the live mode, the
room-to-WorkOS-role mapping and the custom-connector disclosure.

## Links

- Live app: https://keys-back-cav23.sprites.app/ (Board; also /rooms, /lend, /haggle-fee, /notebook)
- Repository: [REPO URL]
- Demo video (60s): [DEMO VIDEO URL]
- Sprite: [SPRITE NAME / URL]

## Built with

Python 3 standard library only (no installs), WorkOS AuthKit +
Organizations via the custom API connector wrapper, Fly Sprites for
the persistent agent, board and notebook, plus the integrated Last
Price fee haggle (haggle.py; Deepgram STT/TTS via the Sprites
connector gateway when configured, typed haggle as labelled demo
fallback). `./start.sh` runs it;
54 tests pass (`python3 -m unittest discover -s tests`).

## Caveats

Seeded demo house with invented people and codes; no real lock, alarm
or account is touched, and no real deposit is taken — the $120
cleaning fee and Rosa the house manager are demo fiction, though her floor
guard and the DEAL lock/audit are real code. Deepgram voice is live
only when the connector is configured on the Sprite (evidence says
which); the standalone Last Price game at /last-price shares the
Sprite through the shared-launcher proxy and is a separate app. The calendar fast-forward is a demo control
standing in for waiting until Monday; for real, the same sweep runs
on the real date whenever the Sprite wakes. Production would pair
each room with the real thing it stands for (smart-lock code, guest
Wi-Fi, shared album) and rotate the shared secret on take-back.
