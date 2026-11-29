# PoE Flip - notes for Claude

Read this before changing anything. Keep it up to date in the same commit as the change.

## What it is
A small always-on-top helper for flipping currency at Faustus's Currency Exchange in Path of Exile 1
(Dan plays Hardcore - currently Hardcore Covens). Python 3.12 + Tkinter, one-file PyInstaller exe
`PoEFlip.exe`, shown in Dan's Workshop as the `poe-flip` tile (installed from this repo's releases).

**It only reads.** Dan's rule: it must never press anything, click, type or send input to the game.
Reading = screenshots of the game window + text recognition (RapidOCR, onnxruntime). Keep it that way.

## How it works
- `flipcore.py` (no Windows needed, fully tested): panel parsing, flip maths, the order book of both sides,
  the hourly scanner, currency names (GGG metadata ids -> names in `METADATA`).
- `flip.py`: the window, the reader thread, the scanner pop-out, `--selftest <png> <out.json>` for the build.
- Reader: every `interval` s (default 3), only while the foreground window title starts with "Path of Exile".
  First finds the "MARKET RATIO" label by reading the whole game window (at most every 6 s), then only reads
  the panel area (`panel_rect`, sized from the label so it works at any resolution). If the panel picture is
  unchanged (hash), no text reading happens. Exclusive fullscreen may capture black: use windowed fullscreen.
- Faustus shows ONE side at a time: "Market ratio a : b" = a of I-want for b of I-have at the best order.
  `I want X / I have chaos` -> what sellers ask for X; swapping gives what buyers pay. `Book` keeps both sides
  (15 min max age) and the overlay combines them. Unchanged screen re-confirms the last reading every 30 s.
- Orders are whole numbers: buy = floor(n*bid)+beat, sell = ceil(n*ask)-beat; smallest_lot finds the first
  lot size that profits. Base currency = Chaos if in the pair, else the cheaper one.
- Scanner: `https://web.poecdn.com/api/currency-exchange/<hour>` (public, hourly digests, no current hour,
  ~2 MB, all leagues). Ratios are per-currency amounts; we take min/max price of the hour as a spread hint.
  Cached as `poe_flip_data/market_<hour>.json`.
- Data lives next to the exe in `poe_flip_data/` (settings.json, flips.json, errors.txt) - portable.
- Icon: `flip.ico` (gold orb with "PoE" + green flip arrows, "FLIP" underneath); the Workshop tile uses the
  same picture (`assets/app_poe-flip.png`). Window icons via WM_SETICON (never iconphoto).

## Decisions (from Dan)
- Small overlay layout; scanner as a pop-out. Reads automatically every few seconds (not a hotkey).
- 1.3.0: Dan wants it "very automatic, as much as possible":
  * Steps 1-2 confirm THEMSELVES from Faustus: the open pair is picked up (sell + "I want chaos/I have X" = selling X)
    and an amount typed into Faustus becomes the amount. "change" blocks that pair/amount until Faustus shows a
    different one (block_pair/block_qty), so going back doesn't bounce forward. A new pair in Faustus restarts.
  * Sell/buy need ONE side (sellers for selling, buyers for buying) -> 3 steps; the ⇄ side is optional and just
    adds the "vs instantly" comparison. Flip still needs both (4 steps). Step 3 says "click ⇄" if the other
    side is already read.
  * Finest whole-number price automatically: sell_advice/buy_advice try holding back up to 3% (KEEP_BACK) of the
    amount when a slightly smaller lot prices closer to the cheapest seller (e.g. 494 of 500 alterations for 74c).
    The answer says how many were left out and why. It can't press ⇄ for her - reading only, always.
- 1.2.0: Dan found 1.1 too complicated - the app now WALKS YOU THROUGH it (FlipApp.step()):
  1 what are you selling (follows Faustus) -> 2 how many -> 3 show me the main side in Faustus (auto-advances
  when read) -> 4 click ⇄ for the other side (auto-advances; skippable except Flip) -> 5 your order, in the same
  'In Faustus, set: I want / I have' box. Two looks, Dan's choice to have both: one step per screen (default)
  or a self-ticking checklist; switch at the bottom left (settings 'style'). Sell / buy / flip picked by small
  'I'm buying instead' links on step 1. Too few to undercut in whole numbers -> says trade instantly + 'Use N'.
- Earlier (1.1.0): pick what you're SELLING (or buying) and the amount; it reads both sides and gives the
  exact order to type into Faustus + its ratio, compared with trading instantly. Modes: Sell (default), Buy, Flip.
  Sell order = cheapest seller's price minus "beat by" (1 base) so it fills first; Buy = best buyer + 1.
  If the gap is too small at that amount it says trade instantly and offers the smallest amount that's worth an order.
- The pair follows what's open in Faustus (base = chaos, else the cheaper one); dropdowns + ⇄ to override.
  An amount typed into Faustus for the traded currency becomes the amount (when readable - dim text, not always).

## Packaging
RapidOCR loads its parts by name at runtime, so the build needs `--collect-all rapidocr_onnxruntime`
(with only --collect-data the exe fails: "module 'ch_ppocr_v3_det' has no attribute 'TextDetector'").
The build's self-test step catches this before anything is released.

## Releasing
Bump `__version__` in `poe_flip/flip.py`, push to main. `.github/workflows/flip.yml` runs the checks
(including real OCR on `tests/fixtures/*.png`, crops of Dan's Faustus screenshots at 2560x1080), builds,
checks the built exe can read a screenshot, then publishes `PoEFlip.exe` as release `flip-v<version>`
(make_latest false - the Workshop's self-update uses /releases/latest). Run `python poe_flip/tests/test_flip.py --ocr` first.

## History
- 1.3.0 - picks up the pair and amount from Faustus by itself; answer after one side; finest price automatically.
- 1.2.0 - guided walkthrough (steps or checklist), plain wording, no settings on screen.
- 1.1.0 - Sell / Buy / Flip modes: choose the currency you're selling and get the recommended order and ratio;
  ✓/✗ checklist of which side has been read; how-to-use steps on the first screen; reads typed amounts.
- 1.0.0 - first version: live Faustus reading, buy/sell orders, smallest profitable size, flip log, scanner.
