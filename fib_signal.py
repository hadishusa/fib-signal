"""Nifty 50 Fibonacci retracement scanner (daily candles) with email alerts."""
import io, os, smtplib, sys
from datetime import datetime, time
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

FIB_LEVEL = 0.615   # aapka level; standard golden ratio 0.618 hai
STOP_LEVEL = 0.786
TOLERANCE = 0.01    # level ke 1% aas-paas
LOOKBACK = 120      # trading days
MIN_SWING = 0.10    # kam se kam 10% ka move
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


def main():
    test = os.environ.get("TEST_MODE") == "true"
    now = datetime.now(IST)
    syms = symbols()
    data = yf.download([s + ".NS" for s in syms], period="1y", interval="1d",
                       group_by="ticker", auto_adjust=True, progress=False)
    signals, scanned = [], 0
    for s in syms:
        try:
            df = data[s + ".NS"][["Open", "High", "Low", "Close"]].dropna()
            if now.time() < time(15, 45):          # aaj ki adhoori candle hatao
                df = df[df.index.date < now.date()]
            elif not test and df.index[-1].date() != now.date():
                continue                           # holiday / purana data
            if df.empty:
                continue
            scanned += 1
            r = analyse(df)
            if r:
                signals.append((s, r))
        except Exception as e:
            print(s, "skip:", e)

    print(f"Scanned {scanned}/{len(syms)}, signals: {len(signals)}")
    if scanned == 0:
        if not data.dropna(how="all").empty and not test:
            print("Aaj ka data nahi (holiday ho sakta hai).")
            return
        sys.exit("Data download fail hua")

    lines = [f"{r['side']} {s}\n  Price: {r['price']:.2f} | Fib level: {r['level']:.2f}\n"
             f"  Stoploss: {r['stop']:.2f} | Target: {r['target']:.2f} | R:R 1:{r['rr']:.1f}\n"
             for s, r in sorted(signals, key=lambda x: -x[1]["rr"])]
    body = "\n".join(lines) or "Aaj koi setup nahi mila."
    body += f"\n\nScanned: {scanned} stocks. Sirf jankari ke liye, financial advice nahi."
    if signals or test:
        send_email(f"Fib signals {now:%d-%b}: {len(signals)}", body)
        print("Email bhej diya.")


if __name__ == "__main__":
    main()
