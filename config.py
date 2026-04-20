# ─────────────────────────────────────────────────────────────────────────────
# config.py — Shared configuration for the Modbus SCADA Demo
# All three components (server, client, dashboard) import from here so that
# changing a single value propagates everywhere automatically.
# ─────────────────────────────────────────────────────────────────────────────

# ── Modbus TCP connection ─────────────────────────────────────────────────────
MODBUS_HOST = "localhost"
MODBUS_PORT  = 5020          # Use 5020 instead of 502 to avoid needing root
MODBUS_SLAVE_ID = 1          # Unit/slave identifier (1 is conventional default)

# ── Register map ──────────────────────────────────────────────────────────────
# Each entry describes a holding register (FC3):
#   address : zero-based register index
#   scale   : multiply raw integer by this to get engineering value
#   unit    : display unit string
REGISTER_MAP = {
    "temperature": {"address": 0, "scale": 0.1,  "unit": "°C"},
    "pressure":    {"address": 1, "scale": 0.01, "unit": "bar"},
    "pump_status": {"address": 2, "scale": 1,    "unit": ""},
    "valve_status":{"address": 3, "scale": 1,    "unit": ""},
    "flow_rate":   {"address": 4, "scale": 0.1,  "unit": "L/min"},
}

# ── Alert thresholds ──────────────────────────────────────────────────────────
# The dashboard and client flag readings outside these bands.
THRESHOLDS = {
    "temperature": {"low": 15.0, "high": 38.0},
    "pressure":    {"low": 1.5,  "high": 5.0},
    "flow_rate":   {"low": 3.0,  "high": 18.0},
}

# ── CSV data logger ───────────────────────────────────────────────────────────
CSV_LOG_FILE = "data/sensor_log.csv"

# ── Dashboard settings ────────────────────────────────────────────────────────
DASHBOARD_REFRESH_MS   = 1000   # Polling interval in milliseconds
CHART_HISTORY_POINTS   = 60     # How many seconds of history to show in charts
DASHBOARD_PORT         = 8050
