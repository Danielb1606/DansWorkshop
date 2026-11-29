"""Checks for PoE Flip. Run: python poe_flip/tests/test_flip.py  (add --ocr to also read the sample screenshots)"""
import sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import flipcore as fc

ok = 0
def check(cond, what):
    global ok
    if not cond:
        raise SystemExit(f"FAIL: {what}")
    ok += 1

# names
check(fc.clean_name("Vaal orb") == "Vaal Orb", "snap OCR name")
check(fc.clean_name("Exalted 0rb") == "Exalted Orb", "0 for O")
check(fc.name_for_id("Metadata/Items/Currency/CurrencyRerollRare") == "Chaos Orb", "metadata name")
check(fc.name_for_id("Metadata/Items/Currency/CurrencyFooBar") == "Foo Bar", "unknown metadata name")

# parsing a panel from OCR boxes (shape of the 1080p screenshots)
def B(t, x, y, w=60, h=18):
    return ([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], t, 0.9)
ocr = [B(" MARKET RAT1O", 874, 163, 146), B("WANT", 679, 190), B("1 : 1.50", 916, 187), B("HAVE", 1179, 190),
       B("Chaos Orb", 631, 231, 90), B("1 : 1.52", 919, 231), B("66", 824, 233, 20), B("100", 1008, 233, 30),
       B("Vaal orb", 1124, 230, 80), B("990", 920, 280, 30), B("PLACEORDER", 893, 314, 130)]
r = fc.parse_panel(fc.boxes_from_ocr(ocr))
check(r and r.want == "Chaos Orb" and r.have == "Vaal Orb" and abs(r.price - 1.5) < 1e-9 and r.gold == 990, f"parse panel {r}")
check(fc.parse_panel(fc.boxes_from_ocr(ocr[1:])) is None, "no label -> nothing")
x0, y0, x1, y1 = fc.panel_rect(fc.find_anchor(fc.boxes_from_ocr(ocr)))
check(x0 < 600 and x1 > 1300 and y0 < 165 and y1 > 330, "panel rect covers the order area")

# maths
p = fc.plan(10, 10, 12, 1)
check((p.buy, p.sell, p.profit) == (101, 119, 18), "plan 10")
check(fc.plan(1, 10, 12).profit == 0 and fc.smallest_lot(10, 12) == 2, "smallest lot")
check(fc.smallest_lot(10, 10.01, 1, 50) == 0, "too thin")
check(fc.base_of("Chaos Orb", "Vaal Orb", 1.5) == ("Vaal Orb", "Chaos Orb"), "chaos is the base")
check(fc.base_of("Divine Orb", "Exalted Orb", 100) == ("Divine Orb", "Exalted Orb"), "cheaper is the base")

check((r.want_qty, r.have_qty) == (66, 100), f"typed amounts {r}")

# selling / buying advice: exalts priced in chaos, sellers ask 1.40, buyers pay 1.25
a = fc.sell_advice(50, 1.25, 1.40)
check((a.order_base, a.qty, a.better, round(a.instant, 2), round(a.extra, 2)) == (67, 48, True, 60.0, 7.0), f"sell advice {a}")
check(a.ratio < 1.40 and a.ratio > 69 / 50, "finer price than the plain 1-chaos undercut")
alt = fc.sell_advice(500, 0.1333, 0.15)
check((alt.order_base, alt.qty) == (74, 494) and alt.ratio < 0.15, f"alterations: finest price under the cheapest seller {alt}")
check(fc.sell_advice(1, 1.25, 1.40).better is False, "1 exalt: no room, sell instantly")
check(fc.sell_advice(50, None, 1.40).better, "sell advice with sellers only")
check(fc.sell_advice(50, 1.25, None) is None, "sell advice needs the sellers' price")
b = fc.buy_advice(50, 1.25, 1.40)
check((b.order_base, b.better, round(b.extra, 2)) == (63, True, 7.0), f"buy advice {b}")
check(fc.min_qty_for_better("sell", 1.25, 1.40) == 8, f"min qty {fc.min_qty_for_better('sell', 1.25, 1.40)}")
t = fc.sell_advice(5, 0.1333, 0.15)
check(t.better is False, "5 alterations can't undercut in whole chaos")
check(fc.sell_advice(5, None, 0.15).better is False, "too few even without the buyers' side")
d = fc.sell_advice(1, 136, 142)
check((d.order_base, round(d.extra)) == (141, 5), "divine sell")
check(fc.faustus_ratio(69, 50) == "1.38 : 1" and fc.faustus_ratio(1, 141) == "1 : 141", "faustus ratio text")

# book: two sides of a pair
bk = fc.Book()
now = time.time()
bk.add(fc.Reading("Exalted Orb", "Chaos Orb", 1.4, 100, now))      # sellers want 1.4c per ex
bk.add(fc.Reading("Chaos Orb", "Exalted Orb", 0.8, 100, now))      # 1 chaos costs 0.8 ex -> buyers pay 1.25c per ex
ask, bid, *_ = bk.sides("Exalted Orb", "Chaos Orb", now)
check(abs(ask - 1.4) < 1e-9 and abs(bid - 1.25) < 1e-9, "book sides")
bk.quotes[("Exalted Orb", "Chaos Orb")].at = now - 3600
check(bk.sides("Exalted Orb", "Chaos Orb", now)[0] is None, "old side dropped")

# scanner
C, E, D = ("Metadata/Items/Currency/" + x for x in ("CurrencyRerollRare", "CurrencyAddModToRare", "CurrencyModValues"))
data = {"markets": [
    {"league": "Hardcore Covens", "market_pair": [D, C], "volume_traded": {D: 10, C: 1400},
     "lowest_ratio": {D: 1, C: 138}, "highest_ratio": {D: 1, C: 142}},
    {"league": "Hardcore Covens", "market_pair": [C, E], "volume_traded": {C: 900, E: 640},
     "lowest_ratio": {C: 10, E: 7}, "highest_ratio": {C: 3, E: 2}},
    {"league": "Hardcore Covens", "market_pair": [C, E], "volume_traded": {C: 5, E: 4},
     "lowest_ratio": {C: 0, E: 0}, "highest_ratio": {C: 0, E: 0}},
    {"league": "Standard", "market_pair": [D, C], "volume_traded": {D: 1, C: 100},
     "lowest_ratio": {D: 1, C: 100}, "highest_ratio": {D: 1, C: 101}}]}
check(fc.pick_league(fc.leagues_in(data)) == "Hardcore Covens", "pick league")
ms = fc.scan(data, "Hardcore Covens")
check([m.item for m in ms] == ["Exalted Orb", "Divine Orb"], f"scan order {[(m.item, m.range_pct) for m in ms]}")
ex = ms[0]
check(ex.base == "Chaos Orb" and abs(ex.low - 10 / 7) < 1e-9 and abs(ex.high - 1.5) < 1e-9 and ex.volume_base == 900, "scan prices")
check(fc.hour_id(7200 + 5) == 3600, "hour id")

# real OCR on the sample screenshots (Windows CI and local runs with --ocr)
if "--ocr" in sys.argv:
    import numpy as np
    from PIL import Image
    from rapidocr_onnxruntime import RapidOCR
    eng = RapidOCR()
    want = {"chaos_vaal": ("Chaos Orb", "Vaal Orb", 1.5, 990), "exalt_chaos": ("Exalted Orb", "Chaos Orb", 1.4, 100),
            "divine_chaos": ("Divine Orb", "Chaos Orb", 140, 250)}
    for name, (w, h, price, gold) in want.items():
        res, _ = eng(np.array(Image.open(HERE / "fixtures" / f"{name}.png").convert("RGB")))
        r = fc.parse_panel(fc.boxes_from_ocr(res))
        check(r and (r.want, r.have, round(r.price, 2), r.gold) == (w, h, price, gold), f"OCR {name}: {r}")
        if name == "chaos_vaal":
            check((r.want_qty, r.have_qty) == (66, 100), f"OCR typed amounts {r}")

print(f"all {ok} checks passed")
