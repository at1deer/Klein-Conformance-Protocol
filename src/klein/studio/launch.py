"""Open Klein Studio without a terminal.

The process binds to loopback and opens the local page. It does not accept a
hardware realization and it does not actuate anything.
"""

from __future__ import annotations

import argparse
import webbrowser
from http.server import ThreadingHTTPServer

from klein.studio.server import StudioHandler


def serve(port: int, *, open_browser: bool) -> ThreadingHTTPServer:
    """Start the loopback workspace and optionally open it in a browser."""

    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    if open_browser:
        host, bound = server.server_address[:2]
        webbrowser.open(f"http://{host}:{bound}/")
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="klein-studio-app")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    server = serve(args.port, open_browser=not args.no_browser)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
