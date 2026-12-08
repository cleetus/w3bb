"""Pretend portfolio #2, "keep buying": $150 every trading day into every stock w3bb has
ever picked, starting 2026-11-23 (backfilled from the saved picks).

Each day:
- If the screen picked stocks we have never owned, $75 is split evenly across those new
  stocks and $75 across every stock we already own.
- If nothing new was picked, the whole $150 is split evenly across every stock we own.
- The first day everything is new, so all $150 goes to that day's picks.
The same $150 goes into the S&P 500 (SPY) the same day. Nothing is ever sold.
Bought at that day's closing price; splits counted, dividends not (same as portfolio.py).
Results go to results/dca.json for the site.
"""
import datetime as dt
import json

from portfolio import BENCH, _download, _value

DAILY = 150


def _close_on(close, ticker, day, fallback=None):
    s = close[ticker].dropna() if ticker in close else None
    if s is None or not len(s[s.index.date <= day]):
        return fallback
    return float(s[s.index.date <= day].iloc[-1])


def _buy_day(pf, day, picks, close, log):
    """picks: list of (ticker, name, screen_price). Adds one day's buys to pf."""
    names = {b["ticker"]: b["name"] for b in pf["buys"]}
    old = list(dict.fromkeys(b["ticker"] for b in pf["buys"]))  # owned, in first-bought order
    new = [(t, n, p) for t, n, p in dict.fromkeys(picks) if t not in names]
    new = list({t: (t, n, p) for t, n, p in new}.values())
    for t, n, _ in new:
        names[t] = n
    if new and old:
        plan = [(t, DAILY / 2 / len(new), p) for t, _, p in new] + [(t, DAILY / 2 / len(old), None) for t in old]
    elif new:
        plan = [(t, DAILY / len(new), p) for t, _, p in new]
    elif old:
        plan = [(t, DAILY / len(old), None) for t in old]
    else:
        return
    for t, dollars, screen_price in plan:
        price = _close_on(close, t, day, screen_price)
        if not price:
            log(f"  dca: no price for {t} on {day}, skipped")
            continue
        pf["buys"].append({"date": str(day), "ticker": t, "name": names[t], "new": t in {x[0] for x in new},
                           "price": round(price, 4), "dollars": round(dollars, 4), "shares": dollars / price})
    spent = sum(b["dollars"] for b in pf["buys"] if b["date"] == str(day))
    spy = _close_on(close, BENCH, day)
    pf["bench_buys"].append({"date": str(day), "ticker": BENCH, "price": round(spy, 2), "dollars": round(spent, 2),
                             "shares": spent / spy})
    pf["start"] = pf["start"] or str(day)
    log(f"  dca: {day} ${spent:.2f} -> {len(new)} new, {len(old)} already owned; same into {BENCH}")


def _history_point(pf, close, splits, day):
    """Worth on `day` of everything bought up to and including `day`."""
    inv = val = bval = 0.0
    for lot in pf["buys"]:
        if lot["date"] <= str(day):
            inv += lot["dollars"]
            price = _close_on(close, lot["ticker"], day, lot["price"])
            factor = 1.0
            if lot["ticker"] in splits:
                sp = splits[lot["ticker"]]
                for r in sp[(sp.index.date > dt.date.fromisoformat(lot["date"])) & (sp.index.date <= day) & (sp > 0)]:
                    factor *= float(r)
            val += lot["shares"] * factor * price
    for lot in pf["bench_buys"]:
        if lot["date"] <= str(day):
            bval += lot["shares"] * _close_on(close, BENCH, day, lot["price"])
    return {"date": str(day), "invested": round(inv, 2), "value": round(val, 2), "bench_value": round(bval, 2)}


def update(results, market_date, path, log=print, backfill=None):
    """results/market_date: today's picks, as in portfolio.update.
    backfill: optional list of (date, [(ticker, name, price), ...]) to replay first (used once)."""
    pf = json.loads(path.read_text()) if path.exists() else {
        "start": None, "daily_dollars": DAILY, "benchmark": BENCH, "buys": [], "bench_buys": [], "history": []}
    days = list(backfill or [])
    if market_date is not None:
        days.append((market_date, [(p["ticker"], p["name"], p["price"]) for ps in results.values() for p in ps]))
    done = {b["date"] for b in pf["bench_buys"]}
    days = [(d, picks) for d, picks in days if str(d) not in done]

    tickers = {b["ticker"] for b in pf["buys"]} | {t for _, ps in days for t, _, _ in ps} | {BENCH}
    first = min([dt.date.fromisoformat(b["date"]) for b in pf["buys"]] + [d for d, _ in days] + [dt.date.today()])
    df = _download(tickers, first)
    close, splits = df["Close"], df["Stock Splits"]

    for d, picks in sorted(days):
        _buy_day(pf, d, picks, close, log)
        pf["history"] = [h for h in pf["history"] if h["date"] != str(d)] + [_history_point(pf, close, splits, d)]
    if not days and market_date is not None:
        log(f"  dca: already bought for {market_date}; just updating values")

    holdings = {}
    for lot in pf["buys"]:
        v, price = _value(lot, close, splits)
        h = holdings.setdefault(lot["ticker"], {"ticker": lot["ticker"], "name": lot["name"], "buys": 0,
                                                "invested": 0.0, "value": 0.0, "first_bought": lot["date"]})
        h["buys"] += 1
        h["invested"] += lot["dollars"]
        h["value"] += v
        h["price"] = round(price, 2)
    for h in holdings.values():
        h["gain_pct"] = round((h["value"] / h["invested"] - 1) * 100, 1)
        h["invested"], h["value"] = round(h["invested"], 2), round(h["value"], 2)

    priced_on = close.dropna(how="all").index[-1].date()
    if pf["buys"]:
        pf["history"] = [h for h in pf["history"] if h["date"] != str(priced_on)]
        pf["history"].append(_history_point(pf, close, splits, priced_on))
        pf["history"].sort(key=lambda h: h["date"])
    pf["holdings"] = sorted(holdings.values(), key=lambda h: -h["value"])
    pf["updated"] = str(priced_on)
    path.write_text(json.dumps(pf, indent=1))
    return pf


if __name__ == "__main__":
    # One-time backfill: replay every day portfolio #1 bought, using the same saved picks.
    from pathlib import Path
    res = Path(__file__).parent / "results"
    p1 = json.loads((res / "portfolio.json").read_text())
    by_day = {}
    for b in p1["buys"]:
        by_day.setdefault(b["date"], []).append((b["ticker"], b["name"], b["price"]))
    pf = update({}, None, res / "dca.json", backfill=[(dt.date.fromisoformat(d), ps) for d, ps in sorted(by_day.items())])
    for h in pf["history"]:
        print(h)
