# Keys Back — demo

The canonical 60-second script is [DEMO_SCRIPT.md](DEMO_SCRIPT.md);
this file is the short version of the same take, kept in step with it.

One line: "I lend a spare key for the weekend, and my agent takes it
back itself on Monday."

1. **0–10s — the key board.** Maya the cat sitter's key is out, Leo
   the cleaner's is not yet, Priya's guest key and Tom the
   ex-roommate's key are stamped KEY BACK.
2. **10–25s — ask as Maya.** "How do I feed Miso?" answered. "What's
   the alarm code?" refused — never lent. Her rooms are WorkOS roles
   (`room-cat`, `room-kitchen`, `room-wifi`); the alarm has no role.
3. **25–40s — lend Ana a guest key** (Wi-Fi + kitchen, PIN 2468). Real
   mode: WorkOS invitation as guest, room roles assigned to her
   membership on pickup. Demo house: labelled local fallback.
4. **40–55s — Monday.** Fast-forward +3 days: the KEY BACK stamp lands
   on Maya's key by itself, house notebook gets the dated line. Real
   mode: her WorkOS membership is deactivated, room roles open
   nothing, sign-ins revoked.
5. **55–60s — proof.** Ask as Maya again: refused.
   "Everyone has lent access they never took back. Keys Back takes it
   back itself."

If there's a spare beat, flash the Haggle Fee page: Rosa, the house
manager, opens the cleaning fee / deposit at $120; a regular guest who
will leave the apartment tidy and names $95 lands at $95, and DEAL locks
the agreed fee on the board (typed haggle is the labelled demo fallback
unless Deepgram voice is live).

Honest lines: seeded demo house and invented codes; WorkOS through a
Sprites custom API connector, no native WorkOS connector; the
calendar fast-forward stands in for waiting until Monday.
