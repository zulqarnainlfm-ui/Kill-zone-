import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

st.set_page_config(page_title="Gold Pro Terminal", layout="wide")

st.markdown("""
<style>
.stApp {background-color: #0b0e14;}
[data-testid="stSidebar"] {background-color: #11151c;}
h1, h2, h3, h4, p, label, span, div {color: #e6e9ef;}
.card {background: #151a23; border: 1px solid #232a36; border-radius: 12px; padding: 14px 16px; margin-bottom: 10px;}
.card .t {font-size: 12px; color: #8b93a3; text-transform: uppercase; letter-spacing: 0.5px;}
.card .v {font-size: 24px; font-weight: 700; margin-top: 4px;}
.green {color: #26d07c !important;}
.red {color: #ff5a5f !important;}
.gold {color: #f5c451 !important;}
.sig {border-radius: 14px; padding: 16px; margin-bottom: 12px;}
.sig.buy {background: rgba(38,208,124,0.12); border: 1px solid #26d07c;}
.sig.sell {background: rgba(255,90,95,0.12); border: 1px solid #ff5a5f;}
.sig.none {background: #151a23; border: 1px solid #232a36;}
.sig .big {font-size: 28px; font-weight: 800;}
.sig .row {display: flex; justify-content: space-between; margin-top: 8px; flex-wrap: wrap; gap: 8px;}
.sig .row div {min-width: 90px;}
.sig .lbl {font-size: 11px; color: #8b93a3; text-transform: uppercase;}
.sig .num {font-size: 18px; font-weight: 700;}
.note {font-size: 12px; color: #8b93a3;}
</style>
""", unsafe_allow_html=True)


def card(title, value, cls=""):
    return "<div class='card'><div class='t'>" + title + "</div><div class='v " + cls + "'>" + str(value) + "</div></div>"


# ---------------- Sidebar ----------------
st.sidebar.markdown("## GOLD PRO")
page = st.sidebar.radio("Menu", ["Dashboard", "Trading", "Markets", "Profile"])
if st.sidebar.button("Refresh data"):
    st.cache_data.clear()
    st.rerun()

if "cfg" not in st.session_state:
    st.session_state.cfg = dict(RR=2.0, RISK=1.0, SLB=0.3, BAL=10000.0, TF="5m",
                                AS=5, AE=12, LS=13, LE=16, NS=19, NE=22)
cfg = st.session_state.cfg


# ---------------- Data ----------------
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


@st.cache_data(ttl=300)
def load_markets():
    items = {"Gold": "GC=F", "Silver": "SI=F", "Oil": "CL=F", "Dollar Index": "DX-Y.NYB",
             "EUR/USD": "EURUSD=X", "GBP/USD": "GBPUSD=X", "Bitcoin": "BTC-USD", "S&P 500": "^GSPC"}
    rows = []
    for name, sym in items.items():
        try:
            d = yf.download(sym, period="5d", interval="1d", progress=False)
            if isinstance(d.columns, pd.MultiIndex):
                d.columns = d.columns.get_level_values(0)
            d = d.dropna()
            last = float(d["Close"].iloc[-1])
            prev = float(d["Close"].iloc[-2])
            rows.append(dict(Market=name, Price=round(last, 4), ChangePercent=round((last - prev) / prev * 100, 2)))
        except Exception:
            rows.append(dict(Market=name, Price=None, ChangePercent=None))
    return pd.DataFrame(rows)


def in_zone(h, a, b):
    if a <= b:
        return a <= h < b
    return h >= a or h < b


def run_strategy(df, c):
    n = len(df)
    df = df.copy()
    df["hour"] = df["PKT"].dt.hour
    df["date"] = df["PKT"].dt.date
    ah = {}
    al = {}
    for day, g in df.groupby("date"):
        m = g["hour"].apply(lambda h: in_zone(h, c["AS"], c["AE"]))
        a = g[m]
        if len(a) >= 5:
            ah[day] = a["High"].max()
            al[day] = a["Low"].min()
    signals = []
    used = set()
    for i in range(1, n):
        day = df.loc[i, "date"]
        hr = df.loc[i, "hour"]
        if day not in ah:
            continue
        if in_zone(hr, c["LS"], c["LE"]):
            zone = "London"
        elif in_zone(hr, c["NS"], c["NE"]):
            zone = "New York"
        else:
            continue
        key = (day, zone)
        if key in used:
            continue
        h = df.loc[i, "High"]
        l = df.loc[i, "Low"]
        cl = df.loc[i, "Close"]
        if h > ah[day] and cl < ah[day]:
            sl = h + c["SLB"]
            risk = sl - cl
            if risk > 0:
                signals.append(dict(idx=i, side="SELL", zone=zone, level=ah[day], entry=cl, sl=sl, tp=cl - c["RR"] * risk))
                used.add(key)
        elif l < al[day] and cl > al[day]:
            sl = l - c["SLB"]
            risk = cl - sl
            if risk > 0:
                signals.append(dict(idx=i, side="BUY", zone=zone, level=al[day], entry=cl, sl=sl, tp=cl + c["RR"] * risk))
                used.add(key)
    balance = c["BAL"]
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
        for k in range(i + 1, min(i + 151, n)):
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
        rm = balance * c["RISK"] / 100
        pnl = rm * c["RR"] if result == "WIN" else -rm
        balance += pnl
        peak = max(peak, balance)
        max_dd = max(max_dd, (peak - balance) / peak * 100)
        last_exit = exit_i
        row = dict(s)
        row.update(result=result, exit_idx=exit_i, pnl=pnl, balance=balance)
        trades.append(row)
    return signals, pd.DataFrame(trades), balance, max_dd


df = load_data("GC=F", cfg["TF"])
if len(df) < 200:
    st.error("Not enough data loaded. Press Refresh data in a minute.")
    st.stop()
signals, tr, balance, max_dd = run_strategy(df, cfg)
n = len(df)


def signal_card(s):
    if s is None:
        return "<div class='sig none'><div class='big'>No signal yet</div></div>"
    cls = "buy" if s["side"] == "BUY" else "sell"
    colr = "green" if s["side"] == "BUY" else "red"
    when = str(df.loc[s["idx"], "PKT"])[:16]
    return ("<div class='sig " + cls + "'><div class='big " + colr + "'>" + s["side"] + " GOLD</div>"
            "<div class='note'>" + s["zone"] + " kill zone | " + when + " Pakistan time</div>"
            "<div class='row'><div><div class='lbl'>Entry</div><div class='num'>" + str(round(s["entry"], 2)) + "</div></div>"
            "<div><div class='lbl'>Stop loss</div><div class='num red'>" + str(round(s["sl"], 2)) + "</div></div>"
            "<div><div class='lbl'>Target</div><div class='num green'>" + str(round(s["tp"], 2)) + "</div></div></div></div>")


def price_chart(show_trades, height):
    fig = go.Figure()
    start = max(0, n - 400)
    view = df.iloc[start:]
    fig.add_trace(go.Candlestick(x=view["PKT"], open=view["Open"], high=view["High"], low=view["Low"],
                                 close=view["Close"], increasing_line_color="#26d07c",
                                 decreasing_line_color="#ff5a5f", name="Gold"))
    if show_trades and len(tr) > 0:
        recent = tr[tr["idx"] >= start].tail(8)
        for _, t in recent.iterrows():
            t0 = df.loc[int(t["idx"]), "PKT"]
            t1 = df.loc[int(t["exit_idx"]), "PKT"]
            fig.add_shape(type="rect", x0=t0, x1=t1, y0=min(t["entry"], t["tp"]), y1=max(t["entry"], t["tp"]),
                          fillcolor="rgba(38,208,124,0.15)", line_width=0)
            fig.add_shape(type="rect", x0=t0, x1=t1, y0=min(t["entry"], t["sl"]), y1=max(t["entry"], t["sl"]),
                          fillcolor="rgba(255,90,95,0.15)", line_width=0)
            fig.add_annotation(x=t0, y=t["entry"], text=t["side"] + " " + t["result"], showarrow=True,
                               arrowhead=2, font=dict(color="#f5c451", size=10))
    fig.update_layout(height=height, xaxis_rangeslider_visible=False, template="plotly_dark",
                      paper_bgcolor="#0b0e14", plot_bgcolor="#0b0e14", margin=dict(l=8, r=8, t=24, b=8))
    return fig


last_sig = signals[-1] if len(signals) > 0 else None
last_price = float(df["Close"].iloc[-1])
last_time = str(df["PKT"].iloc[-1])[:16]

# ---------------- Dashboard ----------------
if page == "Dashboard":
    st.title("Dashboard")
    st.markdown("<div class='note'>Paper trading only. Not financial advice. Data: Yahoo Finance gold futures, last candle " + last_time + " Pakistan time.</div>", unsafe_allow_html=True)
    if len(tr) == 0:
        st.warning("No completed trades found.")
    else:
        total = len(tr)
        wins = int((tr["result"] == "WIN").sum())
        losses = total - wins
        gw = tr.loc[tr["pnl"] > 0, "pnl"].sum()
        gl = -tr.loc[tr["pnl"] < 0, "pnl"].sum()
        pf = round(gw / gl, 2) if gl > 0 else 0
        net = balance - cfg["BAL"]
        c1, c2 = st.columns(2)
        c1.markdown(card("Balance", round(balance, 2), "gold"), unsafe_allow_html=True)
        c2.markdown(card("Net profit", round(net, 2), "green" if net >= 0 else "red"), unsafe_allow_html=True)
        c3, c4 = st.columns(2)
        c3.markdown(card("Win rate", str(round(wins / total * 100, 1)) + "%", "green"), unsafe_allow_html=True)
        c4.markdown(card("Loss rate", str(round(losses / total * 100, 1)) + "%", "red"), unsafe_allow_html=True)
        c5, c6 = st.columns(2)
        c5.markdown(card("Total trades", total), unsafe_allow_html=True)
        c6.markdown(card("Max drawdown", str(round(max_dd, 1)) + "%", "red"), unsafe_allow_html=True)
        c7, c8 = st.columns(2)
        c7.markdown(card("Profit factor", pf), unsafe_allow_html=True)
        c8.markdown(card("Wins / Losses", str(wins) + " / " + str(losses)), unsafe_allow_html=True)
        if total < 100:
            st.markdown("<div class='note'>Only " + str(total) + " trades in the last 60 days. Too few to trust the win rate.</div>", unsafe_allow_html=True)
        st.subheader("Equity curve")
        eq = go.Figure(go.Scatter(x=list(range(len(tr) + 1)), y=[cfg["BAL"]] + list(tr["balance"]),
                                  mode="lines", line=dict(color="#f5c451", width=2)))
        eq.update_layout(height=260, template="plotly_dark", paper_bgcolor="#0b0e14", plot_bgcolor="#0b0e14",
                         margin=dict(l=8, r=8, t=10, b=8))
        st.plotly_chart(eq, use_container_width=True)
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
    st.subheader("Latest signal")
    st.markdown(signal_card(last_sig), unsafe_allow_html=True)

# ---------------- Trading ----------------
elif page == "Trading":
    st.title("Trading")
    st.markdown(card("Gold price (futures)", round(last_price, 2), "gold"), unsafe_allow_html=True)
    st.markdown(signal_card(last_sig), unsafe_allow_html=True)
    st.markdown("<div class='note'>Check the signal time before taking any trade. An old signal is no longer valid. Futures price can differ from your broker XAUUSD by a few dollars.</div>", unsafe_allow_html=True)
    st.plotly_chart(price_chart(True, 520), use_container_width=True)
    st.subheader("Trade history")
    if len(tr) > 0:
        show = tr[["idx", "zone", "side", "entry", "sl", "tp", "result", "pnl", "balance"]].copy()
        show["time"] = [str(df.loc[int(i), "PKT"])[:16] for i in show["idx"]]
        show = show.drop(columns=["idx"]).round(2)
        st.dataframe(show.iloc[::-1], use_container_width=True)

# ---------------- Markets ----------------
elif page == "Markets":
    st.title("Markets")
    mk = load_markets()
    for _, r in mk.iterrows():
        if r["Price"] is None:
            st.markdown(card(r["Market"], "no data"), unsafe_allow_html=True)
        else:
            cls = "green" if r["ChangePercent"] >= 0 else "red"
            val = str(r["Price"]) + "  (" + str(r["ChangePercent"]) + "%)"
            st.markdown(card(r["Market"], val, cls), unsafe_allow_html=True)
    st.markdown("<div class='note'>Daily change versus the previous close. Source: Yahoo Finance.</div>", unsafe_allow_html=True)

# ---------------- Profile ----------------
else:
    st.title("Profile and settings")
    st.markdown("<div class='note'>Changes apply when you press Save. Hours are in Pakistan time.</div>", unsafe_allow_html=True)
    with st.form("settings"):
        bal = st.number_input("Paper balance", 100.0, 1000000.0, float(cfg["BAL"]), 100.0)
        risk = st.slider("Risk per trade (percent)", 0.5, 10.0, float(cfg["RISK"]), 0.5)
        rr = st.slider("Reward to risk (1 to X)", 1.0, 10.0, float(cfg["RR"]), 0.5)
        slb = st.number_input("Stop loss buffer (price units)", 0.0, 5.0, float(cfg["SLB"]), 0.1)
        st.markdown("**Kill zones**")
        a1 = st.number_input("Asian range start hour", 0, 23, int(cfg["AS"]))
        a2 = st.number_input("Asian range end hour", 0, 23, int(cfg["AE"]))
        l1 = st.number_input("London start hour", 0, 23, int(cfg["LS"]))
        l2 = st.number_input("London end hour", 0, 23, int(cfg["LE"]))
        n1 = st.number_input("New York start hour", 0, 23, int(cfg["NS"]))
        n2 = st.number_input("New York end hour", 0, 23, int(cfg["NE"]))
        saved = st.form_submit_button("Save")
    if saved:
        st.session_state.cfg = dict(RR=rr, RISK=risk, SLB=slb, BAL=bal, TF=cfg["TF"],
                                    AS=a1, AE=a2, LS=l1, LE=l2, NS=n1, NE=n2)
        st.success("Saved. Open Dashboard to see the new results.")
    st.markdown("<div class='note'>Never type your broker password in this app. Broker connection comes later on your laptop with the investor password only.</div>", unsafe_allow_html=True)
