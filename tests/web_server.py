"""Local websites for tests."""
import socket
import ssl
import threading
import time
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import trustme


class Page:
    def __init__(self, status=200, body=b"", headers=(), delay=0.0, chunks=None):
        self.status, self.headers = status, list(headers)
        self.body = body.encode() if isinstance(body, str) else body
        self.delay, self.chunks = delay, chunks


def redirect(to, status=301):
    return Page(status, headers=[("Location", to)])


def closed_port():
    """A port that nothing uses on either address of localhost. It is not kept taken: macOS lets a
    connection to a port that is taken but not listening wait for 8 seconds."""
    while True:
        with socket.socket() as four, socket.socket(socket.AF_INET6) as six:
            four.bind(("127.0.0.1", 0))
            port = four.getsockname()[1]
            try:
                six.bind(("::1", port))
            except OSError:
                continue
            return port


class WebServer:
    """One HTTP and one HTTPS server with the same pages. `pages` maps a path, or (scheme, path), to a
    Page; `default` answers everything else."""

    def __init__(self, *names):
        self.pages, self.default, self.seen = {}, Page(404, "not here"), []
        ca = trustme.CA()
        self.client_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ca.configure_trust(self.client_context)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ca.issue_cert(*names).configure_cert(context)
        self.connected = []
        self.ports = {80: self._serve("http", None), 443: self._serve("https", context)}

    def connector(self, address, port):
        """Stands in for the internet: everything lands on the local server."""
        self.connected.append((str(address), port))
        return "127.0.0.1", self.ports[port]

    def _serve(self, scheme, context, host="127.0.0.1", port=0, also=None):
        site = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                scheme = "https" if isinstance(self.connection, ssl.SSLSocket) else "http"
                site.seen.append((scheme, self.headers["Host"], self.path, dict(self.headers)))
                path = self.path.split("?")[0]
                page = site.pages.get((scheme, path)) or site.pages.get(path) or site.default
                time.sleep(page.delay)
                self.send_response_only(page.status)    # no Server header of its own
                for name, value in page.headers:
                    self.send_header(name, value)
                if page.chunks is None:
                    self.send_header("Content-Length", str(len(page.body)))
                else:
                    self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(page.body)
                    for chunk in page.chunks or ():
                        self.wfile.write(chunk)
                        self.wfile.flush()
                        time.sleep(0.05)
                except OSError:
                    pass
                self.close_connection = page.chunks is not None

            def log_message(self, *args):
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            address_family = socket.AF_INET6 if ":" in host else socket.AF_INET

            def finish_request(self, request, client_address):
                if also is not None and request.recv(1, socket.MSG_PEEK) == b"\x16":     # a TLS handshake
                    with also.wrap_socket(request, server_side=True) as secured:
                        return super().finish_request(secured, client_address)
                super().finish_request(request, client_address)

            def handle_error(self, request, client_address):
                pass

        server = Server((host, port), Handler)
        if context is not None:
            server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self._servers = [*getattr(self, "_servers", []), server]
        return server.server_address[1]

    def close(self):
        for server in self._servers:
            server.shutdown()
            server.server_close()


class LabServer(WebServer):
    """An app on the owner's own computer: one server on a port of its own, on one of the two addresses
    of localhost. With `secure` it speaks HTTPS, with a certificate that nobody trusts, and with `both` also
    HTTP on the same port. `old` gives it a protocol version and ciphers from before 2010."""

    def __init__(self, host="127.0.0.1", secure=False, port=None, both=False, old=None):
        self.pages, self.default, self.seen = {}, Page(404, "not here"), []
        context = None
        if secure or both:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            key = trustme.KeyType.RSA if old else trustme.KeyType.ECDSA      # old ciphers need RSA
            trustme.CA().issue_cert("lab.example.com", key_type=key).configure_cert(context)
        if old:
            version, ciphers = old
            context.set_ciphers(ciphers + ":@SECLEVEL=0")
            with warnings.catch_warnings(action="ignore", category=DeprecationWarning):
                context.minimum_version = context.maximum_version = version
        self.port = self._serve("https" if secure else "http", None if both else context, host, port or closed_port(),
                                context if both else None)
