#!/usr/bin/env python3
"""Run The Bouncer in demo/mock mode -- no camera, simulated agents.

Usage:
    BOUNCER_MOCK_MODE=1 python scripts/run_demo.py
    BOUNCER_MOCK_MODE=1 python scripts/run_demo.py --config data/event_configs/ai_meetup.json

The demo starts with the bouncer screen showing the first person in queue.
Press Space to start the simulation, then A/R to admit/reject.
Press Tab to switch to the event dashboard.

Environment variables:
    BOUNCER_MOCK_MODE=1         Required for demo (skip camera, mock scores)
    BOUNCER_EVENT_CONFIG=...    Event config path (default: ai_meetup.json)
    BOUNCER_LOG_LEVEL=INFO      Logging level
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

# Ensure the project root is on the Python path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

# Set mock mode if not already set
os.environ.setdefault("BOUNCER_MOCK_MODE", "1")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run The Bouncer in demo mode"
    )
    parser.add_argument(
        "--config",
        default="",
        help="Path to event config JSON (default: data/event_configs/ai_meetup.json)",
    )
    parser.add_argument(
        "--csv",
        default="",
        help="Path to attendees CSV (default: data/sample_attendees.csv)",
    )
    parser.add_argument(
        "--log-level",
        default=os.getenv("BOUNCER_LOG_LEVEL", "INFO"),
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level",
    )
    args = parser.parse_args()

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(name)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    # Suppress noisy loggers
    logging.getLogger("textual").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)

    logger = logging.getLogger("bouncer.demo")
    logger.info("Starting The Bouncer in demo mode")
    logger.info("Mock mode: %s", os.getenv("BOUNCER_MOCK_MODE", "0"))

    from src.ui.app import BouncerApp

    config_path = args.config
    csv_path = args.csv

    app = BouncerApp(
        config_path=config_path,
        csv_path=csv_path,
        mock_mode=True,
    )
    app.run()


if __name__ == "__main__":
    main()
