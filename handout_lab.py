import argparse
from contextlib import contextmanager
from http.client import RemoteDisconnected
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from lessons.http import make_handler
from tests.http_support import Client


def ready_handler(base):
    class ReadyHandler(base):
        def do_GET(self):
            if self.path == "/health":
                self._respond(200, {"status": "ready"})
            else:
                super().do_GET()

    return ReadyHandler


@contextmanager
def station(data_dir, *, factory=make_handler, drop_reply=None):
    """Serve one isolated data directory and optionally drop its first matching 200."""
    lock = Lock()
    pending = drop_reply

    class Handler(ready_handler(factory(data_dir))):
        def log_message(self, format, *args):
            pass

        def _respond(self, status, payload):
            nonlocal pending
            with lock:
                drop = status == 200 and pending == (self.command, self.path)
                if drop:
                    pending = None
            if drop:
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_WR)
                return
            super()._respond(status, payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            yield Client(server.server_port)
        finally:
            server.shutdown()
            worker.join()


def prepare_drafts(client):
    client.request("POST", "/lessons", {"lesson_id": "K", "name": "配音换发练习"})
    take = client.request("POST", "/takes", {
        "lesson_id": "K", "source_id": "C", "sample_rate": 8000,
        "samples": [100, 101, 102, 103],
    })
    drafts = {}
    for release_id, start in (("R1", 1), ("R2", 2)):
        drafts[release_id] = client.request("POST", "/drafts", {
            "lesson_id": "K",
            "excerpts": [{"take_id": take["take_id"], "start": start, "end": start + 1}],
        })["draft_id"]
    return drafts


def check_fixture():
    with TemporaryDirectory() as directory:
        classroom = Path(directory) / "classroom"
        branch = Path(directory) / "branch"
        with station(classroom, drop_reply=("POST", "/releases")) as client:
            drafts = prepare_drafts(client)
            first = {"release_id": "R1", "draft_id": drafts["R1"]}
            try:
                client.request("POST", "/releases", first)
            except RemoteDisconnected:
                pass
            else:
                raise AssertionError("the selected response was not dropped")
            old = client.request("GET", "/releases/R1")
            if client.request("POST", "/releases", first) != old:
                raise AssertionError("retry changed the signed receipt")
            client.request("POST", "/releases", {"release_id": "R2", "draft_id": drafts["R2"]})
        with station(branch) as client:
            client.request("GET", "/health")
            client.request("GET", "/releases/R1", status=404, error="no_release")
        with station(classroom) as client:
            found = {rid: client.request("GET", f"/releases/{rid}") for rid in drafts}
            if found["R1"] != old:
                raise AssertionError("reopening changed the signed receipt")
            listed = [item["release_id"] for item in client.request("GET", "/lessons/K")["handouts"]]
    samples = {rid: receipt["samples"] for rid, receipt in found.items()}
    if samples != {"R1": [101], "R2": [102]} or listed != ["R1", "R2"]:
        raise AssertionError(f"unexpected classroom releases: {samples!r}, {listed!r}")
    print(json.dumps({"samples": samples, "listed": listed}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="Classroom service and fixture")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("check")
    start = actions.add_parser("start")
    start.add_argument("--data-dir", type=Path, required=True)
    start.add_argument("--host", choices=("127.0.0.1",), required=True)
    start.add_argument("--port", type=int, required=True)
    options = parser.parse_args()
    if options.action == "check":
        check_fixture()
        return
    handler = ready_handler(make_handler(options.data_dir))
    with ThreadingHTTPServer((options.host, options.port), handler) as server:
        print(f"http://{options.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
