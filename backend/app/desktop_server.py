from __future__ import annotations

import argparse
import os
from collections.abc import Sequence

import uvicorn

from backend.app.main import app


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Paper Read Agent desktop backend.")
    parser.add_argument("--host", default=os.environ.get("PAPER_AGENT_BACKEND_HOST", DEFAULT_HOST))
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PAPER_AGENT_BACKEND_PORT", DEFAULT_PORT)),
    )
    parser.add_argument("--log-level", default=os.environ.get("PAPER_AGENT_BACKEND_LOG_LEVEL", "warning"))
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)


if __name__ == "__main__":
    main()
