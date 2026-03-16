# Star Citizen Commodity Dashboard

Real-time tracking of commodity prices and stock at selected mining locations in Star Citizen.

## Tracked Locations

| Location | Moon | Planet |
|---|---|---|
| HDMS-Lathan | Arial | Hurston |
| HDMS-Bezdek | Arial | Hurston |
| ArcCorp Mining Area 045 | Wala | ArcCorp |
| ArcCorp Mining Area 056 | Wala | ArcCorp |

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Launch the dashboard
streamlit run app.py
```

The dashboard opens at `http://localhost:8501`.

## Features

- **Live prices & stock** — auto-refreshes every 10 minutes
- **Sortable/filterable table** of all commodities at tracked locations
- **Price & stock charts** — 24h history with dual-axis (price + stock)
- **Simplified location map** showing all outposts
- **Alerts** — triggers when stock < 100 SCU or price < 4500 UEC
- **Discord webhooks** — paste your webhook URL in the sidebar
- **Browser notifications** — permission requested automatically
- **Manual refresh** button in the sidebar
- **Dark theme** — Star Citizen inspired color scheme

## Configuration

All settings are available in the sidebar:

- **Discord Webhook URL** — for alert notifications
- **Stock alert threshold** — default 100 SCU
- **Price alert threshold** — default 4500 UEC
- **Auto-refresh toggle** — on by default (10 min interval)

## Data Source

[UEX Corp API 2.0](https://uexcorp.space/api/documentation/) — community-sourced data, no API key required for read access.

## Requirements

- Python 3.10+
- See `requirements.txt` for packages
