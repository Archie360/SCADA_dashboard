"""
dashboard.py — Real-Time SCADA HMI Dashboard (Dash / Plotly)
═══════════════════════════════════════════════════════════════════════════════
Connects directly to the running Modbus TCP PLC Simulator and renders a
browser-based SCADA Human Machine Interface (HMI) with:

  ┌─────────────────────────────────────────────────────────┐
  │  HEADER — connection status, timestamp                  │
  │  ALERT BANNER — threshold violation messages            │
  │  METRIC CARDS — Temp | Pressure | Flow | Pump | Valve  │
  │  TREND CHARTS — 60-second rolling plots for each value  │
  └─────────────────────────────────────────────────────────┘

The dashboard polls the Modbus server on every dcc.Interval tick (default 1 s).
In-memory deques hold the last CHART_HISTORY_POINTS readings for trend plots.
No database required.

Usage:
    python dashboard.py
    Then open http://localhost:8050 in your browser.
"""

import collections
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import plotly.graph_objects as go
from dash import Dash, Input, Output, dcc, html
from pymodbus.client import ModbusTcpClient

from config import (
    CHART_HISTORY_POINTS,
    DASHBOARD_PORT,
    DASHBOARD_REFRESH_MS,
    MODBUS_HOST,
    MODBUS_PORT,
    MODBUS_SLAVE_ID,
    REGISTER_MAP,
    THRESHOLDS,
)

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.WARNING,          # Suppress pymodbus INFO spam in dashboard
    format="%(asctime)s  [DASH]  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ── In-memory history (circular buffers, one per measured variable) ────────────
history: Dict[str, collections.deque] = {
    "time":        collections.deque(maxlen=CHART_HISTORY_POINTS),
    "temperature": collections.deque(maxlen=CHART_HISTORY_POINTS),
    "pressure":    collections.deque(maxlen=CHART_HISTORY_POINTS),
    "flow_rate":   collections.deque(maxlen=CHART_HISTORY_POINTS),
}

# ── Design tokens (dark industrial theme) ─────────────────────────────────────
COLORS = {
    "bg_page":  "#0d1117",
    "bg_card":  "#161b22",
    "border":   "#30363d",
    "text":     "#e6edf3",
    "muted":    "#8b949e",
    "blue":     "#58a6ff",   # temperature
    "green":    "#3fb950",   # pressure / pump ON
    "purple":   "#d2a8ff",   # flow rate
    "red":      "#f85149",   # alert / pump OFF
    "orange":   "#f0883e",   # warning
    "yellow":   "#e3b341",   # valve
}

# ─────────────────────────────────────────────────────────────────────────────
# Modbus read helper
# ─────────────────────────────────────────────────────────────────────────────

def read_plc() -> Optional[Dict[str, Any]]:
    """
    Open a short-lived Modbus TCP connection, read 5 registers, decode them.
    Returns a dict of engineering values, or None on any error.

    A new connection is created on each call to keep the dashboard stateless
    and tolerant of the PLC restarting mid-session.
    """
    client = ModbusTcpClient(MODBUS_HOST, port=MODBUS_PORT)
    try:
        if not client.connect():
            return None
        result = client.read_holding_registers(address=0, count=5, slave=MODBUS_SLAVE_ID)
        if result.isError():
            return None
        r = result.registers
        return {
            "temperature":  round(r[0] * 0.1,  1),
            "pressure":     round(r[1] * 0.01, 2),
            "pump_status":  int(r[2]),
            "valve_status": int(r[3]),
            "flow_rate":    round(r[4] * 0.1,  1),
        }
    except Exception as exc:
        log.debug(f"PLC read error: {exc}")
        return None
    finally:
        client.close()


def get_alerts(values: Dict[str, Any]) -> List[str]:
    """Return a list of alert strings for readings outside threshold bands."""
    msgs = []
    for tag, limits in THRESHOLDS.items():
        val  = values.get(tag)
        unit = REGISTER_MAP[tag]["unit"]
        lbl  = tag.replace("_", " ").title()
        if val is None:
            continue
        if val < limits["low"]:
            msgs.append(f"⚠  LOW {lbl}: {val} {unit}  (min {limits['low']} {unit})")
        elif val > limits["high"]:
            msgs.append(f"🚨 HIGH {lbl}: {val} {unit}  (max {limits['high']} {unit})")
    return msgs


# ─────────────────────────────────────────────────────────────────────────────
# Component builders
# ─────────────────────────────────────────────────────────────────────────────

def metric_card(label: str, value: Any, unit: str,
                color: str = COLORS["text"], alert: bool = False) -> html.Div:
    """A single numerical KPI card (temperature, pressure, flow)."""
    display_color = COLORS["red"] if alert else color
    return html.Div(
        style={
            "background":    COLORS["bg_card"],
            "border":        f"1px solid {'#f85149' if alert else COLORS['border']}",
            "borderRadius":  "8px",
            "padding":       "18px 12px",
            "textAlign":     "center",
            "transition":    "border-color 0.3s",
        },
        children=[
            html.Div(label, style={"fontSize": "11px", "color": COLORS["muted"],
                                   "textTransform": "uppercase", "letterSpacing": "1px",
                                   "marginBottom": "10px"}),
            html.Div([
                html.Span(str(value), style={"fontSize": "32px", "fontWeight": "bold",
                                             "color": display_color, "letterSpacing": "-1px"}),
                html.Span(f" {unit}", style={"fontSize": "14px", "color": COLORS["muted"]}),
            ]),
        ],
    )


def status_card(label: str, is_active: bool,
                active_label: str = "ON", inactive_label: str = "OFF") -> html.Div:
    """A binary status card (pump, valve) with a coloured badge."""
    badge_style = {
        "display":      "inline-block",
        "padding":      "5px 18px",
        "borderRadius": "20px",
        "fontSize":     "14px",
        "fontWeight":   "bold",
        "marginTop":    "10px",
        "background":   "#1f4e23" if is_active else "#3d1f1f",
        "color":        COLORS["green"] if is_active else COLORS["red"],
        "border":       f"1px solid {COLORS['green'] if is_active else COLORS['red']}",
    }
    return html.Div(
        style={
            "background":    COLORS["bg_card"],
            "border":        f"1px solid {COLORS['border']}",
            "borderRadius":  "8px",
            "padding":       "18px 12px",
            "textAlign":     "center",
        },
        children=[
            html.Div(label, style={"fontSize": "11px", "color": COLORS["muted"],
                                   "textTransform": "uppercase", "letterSpacing": "1px",
                                   "marginBottom": "6px"}),
            html.Div("●", style={"fontSize": "24px",
                                  "color": COLORS["green"] if is_active else COLORS["red"]}),
            html.Div(active_label if is_active else inactive_label, style=badge_style),
        ],
    )


def trend_chart(times: list, values: list, label: str, unit: str,
                color: str, low_thresh: float, high_thresh: float) -> go.Figure:
    """Build a dark-themed Plotly line chart with threshold reference lines."""
    fig = go.Figure()

    # Main data trace with area fill
    r, g, b = (int(color.lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
    fig.add_trace(go.Scatter(
        x=list(times),
        y=list(values),
        mode="lines",
        name=label,
        line=dict(color=color, width=2.5, shape="spline", smoothing=0.8),
        fill="tozeroy",
        fillcolor=f"rgba({r},{g},{b},0.07)",
    ))

    # Threshold band (shaded danger zone above high_thresh)
    fig.add_hrect(
        y0=high_thresh, y1=high_thresh * 1.5,
        fillcolor="rgba(248,81,73,0.05)",
        line_width=0,
    )
    # Low threshold line
    fig.add_hline(
        y=low_thresh,
        line=dict(color=COLORS["red"], dash="dot", width=1),
        annotation_text=f"Low {low_thresh}",
        annotation_font_color=COLORS["red"],
        annotation_font_size=10,
    )
    # High threshold line
    fig.add_hline(
        y=high_thresh,
        line=dict(color=COLORS["orange"], dash="dot", width=1),
        annotation_text=f"High {high_thresh}",
        annotation_font_color=COLORS["orange"],
        annotation_font_size=10,
    )

    fig.update_layout(
        title=dict(
            text=f"<b>{label}</b>  <span style='color:#8b949e;font-size:12px'>({unit})</span>",
            font=dict(color=COLORS["text"], size=13),
            x=0.02, xanchor="left",
        ),
        paper_bgcolor=COLORS["bg_card"],
        plot_bgcolor=COLORS["bg_page"],
        font=dict(color=COLORS["muted"], family="monospace, sans-serif"),
        margin=dict(l=8, r=8, t=44, b=8),
        xaxis=dict(showgrid=False, showticklabels=False, zeroline=False),
        yaxis=dict(gridcolor="#21262d", gridwidth=1, zeroline=False),
        showlegend=False,
        hovermode="x unified",
    )
    return fig


def empty_chart(message: str = "Waiting for data…") -> go.Figure:
    """Placeholder chart shown before data arrives or when PLC is unreachable."""
    fig = go.Figure()
    fig.update_layout(
        paper_bgcolor=COLORS["bg_card"],
        plot_bgcolor=COLORS["bg_page"],
        margin=dict(l=8, r=8, t=44, b=8),
        annotations=[dict(
            text=message, x=0.5, y=0.5, showarrow=False,
            font=dict(color=COLORS["muted"], size=14),
        )],
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
    )
    return fig


# ─────────────────────────────────────────────────────────────────────────────
# App layout
# ─────────────────────────────────────────────────────────────────────────────

app = Dash(__name__, title="SCADA Dashboard")

# Inject global CSS (no external stylesheet needed)
app.index_string = f"""
<!DOCTYPE html>
<html>
<head>
    {{%metas%}}
    <title>{{%title%}}</title>
    {{%favicon%}}
    {{%css%}}
    <style>
        *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            background-color: {COLORS['bg_page']};
            color: {COLORS['text']};
            font-family: 'Courier New', monospace, sans-serif;
        }}
        .alert-item {{
            background: #2d1f0e;
            border: 1px solid {COLORS['orange']};
            border-radius: 6px;
            padding: 8px 16px;
            margin-bottom: 6px;
            color: {COLORS['orange']};
            font-size: 13px;
            animation: pulse 1.5s ease-in-out infinite;
        }}
        @keyframes pulse {{
            0%, 100% {{ opacity: 1; }}
            50%       {{ opacity: 0.65; }}
        }}
        .js-plotly-plot .plotly .modebar {{
            display: none !important;
        }}
    </style>
</head>
<body>
    {{%app_entry%}}
    <footer>
        {{%config%}}
        {{%scripts%}}
        {{%renderer%}}
    </footer>
</body>
</html>
"""

app.layout = html.Div(
    style={"backgroundColor": COLORS["bg_page"], "minHeight": "100vh"},
    children=[

        # ── Header bar ────────────────────────────────────────────────────────
        html.Div(
            style={
                "backgroundColor": COLORS["bg_card"],
                "padding":         "14px 28px",
                "borderBottom":    f"1px solid {COLORS['border']}",
                "display":         "flex",
                "alignItems":      "center",
                "gap":             "14px",
            },
            children=[
                html.Div("⚙", style={"fontSize": "26px"}),
                html.Div([
                    html.H1(
                        "Industrial SCADA Monitor",
                        style={"fontSize": "18px", "color": COLORS["blue"],
                               "fontWeight": "bold", "letterSpacing": "0.5px"},
                    ),
                    html.Div(
                        f"Modbus TCP  ·  {MODBUS_HOST}:{MODBUS_PORT}  ·  Slave {MODBUS_SLAVE_ID}",
                        style={"fontSize": "11px", "color": COLORS["muted"], "marginTop": "2px"},
                    ),
                ]),
                # Right-aligned status + timestamp
                html.Div(
                    style={"marginLeft": "auto", "textAlign": "right"},
                    children=[
                        html.Div(id="conn-status", style={"fontSize": "13px"}),
                        html.Div(id="last-update",
                                 style={"fontSize": "11px", "color": COLORS["muted"], "marginTop": "2px"}),
                    ],
                ),
            ],
        ),

        # ── Alert banner (hidden when no alerts) ──────────────────────────────
        html.Div(
            id="alert-banner",
            style={"padding": "8px 28px 0 28px"},
        ),

        # ── Main content ──────────────────────────────────────────────────────
        html.Div(
            style={"padding": "20px 28px"},
            children=[

                # Metric cards row
                html.Div(
                    style={
                        "display":             "grid",
                        "gridTemplateColumns": "repeat(5, 1fr)",
                        "gap":                 "14px",
                        "marginBottom":        "20px",
                    },
                    children=[
                        html.Div(id="card-temp"),
                        html.Div(id="card-press"),
                        html.Div(id="card-flow"),
                        html.Div(id="card-pump"),
                        html.Div(id="card-valve"),
                    ],
                ),

                # Trend charts row
                html.Div(
                    style={
                        "display":             "grid",
                        "gridTemplateColumns": "1fr 1fr 1fr",
                        "gap":                 "14px",
                    },
                    children=[
                        dcc.Graph(id="chart-temp",  style={"height": "270px"},
                                  config={"displayModeBar": False}),
                        dcc.Graph(id="chart-press", style={"height": "270px"},
                                  config={"displayModeBar": False}),
                        dcc.Graph(id="chart-flow",  style={"height": "270px"},
                                  config={"displayModeBar": False}),
                    ],
                ),

                # Footer note
                html.Div(
                    f"Polling every {DASHBOARD_REFRESH_MS // 1000}s  ·  "
                    f"Showing last {CHART_HISTORY_POINTS}s of history  ·  "
                    "CSV log → data/sensor_log.csv",
                    style={"marginTop": "16px", "fontSize": "11px",
                           "color": COLORS["muted"], "textAlign": "center"},
                ),
            ],
        ),

        # Interval timer drives all updates
        dcc.Interval(id="tick", interval=DASHBOARD_REFRESH_MS, n_intervals=0),
    ],
)


# ─────────────────────────────────────────────────────────────────────────────
# Main callback — runs on every interval tick
# ─────────────────────────────────────────────────────────────────────────────

@app.callback(
    Output("conn-status",  "children"),
    Output("last-update",  "children"),
    Output("alert-banner", "children"),
    Output("card-temp",    "children"),
    Output("card-press",   "children"),
    Output("card-flow",    "children"),
    Output("card-pump",    "children"),
    Output("card-valve",   "children"),
    Output("chart-temp",   "figure"),
    Output("chart-press",  "figure"),
    Output("chart-flow",   "figure"),
    Input("tick", "n_intervals"),
)
def refresh(_n: int) -> Tuple:
    """Called every DASHBOARD_REFRESH_MS ms. Reads PLC, updates all UI components."""
    now    = datetime.now().strftime("%H:%M:%S")
    values = read_plc()

    # ── No connection ─────────────────────────────────────────────────────────
    if values is None:
        no_data_fig = empty_chart("⚠  No connection to PLC")
        disconnected_card = html.Div(
            "—",
            style={"background": COLORS["bg_card"], "border": f"1px solid {COLORS['border']}",
                   "borderRadius": "8px", "padding": "30px", "textAlign": "center",
                   "color": COLORS["muted"]},
        )
        return (
            html.Span("🔴 Disconnected", style={"color": COLORS["red"]}),
            f"Last attempt: {now}",
            html.Div(
                "Cannot reach PLC Simulator — is plc_simulator.py running?",
                style={"color": COLORS["orange"], "fontSize": "13px", "padding": "6px 0"},
            ),
            *(disconnected_card for _ in range(5)),
            no_data_fig, no_data_fig, no_data_fig,
        )

    # ── Update rolling history ────────────────────────────────────────────────
    history["time"].append(now)
    history["temperature"].append(values["temperature"])
    history["pressure"].append(values["pressure"])
    history["flow_rate"].append(values["flow_rate"])

    # ── Alerts ────────────────────────────────────────────────────────────────
    alerts = get_alerts(values)
    alert_banner = [
        html.Div(msg, className="alert-item") for msg in alerts
    ]

    # ── Per-tag alert flags ───────────────────────────────────────────────────
    def _alert(tag: str) -> bool:
        v = values.get(tag, 0)
        t = THRESHOLDS.get(tag, {})
        return bool(t) and not (t["low"] <= v <= t["high"])

    # ── Build charts ──────────────────────────────────────────────────────────
    t_times = list(history["time"])
    temp_fig = trend_chart(
        t_times, list(history["temperature"]),
        "Temperature", "°C", COLORS["blue"],
        THRESHOLDS["temperature"]["low"], THRESHOLDS["temperature"]["high"],
    )
    pres_fig = trend_chart(
        t_times, list(history["pressure"]),
        "Pressure", "bar", COLORS["green"],
        THRESHOLDS["pressure"]["low"], THRESHOLDS["pressure"]["high"],
    )
    flow_fig = trend_chart(
        t_times, list(history["flow_rate"]),
        "Flow Rate", "L/min", COLORS["purple"],
        THRESHOLDS["flow_rate"]["low"], THRESHOLDS["flow_rate"]["high"],
    )

    return (
        html.Span("🟢 Connected to PLC Simulator", style={"color": COLORS["green"]}),
        f"Last update: {now}",
        alert_banner,
        metric_card("Temperature",  values["temperature"],  "°C",    COLORS["blue"],   _alert("temperature")),
        metric_card("Pressure",     values["pressure"],     "bar",   COLORS["green"],  _alert("pressure")),
        metric_card("Flow Rate",    values["flow_rate"],    "L/min", COLORS["purple"], _alert("flow_rate")),
        status_card("Pump",  bool(values["pump_status"]),  "RUNNING", "STOPPED"),
        status_card("Valve", bool(values["valve_status"]), "OPEN",    "CLOSED"),
        temp_fig, pres_fig, flow_fig,
    )


# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print(f"\n  Dashboard: http://localhost:{DASHBOARD_PORT}\n")
    app.run(debug=False, port=DASHBOARD_PORT)
