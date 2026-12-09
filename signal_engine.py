import re
import json
import datetime
import urllib.request
from collections import defaultdict
from zoneinfo import ZoneInfo

SAST = ZoneInfo("Africa/Johannesburg")
UTC = datetime.timezone.utc


def parse_numeric(val):
    if val is None or val == "":
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", str(val))
    if not cleaned or cleaned in {".", "-", "-."}:
        return None
    try:
        num = float(cleaned)
    except ValueError:
        return None
    raw_str = str(val).upper()
    if "B" in raw_str:
        num *= 1_000_000_000
    elif "M" in raw_str:
        num *= 1_000_000
    elif "K" in raw_str:
        num *= 1_000
    return num


def parse_dt(raw_date):
    if not raw_date:
        return None
    try:
        dt = datetime.datetime.fromisoformat(str(raw_date))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(SAST)
    except Exception:
        return None


def score_single_item(name, est, prev, f_raw, p_raw):
    # Weight Core CPI slightly higher than headline CPI
    weight = 1.25 if "CORE" in name.upper() else 1.0

    if est is None or prev is None:
        return 0.0, f"{name}: pending forecast ({f_raw} vs {p_raw})"

    diff = est - prev
    is_inflation_or_rate = any(
        k in name.upper() for k in ["CPI", "INFLATION", "RATE", "PCE", "PPI"]
    )

    if is_inflation_or_rate:
        if diff < 0:
            return weight, f"{name}: {f_raw} < {p_raw} (softer inflation -> Gold bullish)"
        elif diff > 0:
            return -weight, f"{name}: {f_raw} > {p_raw} (hotter inflation -> Gold bearish)"
        else:
            return 0.0, f"{name}: {f_raw} = {p_raw} (flat / breakout watch)"
    else:
        if diff < 0:
            return weight, f"{name}: {f_raw} < {p_raw} (softer data -> Gold bullish)"
        elif diff > 0:
            return -weight, f"{name}: {f_raw} > {p_raw} (stronger data -> Gold bearish)"
        else:
            return 0.0, f"{name}: {f_raw} = {p_raw} (flat / breakout watch)"


def fetch_upcoming_events():
    url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        events = []
        for item in raw:
            if item.get("country") == "USD" and item.get("impact") == "High":
                dt_sast = parse_dt(item.get("date", ""))
                events.append(
                    {
                        "event": item.get("title", "USD Economic Release"),
                        "dt_sast": dt_sast,
                        "time": dt_sast.strftime("%a %d %b · %H:%M SAST") if dt_sast else "TBD SAST",
                        "forecast_raw": item.get("forecast") or "—",
                        "previous_raw": item.get("previous") or "—",
                        "estimate": parse_numeric(item.get("forecast")),
                        "prev": parse_numeric(item.get("previous")),
                    }
                )
        return events
    except Exception:
        sample_dt = datetime.datetime(2026, 12, 10, 15, 30, tzinfo=SAST)
        return [
            {
                "event": "Core CPI m/m",
                "dt_sast": sample_dt,
                "time": sample_dt.strftime("%a %d %b · %H:%M SAST"),
                "forecast_raw": "0.2%",
                "previous_raw": "0.3%",
                "estimate": 0.2,
                "prev": 0.3,
            },
            {
                "event": "Core CPI y/y",
                "dt_sast": sample_dt,
                "time": sample_dt.strftime("%a %d %b · %H:%M SAST"),
                "forecast_raw": "2.9%",
                "previous_raw": "2.6%",
                "estimate": 2.9,
                "prev": 2.6,
            },
            {
                "event": "CPI m/m",
                "dt_sast": sample_dt,
                "time": sample_dt.strftime("%a %d %b · %H:%M SAST"),
                "forecast_raw": "-0.1%",
                "previous_raw": "0.4%",
                "estimate": -0.1,
                "prev": 0.4,
            },
            {
                "event": "CPI y/y",
                "dt_sast": sample_dt,
                "time": sample_dt.strftime("%a %d %b · %H:%M SAST"),
                "forecast_raw": "3.7%",
                "previous_raw": "3.7%",
                "estimate": 3.7,
                "prev": 3.7,
            },
        ]


def build_grouped_signals(events):
    grouped = defaultdict(list)
    for ev in events:
        key = ev["dt_sast"].isoformat() if ev["dt_sast"] else ev["time"]
        grouped[key].append(ev)

    signals = []
    for _, items in grouped.items():
        first = items[0]
        total_score = 0.0
        breakdown = []

        # Group CPI sub-releases under a single "US CPI Release" card
        is_cpi_bundle = any("CPI" in it["event"].upper() for it in items)
        title = "US CPI Release (Combined)" if is_cpi_bundle and len(items) > 1 else (
            "US CPI Release" if is_cpi_bundle else first["event"]
        )

        for it in items:
            pts, note = score_single_item(
                it["event"], it["estimate"], it["prev"], it["forecast_raw"], it["previous_raw"]
            )
            total_score += pts
            breakdown.append(
                {
                    "metric": it["event"],
                    "forecast": it["forecast_raw"],
                    "previous": it["previous_raw"],
                    "note": note,
                }
            )

        if total_score >= 0.75:
            direction = "BUY XAUUSD"
            bias = "BUY XAUUSD"
            confidence = f"{min(85, int(68 + total_score * 5))}%"
            summary = f"Net bullish Gold score ({total_score:+.2f}): softer sub-readings outweigh hotter or flat ones."
        elif total_score <= -0.75:
            direction = "SELL XAUUSD"
            bias = "SELL XAUUSD"
            confidence = f"{min(85, int(68 + abs(total_score) * 5))}%"
            summary = f"Net bearish Gold score ({total_score:+.2f}): hotter sub-readings outweigh softer or flat ones."
        else:
            direction = "WATCH"
            bias = "NO CLEAR EDGE — WAIT"
            confidence = "55%"
            summary = f"Mixed/flat sub-readings (net score {total_score:+.2f}): wait for post-release price reaction instead of pre-guessing."

        signals.append(
            {
                "event": title,
                "time": first["time"],
                "direction": direction,
                "signal": bias,
                "confidence": confidence,
                "net_score": f"{total_score:+.2f}",
                "analysis": summary,
                "breakdown": breakdown,
            }
        )

    return signals


def main():
    events = fetch_upcoming_events()
    signals = build_grouped_signals(events)[:10]
    now_sast = datetime.datetime.now(SAST).strftime("%Y-%m-%d %H:%M SAST")

    payload = {
        "last_updated": now_sast,
        "signals": signals,
    }
    with open("signals.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


if __name__ == "__main__":
    main()
