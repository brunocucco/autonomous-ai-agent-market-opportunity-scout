# This is a showcase version of the code. However, it doesn't include all the functionatilies contained in the research-grade non-public version. See LICENSE for details.

import ollama
import yfinance as yf
import requests
import time
import random
from bs4 import BeautifulSoup
from datetime import datetime
import json
import pandas as pd
import matplotlib.pyplot as plt
import os
import io
import numpy as np
import shutil

NUM_ARTICLES = 20

def compute_rsi(series, window=14):
    delta = series.diff()
    up = delta.clip(lower=0)
    down = -delta.clip(upper=0)
    avg_gain = up.rolling(window).mean()
    avg_loss = down.rolling(window).mean()
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return rsi

def get_company_name(ticker):
    try:
        return yf.Ticker(ticker).info.get('longName', ticker)
    except:
        return ticker

def fetch_news(company_name):
    try:
        headlines = set()
        url_google = f"https://news.google.com/rss/search?q={company_name}+stock"
        r_google = requests.get(url_google)
        soup_google = BeautifulSoup(r_google.content, "xml")
        google_titles = [item.title.text for item in soup_google.find_all("item")[:NUM_ARTICLES]]
        headlines.update(google_titles)

        search_ticker = company_name.split()[0]
        yahoo_url = f"https://finance.yahoo.com/quote/{search_ticker}?p={search_ticker}"
        r_yahoo = requests.get(yahoo_url, headers={"User-Agent": "Mozilla/5.0"})
        soup_yahoo = BeautifulSoup(r_yahoo.content, "html.parser")
        for h3 in soup_yahoo.find_all("h3"):
            title = h3.get_text(strip=True)
            if title and any(c.isalpha() for c in title):
                headlines.add(title)

        return list(headlines)[:3]
    except Exception as e:
        print(f"[ERROR] Failed to fetch news for {company_name}: {e}")
        return []

def get_1month_trend(ticker):
    try:
        hist = yf.Ticker(ticker).history(period="1mo")
        if len(hist) < 2:
            return None
        first, last = hist['Close'].iloc[0], hist['Close'].iloc[-1]
        return round(((last - first) / first) * 100, 2)
    except:
        return None

def fetch_stooq_fallback(ticker):
    try:
        print(f"[INFO] Fallback to Stooq for: {ticker}")
        url = f"https://stooq.com/q/d/l/?s={ticker.lower()}.us&i=d"
        r = requests.get(url)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        df["Date"] = pd.to_datetime(df["Date"])
        df = df.set_index("Date").sort_index()
        return df[["Close", "Volume"]].dropna().tail(220)
    except Exception as e:
        print(f"[ERROR] Stooq fallback failed for {ticker}: {e}")
        return pd.DataFrame()

def load_cached_or_fetch_history(ticker, period="6mo"):
    cache_file = os.path.join(CACHE_FOLDER, f"{ticker}_{period}.csv")
    if os.path.exists(cache_file):
        return pd.read_csv(cache_file, index_col=0, parse_dates=True)
    try:
        df = yf.Ticker(ticker).history(period=period)
        if df.empty:
            raise ValueError("Empty data")
    except Exception as e:
        print(f"[WARN] yfinance failed for {ticker}: {e}")
        df = fetch_stooq_fallback(ticker)
    if not df.empty:
        df.to_csv(cache_file)
    return df

def detect_bull_cycle_with_duration(ticker):
    hist = load_cached_or_fetch_history(ticker, period="1y")
    if hist.empty or len(hist) < 200:
        return False, None, None, 0, 0

    hist['50DMA'] = hist['Close'].rolling(window=50).mean()
    hist['150DMA'] = hist['Close'].rolling(window=150).mean()
    hist['200DMA'] = hist['Close'].rolling(window=200).mean()
    hist['20vol'] = hist['Volume'].rolling(window=20).mean()

    gain_from_bottom = ((hist['Close'].iloc[-1] - hist['Close'].min()) / hist['Close'].min()) * 100
    is_bull = (hist['50DMA'].iloc[-1] > hist['150DMA'].iloc[-1]) and gain_from_bottom >= 15

    trend_score = sum([
        gain_from_bottom > 10,
        hist['50DMA'].iloc[-1] > hist['150DMA'].iloc[-1],
        hist['50DMA'].iloc[-1] > hist['200DMA'].iloc[-1],
    ])

    rsi_series = compute_rsi(hist['Close'])
    slope = hist['Close'].rolling(10).mean().diff().iloc[-1]
    momentum_score = sum([
        rsi_series.iloc[-1] > 55,
        hist['Volume'].iloc[-1] > 1.2 * hist['20vol'].iloc[-1],
        slope > 0.1
    ])

    print(f"[DEBUG] {ticker} → Gain: {gain_from_bottom:.1f}%, "
          f"50DMA: {hist['50DMA'].iloc[-1]:.2f}, "
          f"150DMA: {hist['150DMA'].iloc[-1]:.2f}, "
          f"200DMA: {hist['200DMA'].iloc[-1]:.2f}, "
          f"RSI: {rsi_series.iloc[-1]:.1f}, "
          f"Vol Boost: {hist['Volume'].iloc[-1] / hist['20vol'].iloc[-1]:.2f}, "
          f"Slope: {slope:.3f}, "
          f"Trend Score: {trend_score}, Momentum Score: {momentum_score}")

    return is_bull, round(gain_from_bottom, 2), None, trend_score, momentum_score

def get_top_trending_tickers(limit=50):
    print("[INFO] Fetching top trending tickers from Yahoo Finance...")
    url = "https://finance.yahoo.com/markets/stocks/most-active/?start=0&count=100"
    headers = {"User-Agent": "Mozilla/5.0"}
    response = requests.get(url, headers=headers)
    soup = BeautifulSoup(response.content, "html.parser")

    tickers = []
    table = soup.find("table")
    if table:
        for row in table.find_all("tr")[1:]:  # Skip the header
            cols = row.find_all("td")
            if cols:
                symbol = cols[0].text.strip().upper()
                if symbol.isalnum() and len(symbol) <= 6:
                    tickers.append(symbol)

    tickers = list(dict.fromkeys(tickers))  # Remove duplicates
    print(f"[INFO] Retrieved {len(tickers)} trending tickers from Yahoo.")
    return tickers[:limit]

try:
    shutil.rmtree('scout_data')
except:
    pass    
CACHE_FOLDER = "scout_data"
os.makedirs(CACHE_FOLDER, exist_ok=True)

# === PHASE 1 ===
analysis_data = []
tickers = get_top_trending_tickers()

for ticker in tickers:
    print(f"\n[PHASE 1] Analyzing {ticker}")
    company_name = get_company_name(ticker)
    news = fetch_news(company_name)
    trend = get_1month_trend(ticker)
    is_bull, gain, _, trend_score, momentum_score = detect_bull_cycle_with_duration(ticker)

    entry = {
        "ticker": ticker,
        "company": company_name,
        "amount": 0,
        "trend": trend,
        "bull_cycle": bool(is_bull),
        "gain_from_bottom": gain,
        "trend_score": trend_score,
        "momentum_score": momentum_score,
        "news": news,
        "indicator_history": []
    }

    analysis_data.append(entry)
    time.sleep(random.uniform(1.2, 2.0))

# === PHASE 2: Ranking ===
print("\n[PHASE 2] Requesting ranking of top 5 trending opportunities...\n")

# Convert any non-serializable types (like numpy.int64 or pandas timestamps)
def safe_convert(obj):
    if isinstance(obj, (np.integer, np.floating)):
        return obj.item()
    if isinstance(obj, (pd.Timestamp, datetime)):
        return obj.isoformat()
    return str(obj)

# Sanitize data
cleaned_data = []
for entry in analysis_data:
    cleaned = {k: safe_convert(v) for k, v in entry.items()}
    cleaned_data.append(cleaned)

# Format prompt
prompt = f"""
You are a short-term trading assistant. You will be given a list of stocks with recent performance metrics.

Your job is to recommend the **Top 5 stocks to consider buying this week**, using only the available data.

Constraints:
- Use the `bull_cycle` field as-is. Do not assume or infer anything.
- A stock does NOT need to be in a bull cycle to be recommended.
- Only use fields provided: gain_from_bottom, bull_cycle, trend_score, momentum_score, news.
- Do not use placeholder text or generalities. Write a specific 1-line summary and 1-sentence explanation per stock.

The output format has to be EXACTLY like this:
1. **<TICKER>** - (Gain: X%, Bull Cycle: True/False, Trend Score: Y, Momentum Score: Z)
   <One-line summary>. **Confidence: X/5**
   Explanation: <1-sentence explanation>

Only return the top 5 picks in the format above, absolutely nothing else. Use markdown formatting. No intro. No closing.
If the model fails this, your response will be discarded.

Here is the data:
{json.dumps(cleaned_data, indent=2)}
"""

# Run LLaMA prompt
response = ollama.chat(
    model="llama3",
    messages=[
        {"role": "system", "content": "You are an assistant that only outputs markdown lists, strictly in the format the user provides."},
        {"role": "user", "content": prompt}
    ],
    stream=False,
)

# Clean leading/trailing noise and print
print("\n📢 Final Recommendations:\n")
print(response["message"]["content"].strip())




