import os
import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone

CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
SENT_LOG_FILE = "sent_alerts.json"

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def parse_num(val):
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
    if not date_str:
        return None
    try:
        dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def is_major_telegram_catalyst(event_title):
    """Return True only for NFP, CPI, PPI, or FOMC releases."""
    t = event_title.lower()
    keywords = [
        "non-farm",
        "nonfarm",
        "nfp",
        "cpi",
        "consumer price index",
        "ppi",
        "producer price index",
        "fomc",
        "federal funds rate",
    ]
    return any(k in t for k in keywords)


def load_sent_alerts():
    if not os.path.exists(SENT_LOG_FILE):
        return {}
    try:
        with open(SENT_LOG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_sent_alerts(sent_dict):
    # Keep only entries from the last 14 days so the log stays tiny
    cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    cleaned = {k: v for k, v in sent_dict.items() if v >= cutoff}
    with open(SENT_LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(cleaned, f, indent=2)


def send_telegram_alert(signal, minutes_left):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return False

    sast_tz = timezone(timedelta(hours=2))
    event_sast = datetime.fromisoformat(signal["timestamp_utc"]).astimezone(sast_tz)
    time_sast_str = event_sast.strftime("%H:%M SAST (%d %b)")

    emoji = "🟢" if signal["action"] == "BUY" else "🔴"
    message = (
        f"🚨 *XAUUSD 15-MIN PRE-NEWS ALERT*\n\n"
        f"*Event:* {signal['event']}\n"
        f"*Release Time:* {time_sast_str} (in ~{minutes_left} min)\n"
        f"*Signal:* {emoji} *{signal['action']} XAUUSD* ({signal['confidence']}%)\n"
        f"*Forecast:* {signal['forecast']} | *Previous:* {signal['previous']}\n\n"
        f"_{signal['rationale']}_"
    )

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = json.dumps({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "Markdown"
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except Exception:
        return False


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
        if item.get("country") != "USD":
            continue
        impact = str(item.get("impact", "")).strip()
        if impact not in ("High", "Medium"):
            continue

        event_dt = parse_event_datetime(item.get("date", ""))
        if event_dt is None:
            continue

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
    title = ev["event"]
    f_num = ev["forecast_num"]
    p_num = ev["previous_num"]

    is_inflation_or_rate = any(
        k in title.lower()
        for k in ["cpi", "pce", "inflation", "rate", "fomc", "powell", "ppi"]
    )
    is_unemployment_rate = "unemployment" in title.lower()

    if f_num is not None and p_num is not None:
        diff = f_num - p_num
        if is_unemployment_rate:
            if diff > 0:
                action, confidence = "BUY", 73
                rationale = f"Forecast unemployment ({ev['forecast_raw']}) > previous ({ev['previous_raw']}), signaling cooling labor pressure and potential USD pullback."
            elif diff < 0:
                action, confidence = "SELL", 72
                rationale = f"Forecast unemployment ({ev['forecast_raw']}) < previous ({ev['previous_raw']}), supporting USD resilience ahead of release."
            else:
                action, confidence = "BUY", 61
                rationale = f"Forecast matches previous ({ev['forecast_raw']}); baseline bullish drift setup for XAUUSD."
        elif is_inflation_or_rate:
            if diff > 0:
                action, confidence = "SELL", 76
                rationale = f"Forecast ({ev['forecast_raw']}) > previous ({ev['previous_raw']}), pricing firmer inflation/yields that typically pressure XAUUSD."
            elif diff < 0:
                action, confidence = "BUY", 78
                rationale = f"Forecast ({ev['forecast_raw']}) < previous ({ev['previous_raw']}), pointing to easing price pressure and supportive conditions for XAUUSD."
            else:
                action, confidence = "SELL", 62
                rationale = f"Forecast matches previous ({ev['forecast_raw']}); sticky baseline keeps hawkish USD risk active."
        else:
            if diff > 0:
                action, confidence = "SELL", 71
                rationale = f"Stronger forecast ({ev['forecast_raw']} vs {ev['previous_raw']}) favors USD strength and downward pressure on XAUUSD."
            elif diff < 0:
                action, confidence = "BUY", 72
                rationale = f"Softer forecast ({ev['forecast_raw']} vs {ev['previous_raw']}) suggests USD softness ahead of the release, favoring XAUUSD upside."
            else:
                action, confidence = "BUY", 60
                rationale = f"Forecast matches previous ({ev['forecast_raw']}); lean bullish on XAUUSD with tight risk."
    else:
        if is_inflation_or_rate:
            action, confidence = "SELL", 58
            rationale = "No numeric forecast posted yet; hawkish rate/inflation risk leans bearish XAUUSD."
        else:
            action, confidence = "BUY", 58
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

    # Check if any NFP, CPI, PPI, or FOMC event is ~15 minutes away (10 to 20 min window)
    sent_alerts = load_sent_alerts()
    for sig in signals:
        if not is_major_telegram_catalyst(sig["event"]):
            continue

        event_dt = datetime.fromisoformat(sig["timestamp_utc"])
        minutes_until = (event_dt - now_utc).total_seconds() / 60.0
        alert_key = f"{sig['event']}|{sig['timestamp_utc']}"

        if 8 <= minutes_until <= 22 and alert_key not in sent_alerts:
            if send_telegram_alert(sig, round(minutes_until)):
                sent_alerts[alert_key] = now_utc.isoformat()

    save_sent_alerts(sent_alerts)

    payload = {
        "generated_at_utc": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
        "symbol": "XAUUSD",
        "signals": signals,
    }

    with open("signals.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


if __name__ == "__main__":
    main()
