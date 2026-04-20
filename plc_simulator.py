"""
plc_simulator.py — Modbus TCP Server (simulated PLC)
═══════════════════════════════════════════════════════════════════════════════
Simulates a PLC device exposing 5 holding registers over Modbus TCP.

Register map (all Holding Registers, FC3):
  Reg 0 — Temperature  (raw = °C  × 10,  e.g. 275 → 27.5 °C)
  Reg 1 — Pressure     (raw = bar × 100, e.g. 350 → 3.50 bar)
  Reg 2 — Pump Status  (0 = OFF,  1 = ON)
  Reg 3 — Valve Status (0 = CLOSED, 1 = OPEN)
  Reg 4 — Flow Rate    (raw = L/min × 10, e.g. 125 → 12.5 L/min)

A background thread advances the simulation every second using a combination
of sine/cosine waves and small Gaussian noise to mimic realistic sensor drift.

Usage:
    python plc_simulator.py
"""

import logging
import math
import random
import threading
import time

from pymodbus.datastore import (
    ModbusSequentialDataBlock,
    ModbusServerContext,
    ModbusSlaveContext,
)
from pymodbus.server import StartTcpServer

from config import MODBUS_HOST, MODBUS_PORT, MODBUS_SLAVE_ID

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [PLC]  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Simulation logic
# ─────────────────────────────────────────────────────────────────────────────

def simulate_sensors(context: ModbusServerContext) -> None:
    """
    Background thread that writes new register values every second.

    Physics model:
      • Temperature follows a 60-second sine cycle (base 27 °C, ±14 °C swing).
      • Pressure follows a 40-second cosine cycle (base 3 bar, ±2 bar swing).
      • Pump turns ON when temperature > 32 °C — mimics a cooling pump.
      • Valve OPENS when pressure > 3.8 bar — mimics a pressure-relief valve.
      • Flow rate is proportional to pump state + random turbulence.
    """
    tick = 0
    log.info("Sensor simulation thread started.")

    while True:
        # ── Temperature ───────────────────────────────────────────────────────
        temp_c = (
            27.0
            + 14.0 * math.sin(2 * math.pi * tick / 60)
            + random.gauss(0, 0.3)        # ±0.3 °C sensor noise
        )
        temp_raw = max(0, int(temp_c * 10))

        # ── Pressure ──────────────────────────────────────────────────────────
        pressure_bar = (
            3.0
            + 2.0 * math.cos(2 * math.pi * tick / 40)
            + random.gauss(0, 0.05)       # ±0.05 bar sensor noise
        )
        pressure_raw = max(0, int(pressure_bar * 100))

        # ── Derived digital outputs ───────────────────────────────────────────
        pump_on    = 1 if temp_c > 32.0        else 0
        valve_open = 1 if pressure_bar > 3.8   else 0

        # ── Flow rate (only meaningful when pump is running) ──────────────────
        if pump_on:
            flow_lpm = 10.0 + 4.0 * pump_on + random.gauss(0, 0.4)
        else:
            # Small residual flow even when pump is off (gravity / back-flow)
            flow_lpm = max(0.0, random.gauss(0.8, 0.2))
        flow_raw = int(flow_lpm * 10)

        # ── Write to datastore ────────────────────────────────────────────────
        # context[slave_id].setValues(function_code, start_address, [values])
        # FC = 3 selects the Holding Registers table.
        register_values = [temp_raw, pressure_raw, pump_on, valve_open, flow_raw]
        context[MODBUS_SLAVE_ID].setValues(3, 0, register_values)

        log.info(
            f"Tick {tick:04d} | "
            f"Temp={temp_c:+6.1f}°C  "
            f"Pressure={pressure_bar:5.2f}bar  "
            f"Pump={'ON ' if pump_on  else 'OFF'}  "
            f"Valve={'OPEN  ' if valve_open else 'CLOSED'}  "
            f"Flow={flow_lpm:5.1f}L/min"
        )

        tick += 1
        time.sleep(1)


# ─────────────────────────────────────────────────────────────────────────────
# Server setup & entry point
# ─────────────────────────────────────────────────────────────────────────────

def build_context() -> ModbusServerContext:
    """Create the Modbus datastore with 10 holding registers initialised to 0."""
    store = ModbusSlaveContext(
        # We only need Holding Registers (hr).
        # ModbusSequentialDataBlock(start_address, [initial_values])
        hr=ModbusSequentialDataBlock(0, [0] * 10),
    )
    # single=False allows multiple slave IDs; we use MODBUS_SLAVE_ID.
    return ModbusServerContext(slaves={MODBUS_SLAVE_ID: store}, single=False)


def main() -> None:
    context = build_context()

    # Start the simulation in a daemon thread so it dies with the process.
    sim_thread = threading.Thread(
        target=simulate_sensors, args=(context,), daemon=True, name="SimThread"
    )
    sim_thread.start()

    log.info(f"Starting Modbus TCP Server on {MODBUS_HOST}:{MODBUS_PORT} …")
    log.info("Press Ctrl-C to stop.")

    # StartTcpServer blocks until the process is killed.
    StartTcpServer(context=context, address=(MODBUS_HOST, MODBUS_PORT))


if __name__ == "__main__":
    main()
