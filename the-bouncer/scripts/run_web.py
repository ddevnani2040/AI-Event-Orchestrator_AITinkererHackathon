#!/usr/bin/env python3
"""Launch The Bouncer web UI on localhost:8000.

By default, runs with REAL Claude agents (Haiku-only, ~$10-12 per event).
Use --mock to run with algorithmic simulation (no API calls).
"""

import argparse
import os
import sys
import webbrowser
from pathlib import Path

# Ensure project root is on sys.path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

# Load .env file if present
env_file = project_root / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description="The Bouncer — Web UI")
    parser.add_argument(
        "--mock", action="store_true",
        help="Run in mock mode (no API calls, algorithmic simulation)",
    )
    parser.add_argument("--port", type=int, default=int(os.environ.get("BOUNCER_PORT", "8000")))
    parser.add_argument("--host", default=os.environ.get("BOUNCER_HOST", "127.0.0.1"))
    args = parser.parse_args()

    # Set mock mode based on flag (default: real agents)
    if args.mock:
        os.environ["BOUNCER_MOCK_MODE"] = "1"
    else:
        os.environ.setdefault("BOUNCER_MOCK_MODE", "0")

    # Verify API key in real mode
    mock_mode = os.environ.get("BOUNCER_MOCK_MODE") == "1"
    if not mock_mode and not os.environ.get("ANTHROPIC_API_KEY"):
        print("\n  ERROR: ANTHROPIC_API_KEY not set.")
        print("  Set it in .env or environment, or use --mock for testing.\n")
        sys.exit(1)

    mode_label = "MOCK (algorithmic)" if mock_mode else "REAL (Claude Haiku agents)"
    print(f"\n  THE BOUNCER — Web UI")
    print(f"  Mode: {mode_label}")
    print(f"  http://{args.host}:{args.port}\n")

    if not mock_mode:
        print("  Estimated cost: ~$10-12 for full 140-attendee event")
        print(f"  API Key: ...{os.environ.get('ANTHROPIC_API_KEY', '')[-4:]}\n")

    webbrowser.open(f"http://{args.host}:{args.port}")

    uvicorn.run(
        "src.web.server:app",
        host=args.host,
        port=args.port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
