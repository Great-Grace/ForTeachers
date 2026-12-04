"""Run: server/.venv/bin/python -m server (the Docker image does the same)."""

import signal
import threading

from server.app import Application, HTTPServer
from server.config import Config
from server.selfcheck import run_checks, startup_lines


def main() -> None:
    app = Application(Config.from_env())
    for line in startup_lines(run_checks(app.config)):
        print(line, flush=True)
    try:
        with HTTPServer(app) as server:
            # `docker stop` (./ft down) stops the server with SIGTERM. Without a handler Python dies at once: running jobs stay
            # "running" until the next start, and drafts that were a moment from being saved are lost. The handler
            # ends the accept loop from another thread (shutdown() would deadlock on the serving thread), after
            # which app.close() lets the job workers finish their current problem and persists it.
            def stop(signum: int, frame: object) -> None:
                print(f"ForTeachers stopping (signal {signum})", flush=True)
                threading.Thread(target=server.shutdown, name="shutdown", daemon=True).start()

            signal.signal(signal.SIGTERM, stop)
            print(f"ForTeachers listening on http://{server.server_address[0]}:{server.server_port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                return
    finally:
        app.close()


if __name__ == "__main__":
    main()
