"""Start the service: replay the log in $DATA_DIR, then listen on $PORT."""
from __future__ import annotations

import os

from .server import serve
from .service import Service


def main():
    """Entry point."""
    port = int(os.environ.get("PORT", "8080"))
    data_dir = os.environ.get("DATA_DIR", "/data")
    service = Service(data_dir)          # replays the log before the port opens
    serve(service, port)


if __name__ == "__main__":
    main()
