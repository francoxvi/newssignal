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


def format_sast_time(raw_date):
    if not raw_date:
        return "TBD SAST"
    try:
        dt = datetime.datetime.fromisoformat(str(raw_date))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        sast_dt = dt.astimezone(SAST)
        return sast_dt.strftime("%a %d %b · %H:%M SAST")
    except Exception:
        return str(raw_date)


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
                events.append(
                    {
                        "event": item.get("title", "USD Economic Release"),
                        "time": format_sast_time(item.get("date", "")),
                        "forecast_raw": item.get("forecast") or "—",
                        "previous_raw": item.get("previous") or "—",
                        "estimate": parse_numeric(item.get("forecast")),
                        "prev": parse_numeric(item.get("previous")),
                    }
                )
        return events
    except Exception:
        return []


def score_single_event(ev):
    name = ev["event"].upper()
    est = ev["estimate"]
    prev = ev["prev"]

    if est is None or prev is None:
        return 0.0

    # Small tolerance so tiny differences like 0.01 don't over-trigger
    diff = est - prev
    if abs(diff) < 1e-9:
        return 0.0

    # Weight m/m and Core slightly higher than y/y
    weight = 1.0
    if "M/M" in name:
        weight += 0.35
    if "CORE" in name:
        weight += 0.25

    is_inflation_or_rate = any(
        k in name for k in ["CPI", "INFLATION", "RATE", "PCE", "PPI"]
    )

    if is_inflation_or_rate:
        # Higher inflation -> bearish XAUUSD (-1), lower inflation -> bullish XAUUSD (+1)
        return (-1.0 if diff > 0 else 1.0) * weight
    else:
        # Stronger growth/jobs -> bearish XAUUSD (-1), softer -> bullish XAUUSD (+1)
        return (-1.0 if diff > 0 else 1.0) * weight


def build_grouped_signals(events):
    grouped = defaultdict(list)
    for ev in events:
        grouped[ev["time"]].append(ev)

    signals = []
    for time_str, group in grouped.items():
        if len(group) == 1:
            ev = group[0]
            score = score_single_event(ev)
            if score > 0.3:
                direction, label, conf = "BUY XAUUSD", "BUY XAUUSD / SELL USD", "75%"
                reason = f"Forecast ({ev['forecast_raw']}) vs Previous ({ev['previous_raw']}) leans supportive for Gold."
            elif score < -0.3:
                direction, label, conf = "SELL XAUUSD", "SELL XAUUSD / BUY USD", "74%"
                reason = f"Forecast ({ev['forecast_raw']}) vs Previous ({ev['previous_raw']}) leans pressured for Gold."
            else:
                direction, label, conf = "WATCH", "MIXED / WAIT FOR REACTION", "65%"
                reason = f"Forecast ({ev['forecast_raw']}) and Previous ({ev['previous_raw']}) are flat/neutral; wait for release reaction."

            signals.append(
                {
                    "event": ev["event"],
                    "time": time_str,
                    "forecast": ev["forecast_raw"],
                    "previous": ev["previous_raw"],
                    "direction": direction,
                    "signal": label,
                    "confidence": conf,
                    "analysis": reason,
                }
            )
        else:
            # Multiple releases at the exact same timestamp (e.g., all CPI lines at 15:30 SAST)
            scores = [score_single_event(e) for e in group]
            buy_votes = sum(1 for s in scores if s > 0.1)
            sell_votes = sum(1 for s in scores if s < -0.1)
            net_score = sum(scores)

            summary_parts = [
                f"{e['event']}: {e['forecast_raw']} (prev {e['previous_raw']})"
                for e in group
            ]
            combined_forecast = " | ".join(e["forecast_raw"] for e in group[:3])
            combined_prev = " | ".join(e["previous_raw"] for e in group[:3])

            # Only give a directional signal if there is clear alignment without strong tug-of-war
            if buy_votes > 0 and sell_votes == 0 and net_score >= 1.0:
                direction = "BUY XAUUSD"
                label = "OVERALL BUY XAUUSD BIAS"
                conf = "74%"
                reason = "Sub-readings lean softer/supportive for Gold. " + " · ".join(summary_parts)
            elif sell_votes > 0 and buy_votes == 0 and net_score <= -1.0:
                direction = "SELL XAUUSD"
                label = "OVERALL SELL XAUUSD BIAS"
                conf = "74%"
                reason = "Sub-readings lean hotter/pressured for Gold. " + " · ".join(summary_parts)
            else:
                direction = "WATCH"
                label = "MIXED SUB-READINGS — WAIT FOR DROP"
                conf = "68%"
                reason = (
                    "Sub-metrics point in different directions or sit flat, so pre-news bias is mixed. "
                    + " · ".join(summary_parts)
                )

            title = "US CPI Bundle (Core & Headline)" if any("CPI" in e["event"].upper() for e in group) else f"USD News Bundle ({len(group)} Releases)"
            signals.append(
                {
                    "event": title,
                    "time": time_str,
                    "forecast": combined_forecast,
                    "previous": combined_prev,
                    "direction": direction,
                    "signal": label,
                    "confidence": conf,
                    "analysis": reason,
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
