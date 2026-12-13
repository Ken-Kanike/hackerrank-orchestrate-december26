"""One server for the API and the web UI.

    python code/serve.py                # http://127.0.0.1:8000, local use: no token needed
    python code/serve.py --host 0.0.0.0 # public: set ADMIN_TOKEN, or writes stay disabled
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402

from app.server.api import create_app  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = p.parse_args()
    # Writes without a token only when the server is reachable from this machine alone.
    local = args.host in ("127.0.0.1", "localhost", "::1")
    print(f"UI: http://{'127.0.0.1' if local else args.host}:{args.port}/")
    uvicorn.run(create_app(local_writes=local), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
