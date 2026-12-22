# app/analytics/view.py — pure helpers for the Analytics tab: ranking, comparisons and plain-language takeaways.
from statistics import median
from typing import Any

SORTS = {
    "views": "Views", "likes": "Likes", "comments": "Comments", "shares": "Shares", "saves": "Saves",
    "follows": "Follows via bot", "engagement": "Engagement",
}
MIN_REELS = 3       # fewer than this and "your usual reel" means nothing
MIN_COMMENTS = 20   # before naming a busiest hour
MIN_SENT = 10       # before comparing DM texts


def compact(n: float | None) -> str:
    """1284 -> '1,284', 12900 -> '12.9K'. Missing values show a dash, never 0."""
    if n is None:
        return "–"
    for size, unit in ((1_000_000, "M"), (10_000, "K")):
        if n >= size:
            return f"{n / (1_000_000 if unit == 'M' else 1000):.1f}".removesuffix(".0") + unit
    return f"{n:,.0f}"


def share(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


def hour_label(h: int) -> str:
    return f"{h % 12 or 12} {'AM' if h < 12 else 'PM'}"


def engagement(r: dict[str, Any]) -> float | None:
    """Likes + comments + saves + shares, per 100 people reached. Needs all five numbers."""
    parts = [r[k] for k in ("likes", "comments", "saves", "shares")]
    if not r["reach"] or any(p is None for p in parts):
        return None
    return 100 * float(sum(parts)) / float(r["reach"])


def show(metric: str, v: float | None) -> str:
    if metric == "engagement":
        return "–" if v is None else f"{v:.1f}%"
    return compact(v)


def title(r: dict[str, Any]) -> str:
    first = str(r["caption"]).strip().splitlines()[0].strip() if str(r["caption"]).strip() else ""
    return (first[:70] + "…" if len(first) > 70 else first) or "Reel without a caption"


def rank(rows: list[dict[str, Any]], metric: str) -> list[dict[str, Any]]:
    """Best first, each with a bar width and how it compares with the usual (median) reel."""
    out = [{**r, "engagement": engagement(r), "title": title(r)} for r in rows]
    out.sort(key=lambda r: (r[metric] is not None, r[metric] or 0), reverse=True)
    known = [r[metric] for r in out if r[metric] is not None]
    top, usual = max(known, default=0), median(known) if len(known) >= MIN_REELS else 0
    for r in out:
        v = r[metric]
        r["shown"] = show(metric, v)
        r["width"] = round(100 * v / top, 1) if v and top else 0
        r["versus"] = f"{v / usual:.1f}× your usual reel" if v is not None and usual else None
    return out


def reel_takeaways(ranked: list[dict[str, Any]]) -> list[str]:
    if len(ranked) < MIN_REELS:
        return []
    out = []
    for metric, text in (("views", "Most watched"), ("engagement", "Best engagement for its reach"),
                         ("saves", "Most saved"), ("shares", "Most shared"), ("follows", "Most new follows via the bot")):
        known = [r for r in ranked if r[metric]]
        if not known:
            continue
        best = max(known, key=lambda r: r[metric])
        out.append(f"{text}: “{best['title']}” ({show(metric, best[metric])})")
    return out


def bot_takeaways(f: dict[str, int], texts: list[dict[str, Any]], hours: list[int]) -> list[str]:
    out = []
    if f["dms"] >= MIN_SENT:
        no_tap, stuck = f["dms"] - f["taps"], f["taps"] - f["delivered"]
        if no_tap >= stuck and no_tap:
            out.append(f"Biggest drop: {no_tap} of {f['dms']} people got the DM but never tapped the button. "
                       "A clearer DM text or button label is the thing to try.")
        elif stuck:
            out.append(f"Biggest drop: {stuck} of {f['taps']} people tapped but never got the resource, "
                       "mostly because they didn't follow. Try a friendlier follow message.")
    tried = [t for t in texts if t["sent"] >= MIN_SENT]
    if len(tried) >= 2:
        best = max(tried, key=lambda t: t["taps"] / t["sent"])
        out.append(f"Best DM text: “{best['body'][:60]}{'…' if len(best['body']) > 60 else ''}”, "
                   f"tapped by {share(best['taps'], best['sent'])}%.")
    if sum(hours) >= MIN_COMMENTS:
        h = max(range(24), key=lambda i: hours[i])
        out.append(f"Your audience comments most between {hour_label(h)} and {hour_label((h + 1) % 24)} IST. "
                   "Posting just before that is worth testing.")
    return out
