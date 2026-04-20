"""
run_demo.py — Demo Orchestrator
═══════════════════════════════════════════════════════════════════════════════
Launches all three components in the correct order with correct delays:

  1. plc_simulator.py  — Modbus TCP Server (must start first)
  2. scada_client.py   — CSV data logger   (waits for server)
  3. dashboard.py      — Dash HMI          (waits for server)

Each process is started as a subprocess and its stdout/stderr is piped to a
thread that prefixes every line with the component name.

Press Ctrl-C once to gracefully terminate all processes.

Alternative: run each script in its own terminal for cleaner output:
    Terminal 1: python plc_simulator.py
    Terminal 2: python scada_client.py
    Terminal 3: python dashboard.py
"""

import os
import signal
import subprocess
import sys
import threading
import time

# ─────────────────────────────────────────────────────────────────────────────
# Process registry
# ─────────────────────────────────────────────────────────────────────────────
_procs: list[tuple[str, subprocess.Popen]] = []


def log_pipe(label: str, pipe) -> None:
    """Thread target: forward subprocess output lines to stdout with a prefix."""
    prefix_colors = {
        "PLC    ": "\033[36m",   # cyan
        "CLIENT ": "\033[32m",   # green
        "DASH   ": "\033[35m",   # magenta
    }
    color  = prefix_colors.get(label, "")
    reset  = "\033[0m"
    for line in pipe:
        print(f"{color}[{label}]{reset} {line}", end="", flush=True)


def start(script: str, label: str) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-u", script],  # -u = unbuffered stdout
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    _procs.append((label, proc))
    t = threading.Thread(target=log_pipe, args=(label, proc.stdout), daemon=True)
    t.start()
    print(f"\033[32m  ✓ Started {label.strip()} (PID {proc.pid})\033[0m")
    return proc


def shutdown(sig=None, frame=None) -> None:
    print("\n\033[33m  ⏹  Shutting down…\033[0m")
    for label, proc in reversed(_procs):
        proc.terminate()
        print(f"     Stopped {label.strip()}")
    sys.exit(0)


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    signal.signal(signal.SIGINT,  shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    print()
    print("  \033[1m\033[34m╔══════════════════════════════════════════╗\033[0m")
    print("  \033[1m\033[34m║   Modbus SCADA Demo — Starting Up        ║\033[0m")
    print("  \033[1m\033[34m╚══════════════════════════════════════════╝\033[0m")
    print()

    # 1. PLC must come first — the other two need it listening
    start("plc_simulator.py", "PLC    ")
    time.sleep(2.5)     # give pymodbus time to bind the socket

    # 2. CSV logger
    start("scada_client.py", "CLIENT ")
    time.sleep(0.5)

    # 3. Dash dashboard
    start("dashboard.py",    "DASH   ")
    time.sleep(2.0)

    print()
    print("  \033[32m╔══════════════════════════════════════════╗\033[0m")
    print("  \033[32m║  ✅ All components running!              ║\033[0m")
    print("  \033[32m║                                          ║\033[0m")
    print("  \033[32m║  📊 Dashboard:  http://localhost:8050    ║\033[0m")
    print("  \033[32m║  📁 CSV Log:    data/sensor_log.csv      ║\033[0m")
    print("  \033[32m║                                          ║\033[0m")
    print("  \033[32m║  Press Ctrl-C to stop everything         ║\033[0m")
    print("  \033[32m╚══════════════════════════════════════════╝\033[0m")
    print()

    # Monitor — report if any process dies unexpectedly
    try:
        while True:
            for label, proc in _procs:
                if proc.poll() is not None:
                    print(f"\033[31m  ⚠  {label.strip()} exited (code {proc.returncode})\033[0m")
            time.sleep(5)
    except KeyboardInterrupt:
        shutdown()


if __name__ == "__main__":
    main()
