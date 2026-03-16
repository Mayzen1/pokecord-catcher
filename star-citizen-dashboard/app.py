"""
Star Citizen Commodity Dashboard
================================
Real-time tracking of commodity prices and stock at selected mining locations.
Data source: UEX Corp API 2.0 (https://uexcorp.space/api/documentation/)
"""

import time
import json
import threading
from datetime import datetime, timezone, timedelta

import streamlit as st
import requests
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

API_BASE = "https://api.uexcorp.space/2.0"
REFRESH_INTERVAL_SEC = 600  # 10 minutes
MAX_RETRIES = 3
RETRY_BACKOFF = 2  # seconds, doubles each retry

# Locations we want to track (name -> search term used to find the terminal)
LOCATIONS = {
    "HDMS-Lathan": {
        "search": "HDMS-Lathan",
        "moon": "Arial",
        "planet": "Hurston",
        "lat": 22.0,
        "lon": 78.0,
    },
    "HDMS-Bezdek": {
        "search": "HDMS-Bezdek",
        "moon": "Arial",
        "planet": "Hurston",
        "lat": 24.0,
        "lon": 76.0,
    },
    "ArcCorp Mining Area 045": {
        "search": "ArcCorp Mining Area 045",
        "moon": "Wala",
        "planet": "ArcCorp",
        "lat": 40.0,
        "lon": -120.0,
    },
    "ArcCorp Mining Area 056": {
        "search": "ArcCorp Mining Area 056",
        "moon": "Wala",
        "planet": "ArcCorp",
        "lat": 42.0,
        "lon": -118.0,
    },
}

# Alert thresholds
DEFAULT_STOCK_ALERT = 100   # SCU
DEFAULT_PRICE_ALERT = 4500  # UEC

# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------


def _api_get(endpoint: str, params: dict | None = None) -> dict | None:
    """GET request to UEX API with retry + backoff."""
    url = f"{API_BASE}/{endpoint}"
    wait = RETRY_BACKOFF
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(url, params=params, timeout=15)
            if resp.status_code == 429:
                # Rate-limited – back off
                time.sleep(wait)
                wait *= 2
                continue
            resp.raise_for_status()
            data = resp.json()
            if data.get("status") == "ok":
                return data
            # API returned an error status
            return data
        except requests.RequestException:
            if attempt < MAX_RETRIES - 1:
                time.sleep(wait)
                wait *= 2
            else:
                return None
    return None


@st.cache_data(ttl=3600)
def fetch_terminals() -> list[dict]:
    """Fetch all terminals from UEX (cached 1 h)."""
    data = _api_get("terminals")
    if data and data.get("status") == "ok":
        return data.get("data", [])
    return []


def resolve_terminal_ids(terminals: list[dict]) -> dict[str, int | None]:
    """Map our location names to UEX terminal IDs."""
    mapping: dict[str, int | None] = {}
    for loc_name, loc_info in LOCATIONS.items():
        search = loc_info["search"].lower()
        match = None
        for t in terminals:
            # Match on name, fullname, or displayname containing our search term
            for field in ("name", "fullname", "displayname"):
                val = (t.get(field) or "").lower()
                if search.lower() in val:
                    # Prefer commodity-type terminals
                    if t.get("type") in ("commodity", "commodity_raw"):
                        match = t
                        break
            if match:
                break
        # Fallback: accept any type
        if not match:
            for t in terminals:
                for field in ("name", "fullname", "displayname"):
                    val = (t.get(field) or "").lower()
                    if search.lower() in val:
                        match = t
                        break
                if match:
                    break
        mapping[loc_name] = match["id"] if match else None
    return mapping


def fetch_prices_for_terminal(terminal_id: int) -> list[dict]:
    """Fetch current commodity prices for a given terminal."""
    data = _api_get("commodities_prices", params={"id_terminal": terminal_id})
    if data and data.get("status") == "ok":
        return data.get("data", [])
    return []


def fetch_price_history(terminal_id: int, commodity_id: int) -> list[dict]:
    """Fetch price history for a terminal + commodity pair."""
    data = _api_get(
        "commodities_prices_history",
        params={"id_terminal": terminal_id, "id_commodity": commodity_id},
    )
    if data and data.get("status") == "ok":
        return data.get("data", [])
    return []


# ---------------------------------------------------------------------------
# Discord webhook
# ---------------------------------------------------------------------------


def send_discord_alert(webhook_url: str, message: str) -> bool:
    """Send an alert to a Discord channel via webhook."""
    if not webhook_url:
        return False
    try:
        resp = requests.post(
            webhook_url,
            json={"content": message},
            timeout=10,
        )
        return resp.status_code in (200, 204)
    except requests.RequestException:
        return False


# ---------------------------------------------------------------------------
# Streamlit UI
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="SC Trade Dashboard",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom CSS for Star Citizen feel
st.markdown(
    """
<style>
    .stApp { font-family: 'Share Tech Mono', 'Courier New', monospace; }
    h1, h2, h3 { color: #00d4ff !important; letter-spacing: 2px; }
    .metric-card {
        background: linear-gradient(135deg, #131a2b 0%, #0a0e17 100%);
        border: 1px solid #1a3a5c;
        border-radius: 8px;
        padding: 16px;
        margin: 4px 0;
    }
    .alert-box {
        background: #2a1a1a;
        border: 1px solid #ff4444;
        border-radius: 8px;
        padding: 12px;
        margin: 4px 0;
        color: #ff6666;
    }
    .status-ok { color: #44ff44; }
    .status-warn { color: #ffaa00; }
    .status-error { color: #ff4444; }
    div[data-testid="stMetric"] {
        background: linear-gradient(135deg, #131a2b 0%, #0a0e17 100%);
        border: 1px solid #1a3a5c;
        border-radius: 8px;
        padding: 12px;
    }
</style>
""",
    unsafe_allow_html=True,
)

# ---- Sidebar ----
with st.sidebar:
    st.title("SC TRADE DASHBOARD")
    st.caption("Star Citizen Commodity Tracker")
    st.divider()

    discord_webhook = st.text_input(
        "Discord Webhook URL",
        type="password",
        help="Paste your Discord webhook URL to receive alerts.",
    )
    st.divider()

    stock_threshold = st.number_input(
        "Stock alert threshold (SCU)",
        min_value=0,
        value=DEFAULT_STOCK_ALERT,
        step=10,
    )
    price_threshold = st.number_input(
        "Price alert threshold (UEC)",
        min_value=0,
        value=DEFAULT_PRICE_ALERT,
        step=100,
    )
    st.divider()

    auto_refresh = st.toggle("Auto-refresh (10 min)", value=True)
    manual_refresh = st.button("Refresh Now", use_container_width=True)

    st.divider()
    st.caption("Data: UEX Corp API 2.0")
    st.caption("Not affiliated with CIG or RSI.")

# ---- Session state ----
if "last_refresh" not in st.session_state:
    st.session_state.last_refresh = None
if "alerts" not in st.session_state:
    st.session_state.alerts = []

# ---- Header ----
st.markdown("# STAR CITIZEN — COMMODITY DASHBOARD")

# ---- Data loading ----
should_refresh = manual_refresh or st.session_state.last_refresh is None
if auto_refresh and st.session_state.last_refresh:
    elapsed = (datetime.now(timezone.utc) - st.session_state.last_refresh).total_seconds()
    if elapsed >= REFRESH_INTERVAL_SEC:
        should_refresh = True


@st.cache_data(ttl=REFRESH_INTERVAL_SEC)
def load_all_data() -> tuple[dict, dict, dict]:
    """Load prices for all tracked locations. Returns (prices, terminal_map, errors)."""
    terminals = fetch_terminals()
    terminal_map = resolve_terminal_ids(terminals)
    prices: dict[str, list[dict]] = {}
    errors: dict[str, str] = {}

    for loc_name, tid in terminal_map.items():
        if tid is None:
            errors[loc_name] = "Terminal not found in UEX database"
            continue
        p = fetch_prices_for_terminal(tid)
        if p:
            prices[loc_name] = p
        else:
            errors[loc_name] = "No price data returned"

    return prices, terminal_map, errors


if should_refresh:
    st.cache_data.clear()

with st.spinner("Fetching live data from UEX Corp..."):
    prices_data, terminal_map, api_errors = load_all_data()
    st.session_state.last_refresh = datetime.now(timezone.utc)

# Show last refresh time
col_status, col_time = st.columns([3, 1])
with col_status:
    n_ok = sum(1 for v in terminal_map.values() if v is not None)
    st.markdown(
        f"Tracking **{n_ok}/{len(LOCATIONS)}** locations | "
        f"Last refresh: **{st.session_state.last_refresh.strftime('%H:%M:%S UTC')}**"
    )
with col_time:
    if auto_refresh:
        st.markdown("*Auto-refresh: ON (10 min)*")

# Show API errors if any
if api_errors:
    with st.expander("API Warnings", expanded=False):
        for loc, err in api_errors.items():
            st.warning(f"{loc}: {err}")

# ---------------------------------------------------------------------------
# Build summary table
# ---------------------------------------------------------------------------
st.markdown("## Live Prices & Stock")

rows = []
alerts_triggered = []

for loc_name, commodities in prices_data.items():
    loc_info = LOCATIONS[loc_name]
    for c in commodities:
        commodity_name = c.get("commodity_name", "Unknown")

        # Determine price: prefer sell price (what we'd get), fallback to buy price
        price_sell = c.get("price_sell") or 0
        price_buy = c.get("price_buy") or 0
        price = price_sell if price_sell > 0 else price_buy
        price_type = "Sell" if price_sell > 0 else "Buy"

        # Stock: scu_sell_stock = available to buy from the terminal
        scu_stock = c.get("scu_sell_stock") or c.get("scu_sell") or 0
        scu_buy = c.get("scu_buy") or 0

        row = {
            "Location": loc_name,
            "Moon": loc_info["moon"],
            "Planet": loc_info["planet"],
            "Commodity": commodity_name,
            "Price (UEC/SCU)": round(price, 2),
            "Price Type": price_type,
            "Stock (SCU)": round(scu_stock, 1),
            "Demand (SCU)": round(scu_buy, 1),
            "Terminal ID": terminal_map.get(loc_name),
            "Commodity ID": c.get("id_commodity"),
        }
        rows.append(row)

        # Check alerts
        if scu_stock > 0 and scu_stock < stock_threshold:
            alert_msg = f"LOW STOCK: {loc_name} — {commodity_name}: {scu_stock:.0f} SCU (threshold: {stock_threshold})"
            alerts_triggered.append(alert_msg)
        if price > 0 and price < price_threshold:
            alert_msg = f"LOW PRICE: {loc_name} — {commodity_name}: {price:.2f} UEC (threshold: {price_threshold})"
            alerts_triggered.append(alert_msg)

if rows:
    df = pd.DataFrame(rows)

    # Display filters
    col_f1, col_f2 = st.columns(2)
    with col_f1:
        filter_loc = st.multiselect(
            "Filter by location",
            options=df["Location"].unique(),
            default=df["Location"].unique(),
        )
    with col_f2:
        filter_comm = st.multiselect(
            "Filter by commodity",
            options=df["Commodity"].unique(),
            default=df["Commodity"].unique(),
        )

    df_filtered = df[
        df["Location"].isin(filter_loc) & df["Commodity"].isin(filter_comm)
    ]

    # Display columns (hide internal IDs)
    display_cols = [
        "Location", "Moon", "Planet", "Commodity",
        "Price (UEC/SCU)", "Price Type", "Stock (SCU)", "Demand (SCU)",
    ]
    st.dataframe(
        df_filtered[display_cols],
        use_container_width=True,
        hide_index=True,
        column_config={
            "Price (UEC/SCU)": st.column_config.NumberColumn(format="%.2f UEC"),
            "Stock (SCU)": st.column_config.NumberColumn(format="%.1f SCU"),
            "Demand (SCU)": st.column_config.NumberColumn(format="%.1f SCU"),
        },
    )

    # ---- Metrics row ----
    st.markdown("### Quick Metrics")
    metric_cols = st.columns(len(LOCATIONS))
    for i, loc_name in enumerate(LOCATIONS):
        with metric_cols[i]:
            loc_rows = df_filtered[df_filtered["Location"] == loc_name]
            if not loc_rows.empty:
                avg_price = loc_rows["Price (UEC/SCU)"].mean()
                total_stock = loc_rows["Stock (SCU)"].sum()
                n_commodities = len(loc_rows)
                st.metric(loc_name, f"{avg_price:.0f} UEC avg", f"{total_stock:.0f} SCU total")
                st.caption(f"{n_commodities} commodities")
            else:
                st.metric(loc_name, "N/A", "No data")

    # -----------------------------------------------------------------------
    # Charts: Price & Stock
    # -----------------------------------------------------------------------
    st.markdown("## Price & Stock History (24h)")
    st.caption("Select a location + commodity to view historical data.")

    col_c1, col_c2 = st.columns(2)
    with col_c1:
        chart_loc = st.selectbox("Location", list(prices_data.keys()), key="chart_loc")
    with col_c2:
        loc_commodities = [c.get("commodity_name", "?") for c in prices_data.get(chart_loc, [])]
        chart_comm = st.selectbox("Commodity", loc_commodities, key="chart_comm")

    if chart_loc and chart_comm:
        tid = terminal_map.get(chart_loc)
        # Find commodity id
        cid = None
        for c in prices_data.get(chart_loc, []):
            if c.get("commodity_name") == chart_comm:
                cid = c.get("id_commodity")
                break

        if tid and cid:
            with st.spinner("Loading history..."):
                history = fetch_price_history(tid, cid)

            if history:
                # Parse history into dataframe
                hist_rows = []
                for h in history:
                    ts = h.get("date_added")
                    if ts:
                        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                        hist_rows.append({
                            "Time": dt,
                            "Price Buy": h.get("price_buy") or 0,
                            "Price Sell": h.get("price_sell") or 0,
                            "Stock (SCU)": h.get("scu_sell_stock") or h.get("scu_sell") or 0,
                            "Demand (SCU)": h.get("scu_buy") or 0,
                        })

                if hist_rows:
                    df_hist = pd.DataFrame(hist_rows).sort_values("Time")

                    # Filter to last 24h
                    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
                    df_hist_24h = df_hist[df_hist["Time"] >= cutoff]
                    if df_hist_24h.empty:
                        df_hist_24h = df_hist  # show all if no 24h data
                        st.caption("No data in last 24h — showing all available history.")

                    # Dual-axis chart
                    fig = make_subplots(specs=[[{"secondary_y": True}]])

                    fig.add_trace(
                        go.Scatter(
                            x=df_hist_24h["Time"],
                            y=df_hist_24h["Price Sell"],
                            name="Sell Price",
                            line=dict(color="#00d4ff", width=2),
                        ),
                        secondary_y=False,
                    )
                    fig.add_trace(
                        go.Scatter(
                            x=df_hist_24h["Time"],
                            y=df_hist_24h["Price Buy"],
                            name="Buy Price",
                            line=dict(color="#ff9900", width=2, dash="dot"),
                        ),
                        secondary_y=False,
                    )
                    fig.add_trace(
                        go.Scatter(
                            x=df_hist_24h["Time"],
                            y=df_hist_24h["Stock (SCU)"],
                            name="Stock",
                            line=dict(color="#44ff44", width=2),
                            fill="tozeroy",
                            opacity=0.3,
                        ),
                        secondary_y=True,
                    )

                    fig.update_layout(
                        template="plotly_dark",
                        paper_bgcolor="#0a0e17",
                        plot_bgcolor="#0a0e17",
                        title=f"{chart_comm} @ {chart_loc}",
                        height=400,
                        legend=dict(orientation="h", y=-0.15),
                        margin=dict(l=40, r=40, t=50, b=50),
                    )
                    fig.update_yaxes(title_text="Price (UEC/SCU)", secondary_y=False, gridcolor="#1a3a5c")
                    fig.update_yaxes(title_text="Stock (SCU)", secondary_y=True, gridcolor="#1a3a5c")
                    fig.update_xaxes(gridcolor="#1a3a5c")

                    st.plotly_chart(fig, use_container_width=True)
                else:
                    st.info("No history records found.")
            else:
                st.info("No historical data available for this combination.")
        else:
            st.warning("Cannot resolve terminal/commodity IDs for history lookup.")

    # -----------------------------------------------------------------------
    # Location Map
    # -----------------------------------------------------------------------
    st.markdown("## Location Map")
    st.caption("Simplified relative positions of tracked outposts.")

    map_fig = go.Figure()

    colors = {"Hurston": "#ff9900", "ArcCorp": "#00d4ff"}
    for loc_name, loc_info in LOCATIONS.items():
        planet = loc_info["planet"]
        has_data = loc_name in prices_data
        map_fig.add_trace(
            go.Scatter(
                x=[loc_info["lon"]],
                y=[loc_info["lat"]],
                mode="markers+text",
                marker=dict(
                    size=18 if has_data else 12,
                    color=colors.get(planet, "#ffffff"),
                    symbol="diamond" if has_data else "x",
                    line=dict(width=2, color="#ffffff"),
                ),
                text=[loc_name],
                textposition="top center",
                textfont=dict(color="#c5d0e6", size=11),
                name=f"{planet} / {loc_info['moon']}",
                hovertemplate=(
                    f"<b>{loc_name}</b><br>"
                    f"Moon: {loc_info['moon']}<br>"
                    f"Planet: {planet}<br>"
                    "<extra></extra>"
                ),
            )
        )

    # Add planet labels
    map_fig.add_annotation(x=77, y=27, text="ARIAL (Hurston)", showarrow=False,
                           font=dict(color="#ff9900", size=14))
    map_fig.add_annotation(x=-119, y=45, text="WALA (ArcCorp)", showarrow=False,
                           font=dict(color="#00d4ff", size=14))

    map_fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#0a0e17",
        plot_bgcolor="#0a0e17",
        height=350,
        showlegend=False,
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
        margin=dict(l=20, r=20, t=20, b=20),
    )
    st.plotly_chart(map_fig, use_container_width=True)

else:
    st.warning(
        "No commodity data found for the tracked locations. "
        "This may be due to API issues or the terminals not being in the UEX database."
    )
    st.info("Try clicking **Refresh Now** in the sidebar, or check the API warnings above.")

# ---------------------------------------------------------------------------
# Alerts Section
# ---------------------------------------------------------------------------
st.markdown("## Alerts")

if alerts_triggered:
    for alert in alerts_triggered:
        st.markdown(f'<div class="alert-box">{alert}</div>', unsafe_allow_html=True)

    # Send Discord webhook if configured
    if discord_webhook:
        combined = "**SC TRADE ALERT**\n" + "\n".join(f"- {a}" for a in alerts_triggered)
        if send_discord_alert(discord_webhook, combined):
            st.success("Discord alert sent.")
        else:
            st.error("Failed to send Discord alert. Check your webhook URL.")

    # Browser notification via JS
    notif_text = " | ".join(alerts_triggered[:3])
    st.components.v1.html(
        f"""
        <script>
        if (Notification.permission === "granted") {{
            new Notification("SC Trade Alert", {{ body: "{notif_text[:200]}" }});
        }} else if (Notification.permission !== "denied") {{
            Notification.requestPermission().then(p => {{
                if (p === "granted") {{
                    new Notification("SC Trade Alert", {{ body: "{notif_text[:200]}" }});
                }}
            }});
        }}
        </script>
        """,
        height=0,
    )
else:
    st.markdown("*No alerts at this time. Thresholds can be adjusted in the sidebar.*")

# ---------------------------------------------------------------------------
# Auto-refresh via rerun
# ---------------------------------------------------------------------------
if auto_refresh:
    time.sleep(REFRESH_INTERVAL_SEC)
    st.rerun()
