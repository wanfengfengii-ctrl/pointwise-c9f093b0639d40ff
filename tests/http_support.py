from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import socket
from threading import Lock, Thread

from lessons.http import make_handler


class Client:
    def __init__(self, port):
        self.port = port

    def request(self, method, path, body=None, *, status=200, error=None, headers=None):
        conn = HTTPConnection('127.0.0.1', self.port, timeout=8)
        request_headers = {'Content-Type': 'application/json'} if body is not None else {}
        if headers:
            request_headers.update(headers)
        encoded = json.dumps(body).encode('utf-8') if body is not None else None
        try:
            conn.request(method, path, encoded, request_headers)
            response = conn.getresponse()
            actual_status = response.status
            payload = json.loads(response.read())
        finally:
            conn.close()
        if actual_status != status or (error is not None and payload.get('error') != error):
            raise AssertionError(
                f'{method} {path} expected HTTP {status} {error or ""}, '
                f'got HTTP {actual_status} {payload!r}'
            )
        return payload


@contextmanager
def serve(data_dir, *, drop_reply=None):
    base = make_handler(data_dir)
    pending = drop_reply
    lock = Lock()

    class TestHandler(base):
        def log_message(self, format, *args):
            pass

        def _respond(self, status, payload):
            nonlocal pending
            with lock:
                drop = (
                    pending is not None and status == 200
                    and self.command == 'POST' and self.path == '/listens/block'
                    and pending == (payload['listen_id'], payload['ordinal'])
                )
                if drop:
                    pending = None
            if drop:
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_WR)
                return
            super()._respond(status, payload)

    with ThreadingHTTPServer(('127.0.0.1', 0), TestHandler) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        worker.start()
        try:
            yield Client(server.server_port)
        finally:
            server.shutdown()
            worker.join()
