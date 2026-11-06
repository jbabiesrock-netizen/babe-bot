"""Archive the current paper-trading run so the next one starts clean.

Run this ONCE with the bot stopped, e.g. after changing how trades are costed:

    python archive_run.py

It moves trade_history.csv and risk_state.json into archive/run-<timestamp>/.
Nothing is deleted. Any positions that were open at the time are not carried
over. The next start begins with a fresh balance from config.json.
"""

import os
import shutil
import socket
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = ("trade_history.csv", "risk_state.json")
DASHBOARD_PORT = 8050


def dashboard_is_running() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", DASHBOARD_PORT)) == 0


def main() -> int:
    if dashboard_is_running():
        print(f"The dashboard is still running on port {DASHBOARD_PORT}.")
        print("Stop it first (Ctrl+C in its terminal), then run this again.")
        return 1

    present = [name for name in FILES if os.path.exists(os.path.join(HERE, name))]
    if not present:
        print("Nothing to archive. Starting fresh already.")
        return 0

    destination = os.path.join(
        HERE, "archive", "run-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    )
    os.makedirs(destination)
    for name in present:
        shutil.move(os.path.join(HERE, name), os.path.join(destination, name))
        print(f"Archived {name}")

    print(f"Saved to {destination}")
    print("Next start begins a fresh run.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
