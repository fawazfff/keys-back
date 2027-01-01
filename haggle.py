"""Last Price fee haggle for Keys Back: negotiate the cleaning fee/deposit.

Rosa, the house manager, opens the cleaning fee / deposit at $120. A
guest argues in plain language (typed, or Deepgram voice transcribed in
app.py); deterministic scoring, patience and a code-guarded floor decide
how far the fee drops. A good first argument typically lands around $95.
The standalone Last Price game still runs on the same Sprite at
/last-price; this module is the in-house version and needs no import
from it. No network here: voice (Deepgram) lives in app.py and only ever
hands this engine a transcript.

The floor rule lives in code, not in a prompt: Rosa has a secret floor
for the fee, and every price the engine ever sets passes through
guard_price(), so no argument, offer or plea \u2014 however good \u2014 can take
the fee below it. The floor value itself is never included in any result
or view sent to the client (see public_view()).
"""
import re
import time

ITEM_NAME = "Cleaning fee / deposit"
SELLER = "Rosa (house manager)"
START_PRICE = 120
# Rosa's secret floor. Server-side only: never serialised to the client.
FLOOR_PRICE = 80

# category -> (points, patterns, Rosa's acknowledgement)
ARGUMENTS = [
    ("regular", 25,
     [r"regular (guest|customer|visitor)", r"\bregular\b", r"loyal",
      r"always (book|stay|come)", r"every (week|month|time)",
      r"stayed (here )?before", r"book again", r"repeat (guest|booking)",
      r"returning (guest|visitor)", r"booked (here )?before",
      r"(second|third) (stay|visit|booking)", r"stayed (twice|here twice)"],
     "you are a regular guest"),
    ("competitor", 22,
     [r"other (apartment|place|house|listing|host)",
      r"another (apartment|place|house|listing|host)",
      r"cheaper (elsewhere|there)", r"market rate",
      r"next door", r"competitor",
      r"they charge",
      r"(airbnb|hotel|short-term rental) is cheaper"],
     "you have compared other places"),
    ("bulk", 20,
     [r"\bbulk\b", r"long stay", r"stay(ing)? (for )?(two|three|four|\d+)",
      r"(two|three|four|\d+) (weeks|months|nights)",
      r"every week", r"weekly clean", r"many (nights|days)",
      r"book(ing)? (many|again and again)",
      r"stay(ing)? for a (month|few weeks)", r"\ba month\b",
      r"month-long", r"whole month"],
     "you are staying a while"),
    ("pity", 15,
     [r"student", r"no money", r"on a budget", r"\bbroke\b",
      r"please", r"family", r"children|kids",
      r"help me out", r"tight (this month|right now)"],
     "you asked politely"),
    ("quality", 12,
     [r"already (tidy|clean|neat)", r"(small|tiny) (apartment|place|unit|flat)",
      r"one bedroom|1 bedroom|single room|studio", r"light clean",
      r"no (party|mess|damage|guests)", r"i('ll| will) (clean|tidy)",
      r"leave (it|the \w+) (clean|tidy)", r"leave it as i found",
      r"just me\b", r"only me\b", r"solo (stay|trip|guest)",
      r"strip the bed", r"wash (the )?(towels|sheets|dishes)"],
     "the place is small and you will leave it tidy"),
    ("complaint", 5,
     [r"too expensive", r"fee (is )?(high|too much)",
      r"deposit (is )?(high|too much)", r"price (is )?(high|too much)",
      r"costs too much", r"too much"],
     "the fee feels high"),
]

GREETING = [r"\bhello\b", r"\bhi\b", r"\brosa\b",
            r"good (morning|afternoon|evening)"]
# Note: no bare "leave" here \u2014 "I will leave it tidy" is a quality
# argument in this house, not a walk-away threat.
WALK_AWAY = [r"i (will|'ll) (go|walk)\b", r"i (will|'ll) leave(?! it| the)",
             r"forget it",
             r"i'?ll walk( away)?", r"last chance", r"or i (go|leave)",
             r"book (another|somewhere else)"]
RUDE = [r"\bstupid\b", r"\bthief\b", r"\bscam\b", r"\bfool\b",
        r"shut up", r"rip-?off"]
DEAL = [r"\bdeal\b", r"agreed|i agree", r"i('ll| will) pay",
        r"i accept", r"lock it in", r"sounds good"]
# "No deal yet" / "don't lock it in" contain deal words but mean the
# opposite; they must never lock the fee (found live 2027-01-01).
DEAL_NEGATED = [r"\bno deal\b", r"not (a |the )?deal", r"don'?t lock",
                r"do not lock", r"not agreed", r"don'?t agree",
                r"not yet\b.*\b(deal|lock)\b", r"\b(deal|lock)\b.*\bnot yet\b"]


def _money(n):
    return f"${int(n):,}"


def guard_price(game, proposed):
    """The code-guarded floor. The ONLY way a price is ever set.

    Clamps any proposed price to [floor, current price]: a haggle can hold
    or drop the fee, never raise it, and never \u2014 for any argument, offer,
    threat or plea \u2014 go below Rosa's secret floor."""
    return max(game["floor_price"], min(game["price"], int(proposed)))


def _hits(patterns, text):
    return any(re.search(p, text) for p in patterns)


def new_fee():
    """A fresh fee haggle at Rosa's opening price. The dict is server-side
    state (it carries the floor); only public_view() may reach a client."""
    return {
        "item_name": ITEM_NAME,
        "start_price": START_PRICE, "floor_price": FLOOR_PRICE,
        "price": START_PRICE,
        "greeting": (f"Hi, I am Rosa, the house manager. The cleaning fee "
                     f"and deposit for this house is {_money(START_PRICE)}. "
                     "Tell me why it should be lower \u2014 a good argument "
                     "brings it down. When we agree, press DEAL and the "
                     "fee locks on the key board."),
        "last_reply": None,
        "patience": 100, "round": 0,
        "status": "haggling",  # haggling | deal | closed
        "used_categories": {}, "history": [],
        "agreed_fee": None, "agreed_at": None, "agreed_by": None,
    }


def public_view(game):
    """Client-safe copy of the haggle: current/agreed fee and history,
    never the floor (no floor_price key, no floor value as a field)."""
    agreed = game.get("agreed_fee")
    return {
        "module": "Last Price fee haggle",
        "seller": SELLER,
        "item_name": game.get("item_name", ITEM_NAME),
        "currency": "USD",
        "start_price": game["start_price"],
        "price": game["price"],
        "status": game["status"],
        "round": game["round"],
        "patience": game["patience"],
        "greeting": game.get("greeting"),
        "last_reply": game.get("last_reply"),
        "agreed_fee": agreed,
        "agreed_at": game.get("agreed_at"),
        "agreed_by": game.get("agreed_by"),
        "saved": (game["start_price"] - agreed) if agreed is not None else None,
        "floor_guarded": True,
        "history": [dict(h) for h in game.get("history", [])[-8:]],
    }


_ONES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
         "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
         "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
         "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
         "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
         "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_NUM_WORD = (r"(?:one hundred(?: and)?(?: (?:"
             + "|".join(_TENS) + r")(?:[- ](?:"
             + "|".join(list(_ONES)[1:10]) + r"))?)?|(?:"
             + "|".join(_TENS) + r")(?:[- ](?:"
             + "|".join(list(_ONES)[1:10]) + r"))?|(?:"
             + "|".join(list(_ONES)[10:]) + r"))")


def _word_number(phrase):
    parts = phrase.replace("-", " ").split()
    total, current = 0, 0
    for part in parts:
        if part == "and":
            continue
        if part == "hundred":
            current = (current or 1) * 100
        elif part in _TENS:
            current += _TENS[part]
        elif part in _ONES:
            current += _ONES[part]
        else:
            return None
    return total + current


def extract_offer(text):
    """A dollar amount the guest named: '$95', '95 dollars', 'make it 95'
    — or spelled out, as people type/say it: "I'll pay ninety",
    "ninety-five dollars". A spelled counter-offer is still an offer,
    never a deal acceptance at Rosa's price."""
    t = text.lower()
    for pattern in (r"\$\s*(\d+(?:\.\d+)?)",
                    r"(\d+(?:\.\d+)?)\s*(?:dollars|bucks|usd)\b",
                    r"(?:make it|how about|offer|pay|can we do|could you do|can you do)\s*\$?(\d+(?:\.\d+)?)\b",
                    r"\bdo\s+\$?(\d+(?:\.\d+)?)\s*(?:\?|please\b|$)"):
        m = re.search(pattern, t)
        if m:
            return int(round(float(m.group(1))))
    for pattern in (r"\$\s*(" + _NUM_WORD + r")\b",
                    r"\b(" + _NUM_WORD + r")\s*(?:dollars|bucks|usd)\b",
                    r"(?:make it|how about|offer|pay|can we do|could you do|can you do)\s+\$?("
                    + _NUM_WORD + r")\b",
                    r"\bdo\s+(" + _NUM_WORD + r")\s*(?:\?|please\b|$)"):
        m = re.search(pattern, t)
        if m:
            value = _word_number(m.group(1))
            if value is not None:
                return value
    return None


def score_argument(text, game):
    """Return (score, reasons, categories) with diminishing returns on repeats."""
    t = text.lower()
    score, reasons, cats = 0, [], []
    if _hits(GREETING, t):
        score += 5
        reasons.append("friendly greeting (+5)")
        cats.append("greeting")
    for cat, points, patterns, ack in ARGUMENTS:
        if _hits(patterns, t):
            used = game["used_categories"].get(cat, 0)
            pts = points if used == 0 else (points // 2 if used == 1 else 0)
            score += pts
            cats.append(cat)
            reasons.append(f"{cat} argument (+{pts})" + (" \u2014 Rosa has heard that one already" if used else ""))
    return score, reasons, cats


def _round5(n):
    return int(round(n / 5.0) * 5)


def haggle(game, text, player="Guest"):
    """Mutate `game` one round. Returns a client-safe result dict."""
    text = str(text or "").strip()[:2000]
    if not text:
        return {"ok": False, "error": "Say something to Rosa first."}
    if game["status"] != "haggling":
        return {"ok": False,
                "error": "This haggle is finished \u2014 the agreed fee is locked "
                         "on the key board." if game["status"] == "deal"
                         else "Rosa has closed this haggle. Reset the demo "
                              "house to haggle again.",
                "status": game["status"], "price": game["price"],
                "agreed_fee": game.get("agreed_fee")}

    t = text.lower()
    prev = game["price"]
    game["round"] += 1

    # A named offer below the current price is a counter-offer, never a
    # deal acceptance: "I will pay $1 only, take it or I walk away" must
    # not lock the fee at Rosa's price just because it contains "I will
    # pay". Only deal talk with no lower offer attached accepts.
    offer = extract_offer(t)
    deal_talk = (_hits(DEAL, t) and not _hits(DEAL_NEGATED, t)
                 and not (offer is not None and offer < prev))
    # Deal accepted at current price (only meaningful once price has moved or round > 1)
    if deal_talk and game["round"] > 1:
        return _close_deal(game, player, prev, text)
    if deal_talk:
        reply = (f"That is quick! {_money(game['price'])} is my opening "
                 "price \u2014 make your case first, or press the DEAL "
                 "button if you really want to lock it in as it is.")
        game["last_reply"] = reply
        game["history"].append({"round": game["round"], "player": player,
                                "said": text, "reply": reply,
                                "price": game["price"], "drop": 0, "score": 0,
                                "at": int(time.time())})
        return {"ok": True, "transcript": text, "reply": reply,
                "previous_price": prev, "price": game["price"], "drop": 0,
                "score": 0, "reasons": ["deal before haggling \u2014 Rosa "
                                        "asks for one argument first"],
                "patience": game["patience"], "round": game["round"],
                "status": game["status"], "item_name": game["item_name"],
                "start_price": game["start_price"],
                "agreed_fee": game.get("agreed_fee")}

    rude = _hits(RUDE, t)
    walk = _hits(WALK_AWAY, t)
    score, reasons, cats = score_argument(text, game)

    patience_delta = -8  # every round costs a little patience
    if "greeting" in cats:
        patience_delta += 5
    if rude:
        patience_delta -= 30
        score = 0
        reasons = ["rude talk \u2014 Rosa does not respond to that"]
    if walk:
        patience_delta -= 18
        score += 18
        reasons.append("walk-away threat (+18, but patience drops fast)")

    # Price movement
    margin = game["price"] - game["floor_price"]
    if rude or score == 0:
        drop = 0
    elif score >= 30:
        drop = _round5(margin * 0.60)
    elif score >= 20:
        drop = _round5(margin * 0.40)
    elif score >= 10:
        drop = _round5(margin * 0.25)
    else:
        drop = _round5(margin * 0.10)

    # A named offer: meet a sane offer part-way; an insulting one costs patience.
    if offer is not None and not rude:
        if offer < game["floor_price"] * 0.55:
            patience_delta -= 15
            drop = 0
            reasons.append(f"offer of {_money(offer)} is far too low \u2014 no drop")
        elif offer < game["price"]:
            target = max(game["floor_price"], offer)
            meet = _round5((game["price"] - target) * 0.7)
            drop = max(drop, meet)
            reasons.append(f"you named {_money(offer)} \u2014 Rosa meets you part-way")

    # The floor is guarded here, in code: whatever the score, offer or
    # threat produced, the fee can never cross it.
    game["price"] = guard_price(game, game["price"] - drop)
    actual_drop = prev - game["price"]
    game["patience"] = max(0, min(100, game["patience"] + patience_delta))
    for c in cats:
        if c != "greeting":
            game["used_categories"][c] = game["used_categories"].get(c, 0) + 1

    # Rosa closes the haggle if patience runs out
    if game["patience"] <= 0:
        game["status"] = "closed"
        reply = ("I am sorry, we are out of time on this one. The haggle "
                 f"closes at {_money(game['price'])}, with no deal locked. "
                 "Reset the demo house and try again with a clearer case!")
    elif rude:
        reply = (f"Please keep it polite. The fee stays at "
                 f"{_money(game['price'])}. Make a fair case and I will listen.")
    elif actual_drop == 0 and score > 0 and game["price"] <= game["floor_price"]:
        # Arguing well at the floor earns respect, not another drop.
        reply = (f"That is a fair case, but {_money(game['price'])} is my "
                 "last price \u2014 I cannot go lower. Say deal and it locks "
                 "on the key board!")
    elif actual_drop > 0:
        acks = [ack for cat, _, _, ack in ARGUMENTS if cat in cats]
        lead = "Fair point \u2014 " + ", and ".join(acks[:2]) + ". " if acks else "Hmm, that is a fair case. "
        floor_note = " That is my last price \u2014 I cannot go lower!" if game["price"] <= game["floor_price"] else ""
        reply = (f"{lead}I can bring it down from {_money(prev)} to "
                 f"{_money(game['price'])}.{floor_note} "
                 "Want to lock that in, or keep negotiating?")
    else:
        reply = (f"That does not move me yet. The fee is still "
                 f"{_money(game['price'])}. Tell me why it should drop \u2014 "
                 "are you a regular guest? Staying a while?")

    game["last_reply"] = reply
    result = {
        "ok": True, "transcript": text, "reply": reply,
        "previous_price": prev, "price": game["price"], "drop": actual_drop,
        "score": score, "reasons": reasons, "patience": game["patience"],
        "round": game["round"], "status": game["status"],
        "item_name": game["item_name"], "start_price": game["start_price"],
        "agreed_fee": game.get("agreed_fee"),
    }
    game["history"].append({"round": game["round"], "player": player, "said": text,
                             "reply": reply, "price": game["price"],
                             "drop": actual_drop, "score": score,
                             "at": int(time.time())})
    game["history"] = game["history"][-50:]
    return result


def _close_deal(game, player, prev, text):
    game["status"] = "deal"
    game["agreed_fee"] = game["price"]
    game["agreed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    game["agreed_by"] = player
    saved = game["start_price"] - game["price"]
    reply = (f"Deal! The cleaning fee and deposit is {_money(game['price'])}. "
             f"You saved {_money(saved)}. It is locked on the key board \u2014 "
             "that is the agreed fee, and it will not change. "
             "Thanks for staying with us!")
    game["last_reply"] = reply
    result = {
        "ok": True, "transcript": text, "reply": reply, "previous_price": prev,
        "price": game["price"], "drop": 0, "score": 0,
        "reasons": ["deal accepted"], "patience": game["patience"],
        "round": game["round"], "status": "deal",
        "item_name": game["item_name"], "start_price": game["start_price"],
        "saved": saved, "agreed_fee": game["agreed_fee"],
        "agreed_at": game["agreed_at"],
    }
    game["history"].append({"round": game["round"], "player": player, "said": text,
                             "reply": reply, "price": game["price"], "drop": 0,
                             "score": 0, "at": int(time.time())})
    game["history"] = game["history"][-50:]
    return result


def accept_deal(game, player="Guest"):
    """DEAL button: lock the agreed fee at the current price."""
    if game["status"] != "haggling":
        return {"ok": False, "error": "This haggle is already finished.",
                "status": game["status"], "price": game["price"],
                "agreed_fee": game.get("agreed_fee")}
    game["round"] += 1
    return _close_deal(game, player, game["price"], "(pressed DEAL)")
