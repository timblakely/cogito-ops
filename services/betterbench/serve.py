import os
import signal
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from betterbench.session import _Handler

home = Path(os.environ.get("BETTERBENCH_HOME", "/data"))
runs_dir = home / "runs"
runs_dir.mkdir(parents=True, exist_ok=True)

port = int(os.environ.get("PORT", "8080"))


class Handler(_Handler):
    runs_dir = runs_dir

    def do_GET(self):
        if urlsplit(self.path).path == "/healthz":
            self._send(200, "ok\n", "text/plain; charset=utf-8")
            return
        super().do_GET()


server = ThreadingHTTPServer(("0.0.0.0", port), Handler)


def stop(_signum, _frame):
    sys.exit(0)


signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)

try:
    server.serve_forever()
finally:
    server.server_close()
