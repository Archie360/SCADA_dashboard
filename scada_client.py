"""
scada_client.py — Modbus TCP Client + CSV Data Logger
═══════════════════════════════════════════════════════════════════════════════
Connects to the PLC Simulator (plc_simulator.py) and:
  1. Polls all 5 holding registers every second.
  2. Decodes raw integer values into engineering units using config.REGISTER_MAP.
  3. Checks values against config.THRESHOLDS and logs any violations to stdout.
  4. Appends every reading to a CSV file for historical analysis.

This is the "SCADA polling engine" layer — the equivalent of what a real SCADA
master station does when scanning field devices.

Usage:
    python scada_client.py
    python scada_client.py --host 192.168.1.50 --port 502   # remote PLC
"""

import argparse
import csv
import logging
import os
import time
from datetime import datetime
from typing import Dict, List, Optional

from pymodbus.client import ModbusTcpClient
from pymodbus.exceptions import ModbusException

from config import (
    CSV_LOG_FILE,
    MODBUS_HOST,
    MODBUS_PORT,
    MODBUS_SLAVE_ID,
    REGISTER_MAP,
    THRESHOLDS,
)

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [SCADA]  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def decode_registers(raw: List[int]) -> Dict[str, float]:
    """
    Convert a list of raw register integers into a dict of engineering values.

    Each register's scale factor is defined in config.REGISTER_MAP so that
    this function never needs to be updated when the register layout changes.
    """
    return {
        name: round(raw[cfg["address"]] * cfg["scale"], 2)
        for name, cfg in REGISTER_MAP.items()
    }


def check_thresholds(values: Dict[str, float]) -> List[str]:
    """
    Return a list of human-readable alert strings for any out-of-range readings.
    Returns an empty list when everything is within limits.
    """
    alerts = []
    for tag, limits in THRESHOLDS.items():
        val = values.get(tag)
        if val is None:
            continue
        unit = REGISTER_MAP[tag]["unit"]
        label = tag.replace("_", " ").title()
        if val < limits["low"]:
            alerts.append(
                f"⚠  LOW  {label}: {val}{unit} "
                f"(threshold: ≥ {limits['low']}{unit})"
            )
        elif val > limits["high"]:
            alerts.append(
                f"🚨 HIGH {label}: {val}{unit} "
                f"(threshold: ≤ {limits['high']}{unit})"
            )
    return alerts


# ─────────────────────────────────────────────────────────────────────────────
# CSV logger
# ─────────────────────────────────────────────────────────────────────────────

CSV_HEADERS = [
    "timestamp",
    "temperature_c",
    "pressure_bar",
    "pump_status",
    "valve_status",
    "flow_rate_lpm",
    "alerts",
]


def setup_csv(filepath: str) -> None:
    """Create the CSV file and write the header row if the file is new."""
    os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
    if not os.path.exists(filepath):
        with open(filepath, "w", newline="") as fh:
            csv.writer(fh).writerow(CSV_HEADERS)
        log.info(f"Created CSV log: {filepath}")
    else:
        log.info(f"Appending to existing CSV log: {filepath}")


def write_csv_row(filepath: str, timestamp: str, values: Dict[str, float], alerts: List[str]) -> None:
    """Append one timestamped reading to the CSV file."""
    with open(filepath, "a", newline="") as fh:
        csv.writer(fh).writerow([
            timestamp,
            values["temperature"],
            values["pressure"],
            int(values["pump_status"]),
            int(values["valve_status"]),
            values["flow_rate"],
            "; ".join(alerts) if alerts else "OK",
        ])


# ─────────────────────────────────────────────────────────────────────────────
# Main polling loop
# ─────────────────────────────────────────────────────────────────────────────

def connect_with_retry(host: str, port: int, retry_interval: float = 2.0) -> ModbusTcpClient:
    """Block until a successful TCP connection to the PLC is established."""
    client = ModbusTcpClient(host, port=port)
    log.info(f"Connecting to PLC at {host}:{port} …")
    while not client.connect():
        log.warning(f"Connection refused — PLC not ready. Retrying in {retry_interval}s …")
        time.sleep(retry_interval)
    log.info("Connected to PLC.")
    return client


def poll_loop(client: ModbusTcpClient, csv_path: str) -> None:
    """
    Main acquisition loop.
    Reads registers every second, checks thresholds, and logs to CSV + stdout.
    Reconnects automatically on transient communication errors.
    """
    row_count = 0
    log.info("Acquisition loop started. Press Ctrl-C to stop.\n")

    while True:
        try:
            result = client.read_holding_registers(
                address=0, count=5, slave=MODBUS_SLAVE_ID
            )
        except ModbusException as exc:
            log.error(f"Modbus exception: {exc} — attempting reconnect …")
            client.close()
            time.sleep(2)
            client.connect()
            continue

        if result.isError():
            log.error(f"Error response from PLC: {result}")
            time.sleep(1)
            continue

        values    = decode_registers(result.registers)
        alerts    = check_thresholds(values)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        write_csv_row(csv_path, timestamp, values, alerts)
        row_count += 1

        # ── Console output ────────────────────────────────────────────────────
        pump_label  = "ON " if values["pump_status"]  else "OFF"
        valve_label = "OPEN  " if values["valve_status"] else "CLOSED"

        log.info(
            f"#{row_count:05d} | "
            f"Temp={values['temperature']:+6.1f}°C  "
            f"Press={values['pressure']:5.2f}bar  "
            f"Pump={pump_label}  "
            f"Valve={valve_label}  "
            f"Flow={values['flow_rate']:5.1f}L/min"
            + (f"  ← {alerts[0]}" if alerts else "")
        )

        if len(alerts) > 1:
            for extra in alerts[1:]:
                log.warning(f"         {extra}")

        time.sleep(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="SCADA Modbus Client & CSV Logger")
    parser.add_argument("--host", default=MODBUS_HOST, help="PLC hostname or IP")
    parser.add_argument("--port", default=MODBUS_PORT, type=int, help="Modbus TCP port")
    parser.add_argument("--csv",  default=CSV_LOG_FILE, help="Output CSV file path")
    args = parser.parse_args()

    setup_csv(args.csv)
    client = connect_with_retry(args.host, args.port)

    try:
        poll_loop(client, args.csv)
    except KeyboardInterrupt:
        log.info("Shutdown requested by user.")
    finally:
        client.close()
        log.info("Modbus client closed.")


if __name__ == "__main__":
    main()
