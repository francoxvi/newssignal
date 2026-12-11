import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone

CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"


def parse_num(val):
    """Extract numeric value from strings like '3.1%', '185K', '2.4B', '-0.2%'."""
    if val is None or val == "":
        return None
    s = str(val).strip()
    match = re.search(r"-?\d+(?:\.\d+)?", s.replace(",", ""))
    if not match:
        return None
    num = float(match.group(0))
    upper = s.upper()
    if "K" in upper:
        num *= 1_000
    elif "M" in upper:
        num *= 1_000_000
    elif "B" in upper:
        num *= 1_000_000_000
    return num


def parse_event_datetime(date_str):
    """Parse ISO timestamps from calendar feed into timezone-aware UTC datetime."""
    if not date_str:
        return None
    try:
        dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def fetch_upcoming_xauusd_events():
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc + timedelta(days=7)

    req = urllib.request.Request(
        CALENDAR_URL,
        headers={"User-Agent": "Mozilla/5.0"}
    )

    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw_items = json.loads(resp.read().decode("utf-8"))
    except Exception:
        raw_items = []

    upcoming = []
    for item in raw_items:
        # Focus on USD high/medium catalysts that directly drive XAUUSD
        if item.get("country") != "USD":
            continue
        impact = str(item.get("impact", "")).strip()
        if impact not in ("High", "Medium"):
            continue

        event_dt = parse_event_datetime(item.get("date", ""))
        if event_dt is None:
            continue

        # Remove events that already happened; keep upcoming events within next 7 days
        if event_dt <= now_utc or event_dt > cutoff_utc:
            continue

        upcoming.append({
            "event": item.get("title", "USD Economic Release"),
            "impact": impact.upper(),
            "timestamp_utc": event_dt.isoformat(),
            "forecast_raw": item.get("forecast") or "—",
            "previous_raw": item.get("previous") or "—",
            "forecast_num": parse_num(item.get("forecast")),
            "previous_num": parse_num(item.get("previous")),
        })

    upcoming.sort(key=lambda x: x["timestamp_utc"])
    return upcoming


def build_xauusd_signal(ev):
    """Determine BUY or SELL bias for XAUUSD ahead of the release."""
    title = ev["event"]
    f_num = ev["forecast_num"]
    p_num = ev["previous_num"]

    # Inflation / Rate / Hawkish USD pressures: higher forecast -> SELL XAUUSD, lower -> BUY XAUUSD
    is_inflation_or_rate = any(
        k in title.lower()
        for k in ["cpi", "pce", "inflation", "rate", "fomc", "powell", "ppi"]
    )
    # Unemployment rate rising = softer labor market = supportive for Gold (BUY XAUUSD)
    is_unemployment_rate = "unemployment" in title.lower()

    if f_num is not None and p_num is not None:
        diff = f_num - p_num
        if is_unemployment_rate:
            if diff > 0:
                action = "BUY"
                confidence = 73
                rationale = (
                    f"Forecast unemployment ({ev['forecast_raw']}) is above previous ({ev['previous_raw']}), "
                    f"signaling cooling labor pressure and potential USD pullback."
                )
            elif diff < 0:
                action = "SELL"
                confidence = 72
                rationale = (
                    f"Forecast unemployment ({ev['forecast_raw']}) is below previous ({ev['previous_raw']}), "
                    f"supporting USD resilience ahead of release."
                )
            else:
                action = "BUY"
                confidence = 61
                rationale = (
                    f"Forecast matches previous ({ev['forecast_raw']}); baseline bullish drift setup for XAUUSD."
                )
        elif is_inflation_or_rate:
            if diff > 0:
                action = "SELL"
                confidence = 76
                rationale = (
                    f"Forecast ({ev['forecast_raw']}) exceeds previous ({ev['previous_raw']}), "
                    f"pricing firmer inflation/yields that typically pressure XAUUSD."
                )
            elif diff < 0:
                action = "BUY"
                confidence = 78
                rationale = (
                    f"Forecast ({ev['forecast_raw']}) is below previous ({ev['previous_raw']}), "
                    f"pointing to easing price pressure and supportive conditions for XAUUSD."
                )
            else:
                action = "SELL"
                confidence = 62
                rationale = (
                    f"Forecast matches previous ({ev['forecast_raw']}); sticky baseline keeps hawkish USD risk active."
                )
        else:
            # General growth / jobs / activity releases: stronger USD data -> SELL XAUUSD, softer -> BUY XAUUSD
            if diff > 0:
                action = "SELL"
                confidence = 71
                rationale = (
                    f"Stronger forecast ({ev['forecast_raw']} vs {ev['previous_raw']}) favors USD strength "
                    f"and downward pressure on XAUUSD."
                )
            elif diff < 0:
                action = "BUY"
                confidence = 72
                rationale = (
                    f"Softer forecast ({ev['forecast_raw']} vs {ev['previous_raw']}) suggests USD softness "
                    f"ahead of the release, favoring XAUUSD upside."
                )
            else:
                action = "BUY"
                confidence = 60
                rationale = (
                    f"Forecast matches previous ({ev['forecast_raw']}); lean bullish on XAUUSD with tight risk."
                )
    else:
        # Fallback when numeric consensus is not yet published
        if is_inflation_or_rate:
            action = "SELL"
            confidence = 58
            rationale = "No numeric forecast posted yet; hawkish rate/inflation risk leans bearish XAUUSD."
        else:
            action = "BUY"
            confidence = 58
            rationale = "No numeric forecast posted yet; baseline pre-event Gold bias set to BUY."

    return {
        "event": title,
        "impact": ev["impact"],
        "symbol": "XAUUSD",
        "timestamp_utc": ev["timestamp_utc"],
        "forecast": ev["forecast_raw"],
        "previous": ev["previous_raw"],
        "action": action,
        "confidence": confidence,
        "rationale": rationale,
    }


def main():
    now_utc = datetime.now(timezone.utc)
    upcoming_events = fetch_upcoming_xauusd_events()
    signals = [build_xauusd_signal(ev) for ev in upcoming_events]

    payload = {
        "generated_at_utc": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
        "symbol": "XAUUSD",
        "signals": signals,
    }

    with open("signals.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


if __name__ == "__main__":
    main()
