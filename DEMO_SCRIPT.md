# Keys Back — 60-second demo script

One line: "I lend a spare key for the weekend, and my agent takes it
back itself on Monday."

Before recording: `./start.sh`, open the page on your phone (it's
phone-first), reset the demo house (owner PIN 2468) so Maya the cat
sitter's spare key is out. Check `/api/evidence` and say the mode out
loud: demo house with invented people and codes, or real WorkOS mode.
Never pass the seeded house off as a real home.

## Script

**0–10s — the key board.**
> "This is my key board. Maya's cat-sitting this weekend, Leo cleans
> Thursday, Priya's guest key already came back, and Tom moved out —
> his key was taken back early."

Point at the four hooks: KEY OUT, NOT YET, two stamped KEY BACK.

**10–25s — ask as Maya.**
Who's asking = Maya. "How do I feed Miso?" The agent answers: half a
tin, 8 and 6, she will act starved at 5, she is lying. Then: "What's
the alarm code?" Refused — never lent, to anyone.
> "She gets her rooms, not my house. Each room on her key is a WorkOS
> role — room-cat, room-kitchen, room-wifi. The alarm has no role at
> all, so no key can ever open it."

**25–40s — lend a spare key.**
Lend Ana a guest key, Wi-Fi + kitchen, today to +2 days, PIN 2468. It
appears on the board as KEY OUT.
> "In real mode that send is a WorkOS invitation as a guest, and her
> room roles go on her membership when she signs in and picks the key
> up. In this demo house it's kept on the board only — it says
> 'local fallback, labelled' right there, no pretending."

**40–55s — Monday. The hero moment.**
Fast-forward the house calendar +3 days. The big **KEY BACK** stamp
lands on Maya's key, the house notebook gets its dated line.
> "I didn't remember. The agent did. Her time was up, so it took the
> key back itself. In real mode that switches her WorkOS membership
> off — her room roles open nothing and she's signed out of the
> house."

**55–60s — proof.**
Ask as Maya again: refused, key taken back.
> "Everyone has lent access they never took back. Keys Back takes it
> back itself."

If there's time, flash the Haggle Fee page first: Rosa, the house
manager, opens the cleaning fee / deposit at $120. Type (or say, if
Deepgram voice is live) "Hi Rosa, I'm a regular guest and I'll leave the
apartment tidy — could you do $95?" and the fee drops to $95; press
DEAL and the agreed fee locks on the board. Typed haggle is the labelled
demo fallback when voice is not live — say so, don't fake it.

Then flash `/api/evidence`: the live mode, the
room-to-WorkOS-role mapping, and the honest line that WorkOS runs
through a Sprites custom API connector because there is no native
WorkOS connector in this setup.

## Honest lines to keep in

- Demo house, people and codes are invented and labelled.
- WorkOS via a Sprites custom API connector (hand-written wrapper);
  no native WorkOS connector, and no claim the WorkOS key stays off
  the Sprite.
- Fast-forwarding the calendar stands in for waiting until Monday;
  for real, the same check runs on the real date when the Sprite
  wakes.

## If something goes wrong live

- **Banner says demo house**: that's the labelled local fallback, not
  a failure. Say it and keep going; the stamp still lands.
- **Wrong PIN**: no key moves. That's the point — type 2468 and redo
  the lend.
- **Maya's key already back**: reset the demo house (owner PIN) and
  start the take again; the notebook keeps the old lines.
