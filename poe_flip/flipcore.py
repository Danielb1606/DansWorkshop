"""PoE Flip - the parts that don't need Windows: reading the Faustus panel text,
the flip maths and the hourly market scanner. Tested by tests/test_flip.py."""
import difflib
import math
import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

# ----------------------------------------------------------------------------- currency names

# GGG's internal item ids (used by the Currency Exchange API) -> names shown in game.
METADATA = {
    "CurrencyRerollRare": "Chaos Orb",
    "CurrencyAddModToRare": "Exalted Orb",
    "CurrencyModValues": "Divine Orb",
    "CurrencyCorrupt": "Vaal Orb",
    "CurrencyRemoveMod": "Orb of Annulment",
    "CurrencyUpgradeToRare": "Orb of Alchemy",
    "CurrencyRerollSocketLinks": "Orb of Fusing",
    "CurrencyRerollSocketColours": "Chromatic Orb",
    "CurrencyRerollSocketNumbers": "Jeweller's Orb",
    "CurrencyUpgradeMagicToRare": "Regal Orb",
    "CurrencyConvertToNormal": "Orb of Scouring",
    "CurrencyRerollImplicit": "Blessed Orb",
    "CurrencyGemQuality": "Gemcutter's Prism",
    "CurrencyDuplicate": "Mirror of Kalandra",
    "CurrencyRerollMagic": "Orb of Alteration",
    "CurrencyUpgradeToMagic": "Orb of Transmutation",
    "CurrencyAddModToMagic": "Orb of Augmentation",
    "CurrencyMapQuality": "Cartographer's Chisel",
    "CurrencyFlaskQuality": "Glassblower's Bauble",
    "CurrencyArmourQuality": "Armourer's Scrap",
    "CurrencyWeaponQuality": "Blacksmith's Whetstone",
    "CurrencyPassiveRefund": "Orb of Regret",
    "CurrencyUpgradeRandomly": "Orb of Chance",
    "CurrencyIdentification": "Scroll of Wisdom",
    "CurrencyPortal": "Portal Scroll",
}
KNOWN = sorted(set(METADATA.values()) | {
    "Awakened Sextant", "Orb of Horizons", "Orb of Binding", "Orb of Unmaking", "Engineer's Orb",
    "Ancient Orb", "Harbinger's Orb", "Instilling Orb", "Enkindling Orb", "Veiled Chaos Orb",
    "Fracturing Orb", "Tainted Chaos Orb", "Hinekora's Lock", "Sacred Orb", "Stacked Deck",
    "Silver Coin", "Simple Sextant", "Prime Sextant", "Surveyor's Compass", "Eldritch Chaos Orb",
    "Eldritch Exalted Orb", "Eldritch Orb of Annulment", "Orb of Dominance",
})
CHAOS = "Chaos Orb"


def name_for_id(meta_id: str) -> str:
    """Metadata/Items/Currency/CurrencyRerollRare -> Chaos Orb (unknown ids get a tidy guess)."""
    tail = meta_id.rsplit("/", 1)[-1]
    if tail in METADATA:
        return METADATA[tail]
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"^Currency", "", tail)).strip()
    return words or tail


def clean_name(text: str) -> str:
    """Tidy an OCR'd currency name and snap it to a known one when it's close."""
    t = re.sub(r"\s+", " ", text.replace("0rb", "Orb")).strip()
    hit = difflib.get_close_matches(t.lower(), [k.lower() for k in KNOWN], n=1, cutoff=0.78)
    if hit:
        return next(k for k in KNOWN if k.lower() == hit[0])
    return " ".join(w[:1].upper() + w[1:] for w in t.split())


def short(name: str) -> str:
    s = re.sub(r"^Orb of |'s (Orb|Prism)$| Orb$", "", name)
    return {"Mirror of Kalandra": "Mirror"}.get(s, s)


# ----------------------------------------------------------------------------- reading the panel

RATIO = re.compile(r"(\d+(?:[.,]\d+)?)\s*[:;]\s*(\d+(?:[.,]\d+)?)")


@dataclass
class Box:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2


@dataclass
class Reading:
    want: str
    have: str
    price: float        # 1 "want" costs this many "have" (best order right now)
    gold: int = 0       # gold fee shown for the order being typed in
    at: float = 0.0
    want_qty: int = 0   # amounts typed into Faustus (0 = not typed / not readable)
    have_qty: int = 0


def boxes_from_ocr(result) -> List[Box]:
    out = []
    for pts, text, _score in result or []:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        out.append(Box(str(text), min(xs), min(ys), max(xs), max(ys)))
    return out


def find_anchor(boxes: List[Box]) -> Optional[Box]:
    """The 'MARKET RATIO' label at the top of Faustus's panel."""
    for b in boxes:
        t = re.sub(r"[^A-Z]", "", b.text.upper().replace("1", "I").replace("0", "O"))
        if "MARKETRAT" in t or "ARKETRATI" in t:
            return b
    return None


def panel_rect(anchor: Box) -> Tuple[int, int, int, int]:
    """Where the order part of the panel is, from the label's size (works at any resolution)."""
    h = max(8.0, anchor.y1 - anchor.y0)            # ~18 px at 1080p
    cx = anchor.cx
    return (int(cx - h * 21.5), int(anchor.y0 - h * 0.6), int(cx + h * 21.5), int(anchor.y1 + h * 9.5))


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def parse_panel(boxes: List[Box]) -> Optional[Reading]:
    """Turn the panel's text into: which pair, and the market ratio for it."""
    a = find_anchor(boxes)
    if not a:
        return None
    h = a.y1 - a.y0
    ratios = [b for b in boxes if b.y0 > a.y0 + h * 0.5 and RATIO.search(b.text.replace(" ", ""))
              and abs(b.cx - a.cx) < h * 6]
    if not ratios:
        return None
    top = min(ratios, key=lambda b: b.y0)          # the market ratio sits right under the label
    m = RATIO.search(top.text.replace(" ", ""))
    left, right = _num(m.group(1)), _num(m.group(2))
    if left <= 0 or right <= 0:
        return None
    # the two currency names sit on the row below, left (I want) and right (I have)
    row = [b for b in boxes if b.y0 > top.y0 + h * 0.6 and b.y0 < top.y1 + h * 4
           and re.search(r"[A-Za-z]{3}", b.text) and not RATIO.search(b.text)]
    lefts = [b for b in row if b.cx < a.cx - h * 3]
    rights = [b for b in row if b.cx > a.cx + h * 3]
    if not lefts or not rights:
        return None
    want = clean_name(min(lefts, key=lambda b: b.x0).text)
    have = clean_name(max(rights, key=lambda b: b.x1).text)
    if want == have:
        return None
    # the amounts typed in sit between each name and the middle ratio
    row_y = sum(b.cy for b in lefts + rights) / len(lefts + rights)
    qty = [b for b in boxes if abs(b.cy - row_y) < h and re.fullmatch(r"\d{1,6}", b.text.strip())]
    lq = [b for b in qty if a.cx - h * 12 < b.cx < a.cx - h * 2]
    rq = [b for b in qty if a.cx + h * 2 < b.cx < a.cx + h * 12]
    want_qty = int(lq[0].text.strip()) if lq else 0
    have_qty = int(rq[0].text.strip()) if rq else 0
    # gold fee: a lone number in the middle, between the names row and PLACE ORDER
    names_y = max(b.y1 for b in lefts + rights)
    gold = 0
    for b in boxes:
        t = b.text.strip().replace(",", "")
        if b.y0 > names_y and b.y0 < names_y + h * 4 and abs(b.cx - a.cx) < h * 3 and re.fullmatch(r"\d{1,7}", t):
            gold = int(t)
            break
    return Reading(want, have, right / left, gold, time.time(), want_qty, have_qty)


# ----------------------------------------------------------------------------- the flip maths

def base_of(x: str, y: str, price_x_in_y: float) -> Tuple[str, str]:
    """Which currency is being flipped (item) and which it's priced in (base)."""
    if y == CHAOS:
        return x, y
    if x == CHAOS:
        return y, x
    return (x, y) if price_x_in_y >= 1 else (y, x)


@dataclass
class Plan:
    n: int          # items per flip
    buy: int        # base you pay in your buy order
    sell: int       # base you get in your sell order
    profit: int


def plan(n: int, bid: float, ask: float, beat: int = 1) -> Plan:
    """bid = what buyers pay per item now, ask = what sellers want per item now (both in base).
    Your buy order beats the best buyer, your sell order beats the best seller, in whole numbers."""
    buy = math.floor(n * bid + 1e-9) + beat
    sell = math.ceil(n * ask - 1e-9) - beat
    return Plan(n, buy, sell, sell - buy)


def smallest_lot(bid: float, ask: float, beat: int = 1, limit: int = 2000) -> int:
    for n in range(1, limit + 1):
        if plan(n, bid, ask, beat).profit >= 1:
            return n
    return 0


@dataclass
class Advice:
    order_base: int         # base in your order (what you ask for when selling / offer when buying)
    ratio: float            # base per item in your order
    instant: float          # base you'd get (selling) / pay (buying) for the SAME items by trading now
    better: bool            # is posting the order better than doing it instantly?
    extra: float            # how much better than instant, in base
    qty: int = 0            # items in the order (can be a few under what you have, for a finer price)


KEEP_BACK = 0.03            # may hold back up to 3% of the amount if that gets a finer whole-number price


def sell_advice(q: int, bid: Optional[float], ask: Optional[float], undercut: int = 1) -> Optional[Advice]:
    """Selling up to q items. ask = cheapest other seller (per item), bid = best buyer (per item).
    Picks whole numbers that price your order as close UNDER the cheapest seller as possible (so it sells
    first while getting the most), holding back a few items only if that's worth more overall."""
    if not ask or q < 1:
        return None
    best = None
    lo = max(1, math.floor(q * (1 - KEEP_BACK)))
    for n in range(q, lo - 1, -1):
        total = math.ceil(n * ask - 1e-9) - undercut
        if total < 1:
            continue
        kept_value = (q - n) * (bid or total / n)          # items held back are still worth something
        value = total + kept_value
        if best is None or value > best[0] + 1e-9:
            best = (value, n, total)
    if not best:
        inst = q * bid if bid else 0.0
        return Advice(1, 1 / q, inst, False, 0.0, q)
    _, n, total = best
    inst = n * bid if bid else 0.0
    better = (not bid) or total > inst + 1e-9
    return Advice(total, total / n, inst, better, total - inst if bid else 0.0, n)


def buy_advice(q: int, bid: Optional[float], ask: Optional[float], overbid: int = 1) -> Optional[Advice]:
    """Buying up to q items: priced as close ABOVE the best buyer as whole numbers allow, so sellers
    fill yours first while you pay the least; may ask for a few less if that's a finer price."""
    if not bid or q < 1:
        return None
    best = None
    lo = max(1, math.floor(q * (1 - KEEP_BACK)))
    for n in range(q, lo - 1, -1):
        total = math.floor(n * bid + 1e-9) + overbid
        per = total / n
        if best is None or per < best[0] - 1e-12:
            best = (per, n, total)
    _, n, total = best
    inst = n * ask if ask else 0.0
    better = (not ask) or total < inst - 1e-9
    return Advice(total, total / n, inst, better, inst - total if ask else 0.0, n)


def min_qty_for_better(kind: str, bid: float, ask: float, step: int = 1, limit: int = 5000) -> int:
    """Smallest amount where an order beats trading instantly (whole numbers need room)."""
    f = sell_advice if kind == "sell" else buy_advice
    for q in range(1, limit + 1):
        a = f(q, bid, ask, step)
        if a and a.better and a.extra >= 1:
            return q
    return 0


def faustus_ratio(want_amt: float, have_amt: float) -> str:
    """How Faustus writes a ratio: smaller side as 1."""
    if want_amt <= 0 or have_amt <= 0:
        return "–"
    if want_amt <= have_amt:
        return f"1 : {have_amt / want_amt:.2f}".replace(".00", "")
    return f"{want_amt / have_amt:.2f} : 1".replace(".00", "")


class Book:
    """Latest reading for each direction of each pair, so the two sides can be combined."""

    def __init__(self, max_age: float = 15 * 60):
        self.quotes: Dict[Tuple[str, str], Reading] = {}
        self.max_age = max_age

    def add(self, r: Reading) -> None:
        self.quotes[(r.want, r.have)] = r

    def sides(self, item: str, base: str, now: Optional[float] = None):
        """(ask, bid, ask_reading, bid_reading) for item priced in base; missing/old sides are None."""
        now = now or time.time()
        buy_side = self.quotes.get((item, base))        # I want item, I have base -> what sellers ask
        sell_side = self.quotes.get((base, item))       # I want base, I have item -> what buyers pay
        if buy_side and now - buy_side.at > self.max_age:
            buy_side = None
        if sell_side and now - sell_side.at > self.max_age:
            sell_side = None
        ask = buy_side.price if buy_side else None
        bid = (1 / sell_side.price) if sell_side else None
        return ask, bid, buy_side, sell_side


# ----------------------------------------------------------------------------- hourly scanner

@dataclass
class Market:
    item: str
    base: str
    low: float          # lowest price of 1 item in base this hour
    high: float
    volume_base: float  # base traded this hour

    @property
    def mid(self):
        return math.sqrt(self.low * self.high)

    @property
    def range_pct(self):
        return (self.high - self.low) / self.low * 100 if self.low else 0.0


def leagues_in(data: dict) -> List[str]:
    return sorted({m.get("league", "") for m in data.get("markets", []) if m.get("league")})


def pick_league(leagues: List[str], wanted: str = "") -> str:
    if wanted in leagues:
        return wanted
    hc = [l for l in leagues if "hardcore" in l.lower() and not any(x in l.lower() for x in ("ssf", "ruthless", "solo"))
          and l.lower() != "hardcore"]
    return hc[0] if hc else (leagues[0] if leagues else "")


def scan(data: dict, league: str, min_volume_chaos: float = 50) -> List[Market]:
    """Markets in one league from an hourly digest, widest hourly price range first."""
    out = []
    for m in data.get("markets", []):
        if m.get("league") != league:
            continue
        a, b = (m.get("market_pair") or m.get("market_id", "").split("|") + [""])[:2]
        if not a or not b:
            continue
        na, nb = name_for_id(a), name_for_id(b)
        prices = []
        for key in ("lowest_ratio", "highest_ratio"):
            r = m.get(key) or {}
            qa, qb = float(r.get(a) or 0), float(r.get(b) or 0)
            if qa > 0 and qb > 0:
                prices.append(qb / qa)                   # 1 a costs this many b
        if len(prices) < 2:
            continue
        item, base = base_of(na, nb, prices[0])
        if item != na:
            prices = [1 / p for p in prices]
        vol = m.get("volume_traded") or {}
        vbase = float(vol.get(b if base == nb else a) or 0)
        if base == CHAOS and vbase < min_volume_chaos:
            continue
        if vbase <= 0:
            continue
        out.append(Market(item, base, min(prices), max(prices), vbase))
    out.sort(key=lambda x: (-x.range_pct, -x.volume_base))
    return out


def hour_id(now: Optional[float] = None, back: int = 1) -> int:
    """Start of the hour `back` hours ago (the API has no data for the current hour)."""
    now = now or time.time()
    return int(now // 3600 * 3600 - back * 3600)
