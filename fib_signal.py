"""Nifty 50 Fibonacci retracement scanner (15-minute candles, intraday) with email alerts."""
import io, os, smtplib, sys
import time as clock
from datetime import datetime, time, timedelta
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

FIB_LEVEL = 0.615   # aapka level; standard golden ratio 0.618 hai
STOP_LEVEL = 0.786
TOLERANCE = 0.002   # level ke 0.2% aas-paas
LOOKBACK = 75       # 15m candles (lagbhag 3 din)
MIN_SWING = 0.015   # kam se kam 1.5% ka move
IST = ZoneInfo("Asia/Kolkata")

FALLBACK = """ADANIENT ADANIPORTS APOLLOHOSP ASIANPAINT AXISBANK BAJAJ-AUTO BAJFINANCE
BAJAJFINSV BEL BHARTIARTL CIPLA COALINDIA DRREDDY EICHERMOT ETERNAL GRASIM HCLTECH HDFCBANK
HDFCLIFE HINDALCO HINDUNILVR ICICIBANK ITC INFY INDIGO JSWSTEEL JIOFIN KOTAKBANK LT M&M MARUTI
MAXHEALTH NTPC NESTLEIND ONGC POWERGRID RELIANCE SBILIFE SHRIRAMFIN SBIN SUNPHARMA TCS
TATACONSUM TMPV TATASTEEL TECHM TITAN TRENT ULTRACEMCO WIPRO""".split()


def symbols():
    """NSE ki latest Nifty 50 list; fail hone par fallback."""
    url = "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv"
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        r.raise_for_status()
        s = pd.read_csv(io.StringIO(r.text))["Symbol"].tolist()
        if len(s) >= 50:
            return s
    except Exception as e:
        print("NSE list nahi mili, fallback use:", e)
    return FALLBACK


def analyse(df):
    """Signal dict ya None. df: Open/High/Low/Close, sirf complete candles."""
    df = df.dropna().tail(LOOKBACK)
    if len(df) < 60:
        return None
    hi_i = int(df["High"].values.argmax())
    lo_i = int(df["Low"].values.argmin())
    high, low = float(df["High"].iloc[hi_i]), float(df["Low"].iloc[lo_i])
    rng = high - low
    if rng / low < MIN_SWING:
        return None
    last, prev = df.iloc[-1], df.iloc[-2]
    o, h, l, c = (float(last[k]) for k in ("Open", "High", "Low", "Close"))

    up = lo_i < hi_i                       # pehle low, phir high = uptrend
    end = hi_i if up else lo_i
    if end >= len(df) - 3:                 # pullback abhi shuru hi hua hai
        return None
    d = 1 if up else -1
    start = high if up else low
    level = start - d * FIB_LEVEL * rng
    stop = start - d * STOP_LEVEL * rng
    target = start

    between = df["Close"].iloc[end + 1:-1]
    if ((between - stop) * d < 0).any():   # setup pehle hi fail ho chuka
        return None
    touched = (l if up else h)
    touched_ok = (touched - level) * d <= level * TOLERANCE
    bounced = (c - level) * d > 0 and (c - o) * d > 0 and (c - float(prev["Close"])) * d > 0
    if not (touched_ok and bounced):
        return None
    risk, reward = (c - stop) * d, (target - c) * d
    if risk <= 0 or reward <= 0:
        return None
    return {"side": "BUY" if up else "SELL", "price": c, "level": level,
            "stop": stop, "target": target, "rr": reward / risk}


def send_email(subject, body):
    user, pwd = os.environ["EMAIL_USER"], os.environ["EMAIL_APP_PASSWORD"]
    msg = EmailMessage()
    msg["Subject"], msg["From"] = subject, user
    msg["To"] = os.environ.get("EMAIL_TO") or user
    msg.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(user, pwd)
        s.send_message(msg)


def scan(syms, test):
    """Aakhri poori 15m candle par signals. Returns (scanned, signals)."""
    data = yf.download([s + ".NS" for s in syms], period="10d", interval="15m",
                       group_by="ticker", auto_adjust=True, progress=False)
    now = datetime.now(IST)
    found, scanned = [], 0
    for s in syms:
        try:
            df = data[s + ".NS"][["Open", "High", "Low", "Close"]].dropna()
            df.index = df.index.tz_convert(IST)
            df = df[df.index + timedelta(minutes=15) <= now]     # adhoori candle hatao
            if df.empty:
                continue
            closed = df.index[-1] + timedelta(minutes=15)
            if not test and now - closed > timedelta(minutes=20):  # purana data
                continue
            scanned += 1
            r = analyse(df)
            if r:
                r["candle"] = closed
                found.append((s, r))
        except Exception as e:
            print(s, "skip:", e)
    return scanned, found


def alert(signals, scanned, demo=False):
    now = datetime.now(IST)
    lines = [f"{r['side']} {s}  (candle {r['candle']:%H:%M})\n"
             f"  Price: {r['price']:.2f} | Fib level: {r['level']:.2f}\n"
             f"  Stoploss: {r['stop']:.2f} | Target: {r['target']:.2f} | R:R 1:{r['rr']:.1f}\n"
             for s, r in sorted(signals, key=lambda x: -x[1]["rr"])]
    body = "\n".join(lines) or "Abhi koi setup nahi mila."
    body += f"\n\nScanned: {scanned} stocks, 15m. Data late ho sakta hai, price check karein. Financial advice nahi."
    if demo:
        body = "*** DEMO - yeh naqli data hai, koi trade mat lijiye ***\n\n" + body
    send_email(("DEMO - " if demo else "") + f"Intraday Fib {now:%d-%b %H:%M}: {len(signals)} signal", body)
    print("Email bhej diya.")


def main():
    if os.environ.get("DEMO_MODE") == "true":
        fake = {"side": "BUY", "price": 1012.0, "level": 1007.7, "stop": 1001.0,
                "target": 1032.0, "rr": 1.8, "candle": datetime.now(IST)}
        alert([("DEMOSTOCK", fake)], 50, demo=True)
        return
    syms = symbols()
    if os.environ.get("TEST_MODE") == "true":
        scanned, found = scan(syms, True)
        print(f"Scanned {scanned}/{len(syms)}, signals: {len(found)}")
        if not scanned:
            sys.exit("Data download fail hua")
        alert(found, scanned)
        return

    start = datetime.now(IST)
    today = start.date()
    if start.weekday() >= 5:
        return
    at = lambda h, m: datetime.combine(today, time(h, m), IST)
    # ek job lagbhag 3h15m chalti hai, taaki dono jobs milkar poora din cover karein
    end = min(at(15, 5), max(start, at(9, 15)) + timedelta(minutes=195))
    sent, ever_fresh, errors, tries = set(), False, 0, 0
    while datetime.now(IST) < end:
        now = datetime.now(IST)
        if now >= at(9, 31):
            tries += 1
            try:
                scanned, found = scan(syms, False)
                new = [(s, r) for s, r in found if (s, r["side"]) not in sent]
                print(f"{now:%H:%M} scanned {scanned}, naye signals: {len(new)}", flush=True)
                if new:
                    alert(new, scanned)
                    sent.update((s, r["side"]) for s, r in new)
                ever_fresh = ever_fresh or scanned > 0
            except Exception as e:
                errors += 1
                print("Scan error:", e, flush=True)
            if not ever_fresh and tries >= 3 and now >= at(10, 15):
                sys.exit("Aaj fresh data nahi mila (holiday ya data problem)")
        # agli candle close hone ke 1 minute baad
        now = datetime.now(IST)
        nxt = now.replace(second=0, microsecond=0) + timedelta(minutes=15 - (now.minute - 1) % 15)
        clock.sleep((nxt - now).total_seconds())
    if errors:    # run ko fail dikhao, taaki GitHub aapko email kare
        sys.exit(f"{errors} scan/email error hue")


if __name__ == "__main__":
    main()
