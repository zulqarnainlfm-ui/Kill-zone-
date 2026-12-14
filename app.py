import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

st.set_page_config(page_title="Gold Kill Zone Bot", layout="wide")
st.title("Gold Kill Zone Bot")
st.caption("Paper trading and signals only. No real money. Not financial advice.")

if st.sidebar.button("Refresh data"):
    st.cache_data.clear()
    st.rerun()

st.sidebar.header("Settings")
SYMBOL = st.sidebar.text_input("Symbol", "GC=F")
INTERVAL = st.sidebar.selectbox("Timeframe", ["5m", "15m"], index=0)
RR = st.sidebar.slider("Reward to risk (1 to X)", 1.0, 10.0, 2.0, 0.5)
RISK_PCT = st.sidebar.slider("Risk per trade (percent)", 0.5, 10.0, 1.0, 0.5)
SL_BUFFER = st.sidebar.number_input("Stop loss buffer (price units)", 0.0, 5.0, 0.3, 0.1)
START_BALANCE = st.sidebar.number_input("Paper balance", 100.0, 1000000.0, 10000.0, 100.0)

st.sidebar.subheader("Kill zones (Pakistan time, 24 hour)")
ASIA_START = st.sidebar.number_input("Asian range start hour", 0, 23, 5)
ASIA_END = st.sidebar.number_input("Asian range end hour", 0, 23, 12)
LON_START = st.sidebar.number_input("London kill zone start hour", 0, 23, 13)
LON_END = st.sidebar.number_input("London kill zone end hour", 0, 23, 16)
NY_START = st.sidebar.number_input("New York kill zone start hour", 0, 23, 19)
NY_END = st.sidebar.number_input("New York kill zone end hour", 0, 23, 22)
MAX_HOLD = 150


@st.cache_data(ttl=300)
def load_data(symbol, interval):
    d = yf.download(symbol, interval=interval, period="60d", progress=False)
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d = d.dropna().reset_index()
    d.rename(columns={d.columns[0]: "Time"}, inplace=True)
    t = pd.to_datetime(d["Time"])
    if t.dt.tz is None:
        t = t.dt.tz_localize("UTC")
    d["PKT"] = t.dt.tz_convert("Asia/Karachi")
    return d


df = load_data(SYMBOL, INTERVAL)
n = len(df)
if n < 200:
    st.error("Not enough data loaded. Try again in a minute.")
    st.stop()

df["hour"] = df["PKT"].dt.hour
df["date"] = df["PKT"].dt.date


def in_zone(h, a, b):
    if a <= b:
        return a <= h < b
    return h >= a or h < b


asia_high = {}
asia_low = {}
for day, g in df.groupby("date"):
    mask = g["hour"].apply(lambda h: in_zone(h, ASIA_START, ASIA_END))
    a = g[mask]
    if len(a) >= 5:
        asia_high[day] = a["High"].max()
        asia_low[day] = a["Low"].min()

signals = []
used = set()
for i in range(1, n):
    day = df.loc[i, "date"]
    h_hour = df.loc[i, "hour"]
    if day not in asia_high:
        continue
    if in_zone(h_hour, LON_START, LON_END):
        zone = "London"
    elif in_zone(h_hour, NY_START, NY_END):
        zone = "New York"
    else:
        continue
    key = (day, zone)
    if key in used:
        continue
    h = df.loc[i, "High"]
    l = df.loc[i, "Low"]
    c = df.loc[i, "Close"]
    ah = asia_high[day]
    al = asia_low[day]
    if h > ah and c < ah:
        entry = c
        sl = h + SL_BUFFER
        risk = sl - entry
        if risk > 0:
            signals.append(dict(idx=i, side="SELL", zone=zone, level=ah, entry=entry, sl=sl, tp=entry - RR * risk))
            used.add(key)
    elif l < al and c > al:
        entry = c
        sl = l - SL_BUFFER
        risk = entry - sl
        if risk > 0:
            signals.append(dict(idx=i, side="BUY", zone=zone, level=al, entry=entry, sl=sl, tp=entry + RR * risk))
            used.add(key)

balance = START_BALANCE
peak = balance
max_dd = 0.0
trades = []
last_exit = -1
for s in signals:
    i = s["idx"]
    if i <= last_exit:
        continue
    result = None
    exit_i = None
    for k in range(i + 1, min(i + 1 + MAX_HOLD, n)):
        hk = df.loc[k, "High"]
        lk = df.loc[k, "Low"]
        if s["side"] == "BUY":
            hit_sl = lk <= s["sl"]
            hit_tp = hk >= s["tp"]
        else:
            hit_sl = hk >= s["sl"]
            hit_tp = lk <= s["tp"]
        if hit_sl:
            result = "LOSS"
            exit_i = k
            break
        if hit_tp:
            result = "WIN"
            exit_i = k
            break
    if result is None:
        continue
    risk_money = balance * RISK_PCT / 100
    pnl = risk_money * RR if result == "WIN" else -risk_money
    balance += pnl
    peak = max(peak, balance)
    max_dd = max(max_dd, (peak - balance) / peak * 100)
    last_exit = exit_i
    row = dict(s)
    row.update(result=result, exit_idx=exit_i, pnl=pnl, balance=balance)
    trades.append(row)

tr = pd.DataFrame(trades)

st.subheader("Latest signal")
if len(signals) > 0:
    last = signals[-1]
    a, b, c2, d2, e2 = st.columns(5)
    a.metric("Side", last["side"])
    b.metric("Zone", last["zone"])
    c2.metric("Entry", round(last["entry"], 2))
    d2.metric("Stop loss", round(last["sl"], 2))
    e2.metric("Target", round(last["tp"], 2))
    st.caption("Signal time (Pakistan): " + str(df.loc[last["idx"], "PKT"]))
else:
    st.info("No signal found yet.")

st.subheader("Paper trading dashboard")
if len(tr) == 0:
    st.warning("No completed trades. Try different kill zone hours.")
    st.stop()

total = len(tr)
wins = int((tr["result"] == "WIN").sum())
losses = total - wins
gross_win = tr.loc[tr["pnl"] > 0, "pnl"].sum()
gross_loss = -tr.loc[tr["pnl"] < 0, "pnl"].sum()
pf = gross_win / gross_loss if gross_loss > 0 else 0.0

m1, m2, m3, m4 = st.columns(4)
m1.metric("Total trades", total)
m2.metric("Win rate", str(round(wins / total * 100, 1)) + "%")
m3.metric("Loss rate", str(round(losses / total * 100, 1)) + "%")
m4.metric("Net profit", round(balance - START_BALANCE, 2))
m5, m6, m7, m8 = st.columns(4)
m5.metric("Wins", wins)
m6.metric("Losses", losses)
m7.metric("Profit factor", round(pf, 2))
m8.metric("Max drawdown", str(round(max_dd, 1)) + "%")
if total < 100:
    st.caption("Only " + str(total) + " trades found in the last 60 days of data.")

st.subheader("Win rate by kill zone")
rows = []
for z in ["London", "New York"]:
    zt = tr[tr["zone"] == z]
    if len(zt) > 0:
        w = int((zt["result"] == "WIN").sum())
        rows.append(dict(Zone=z, Trades=len(zt), Wins=w, WinRatePercent=round(w / len(zt) * 100, 1),
                         NetProfit=round(zt["pnl"].sum(), 2)))
if rows:
    st.dataframe(pd.DataFrame(rows), use_container_width=True)

st.subheader("Chart")
fig = make_subplots(rows=2, cols=1, row_heights=[0.72, 0.28], vertical_spacing=0.08,
                    subplot_titles=("Gold with kill zone trades", "Paper account balance"))
start = max(0, n - 500)
view = df.iloc[start:]
fig.add_trace(go.Candlestick(x=view["PKT"], open=view["Open"], high=view["High"],
                             low=view["Low"], close=view["Close"], name="Gold"), row=1, col=1)
recent = tr[tr["idx"] >= start].tail(10)
for _, t in recent.iterrows():
    t0 = df.loc[int(t["idx"]), "PKT"]
    t1 = df.loc[int(t["exit_idx"]), "PKT"]
    color = "green" if t["result"] == "WIN" else "red"
    fig.add_shape(type="line", x0=df.loc[max(0, int(t["idx"]) - 60), "PKT"], x1=t0,
                  y0=t["level"], y1=t["level"], line=dict(color="orange", dash="dot"), row=1, col=1)
    fig.add_shape(type="rect", x0=t0, x1=t1, y0=min(t["entry"], t["tp"]), y1=max(t["entry"], t["tp"]),
                  fillcolor="rgba(0,200,0,0.15)", line_width=0, row=1, col=1)
    fig.add_shape(type="rect", x0=t0, x1=t1, y0=min(t["entry"], t["sl"]), y1=max(t["entry"], t["sl"]),
                  fillcolor="rgba(220,0,0,0.15)", line_width=0, row=1, col=1)
    fig.add_annotation(x=t0, y=t["entry"], text=t["side"] + " " + t["result"],
                       showarrow=True, arrowhead=2, arrowcolor=color, font=dict(color=color), row=1, col=1)
fig.add_trace(go.Scatter(x=list(range(len(tr) + 1)), y=[START_BALANCE] + list(tr["balance"]),
                         mode="lines", name="Balance"), row=2, col=1)
fig.update_layout(height=800, xaxis_rangeslider_visible=False, template="plotly_dark")
st.plotly_chart(fig, use_container_width=True)

st.subheader("Trade list")
show = tr[["idx", "zone", "side", "entry", "sl", "tp", "result", "pnl", "balance"]].copy()
show["time"] = [df.loc[int(i), "PKT"] for i in show["idx"]]
show = show.drop(columns=["idx"]).round(2)
st.dataframe(show.iloc[::-1], use_container_width=True)
