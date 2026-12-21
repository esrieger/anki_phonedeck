"""Small web server that lets a phone browser review Anki cards.

The server serves the web UI and forwards a fixed set of actions to
AnkiConnect (running next to Anki), so AnkiConnect itself never has to be
exposed to the network. Standard library only.
"""

import argparse
import base64
import binascii
import hmac
import json
import mimetypes
import os
import socket
import sys
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ANKI_API_VERSION = 6
STATIC_DIR = Path(__file__).parent / "static"

# Only these AnkiConnect actions can be called through /api.
ALLOWED_ACTIONS = frozenset(
    {
        "version",
        "deckNamesAndIds",
        "getDeckStats",
        "guiDeckReview",
        "guiCurrentCard",
        "guiShowAnswer",
        "guiAnswerCard",
        "guiUndo",
    }
)

MAX_BODY = 64 * 1024


class AnkiError(Exception):
    """AnkiConnect could not be reached or returned an error."""


def anki_call(anki_url, action, params=None, timeout=10):
    payload = {"action": action, "version": ANKI_API_VERSION}
    if params:
        payload["params"] = params
    req = urllib.request.Request(
        anki_url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as rsp:
            body = json.loads(rsp.read())
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise AnkiError(
            f"Cannot reach AnkiConnect at {anki_url}. Is Anki running? ({exc})"
        ) from exc
    if not isinstance(body, dict):
        raise AnkiError("Unexpected response from AnkiConnect")
    return body


class Handler(BaseHTTPRequestHandler):
    server_version = "AnkiPhonedeck"

    # Set on the server instance by make_server().
    @property
    def anki_url(self):
        return self.server.anki_url

    def log_message(self, fmt, *args):
        if self.server.verbose:
            super().log_message(fmt, *args)

    # -- helpers ---------------------------------------------------------

    def _send(self, status, body=b"", ctype="text/plain; charset=utf-8", headers=()):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, obj):
        self._send(
            status,
            json.dumps(obj).encode(),
            "application/json",
            [("Cache-Control", "no-store")],
        )

    def _authorized(self):
        password = self.server.password
        if not password:
            return True
        header = self.headers.get("Authorization", "")
        if header.startswith("Basic "):
            try:
                _, _, supplied = base64.b64decode(header[6:]).decode().partition(":")
            except (binascii.Error, UnicodeDecodeError):
                supplied = ""
            if hmac.compare_digest(supplied.encode(), password.encode()):
                return True
        self._send(
            HTTPStatus.UNAUTHORIZED,
            b"Password required",
            headers=[("WWW-Authenticate", 'Basic realm="Anki Phonedeck"')],
        )
        return False

    # -- routes ----------------------------------------------------------

    def do_GET(self):
        if not self._authorized():
            return
        path = unquote(urlsplit(self.path).path)
        if path.startswith("/media/"):
            self._media(path[len("/media/"):])
        else:
            self._static(path)

    do_HEAD = do_GET

    def do_POST(self):
        if not self._authorized():
            return
        if urlsplit(self.path).path != "/api":
            return self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
        # Requiring JSON blocks cross-site form posts (they can't set this type).
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Use application/json"})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= MAX_BODY:
                raise ValueError
            request = json.loads(self.rfile.read(length))
            action = request["action"]
            params = request.get("params")
        except (ValueError, KeyError, TypeError):
            return self._json(HTTPStatus.BAD_REQUEST, {"error": "Malformed request"})
        if action not in ALLOWED_ACTIONS:
            return self._json(HTTPStatus.FORBIDDEN, {"error": f"Action not allowed: {action}"})
        try:
            body = anki_call(self.anki_url, action, params if isinstance(params, dict) else None)
        except AnkiError as exc:
            return self._json(HTTPStatus.BAD_GATEWAY, {"error": str(exc), "unreachable": True})
        self._json(HTTPStatus.OK, body)

    def _media(self, name):
        if not name or "/" in name or "\\" in name or name.startswith("."):
            return self._send(HTTPStatus.BAD_REQUEST, b"Bad file name")
        try:
            body = anki_call(self.anki_url, "retrieveMediaFile", {"filename": name})
        except AnkiError as exc:
            return self._send(HTTPStatus.BAD_GATEWAY, str(exc).encode())
        data = body.get("result")
        if not data:  # AnkiConnect returns false for a missing file
            return self._send(HTTPStatus.NOT_FOUND, b"No such media file")
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        # Never let a media file render as a page on our origin.
        if ctype in ("text/html", "image/svg+xml", "application/xhtml+xml"):
            headers = [("Content-Security-Policy", "sandbox")]
        else:
            headers = []
        headers.append(("Cache-Control", "private, max-age=3600"))
        self._send(HTTPStatus.OK, base64.b64decode(data), ctype, headers)

    def _static(self, path):
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        if STATIC_DIR.resolve() not in target.parents or not target.is_file():
            return self._send(HTTPStatus.NOT_FOUND, b"Not found")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix == ".webmanifest":
            ctype = "application/manifest+json"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(HTTPStatus.OK, target.read_bytes(), ctype, [("Cache-Control", "no-cache")])


def make_server(host, port, anki_url, password=None, verbose=False):
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.anki_url = anki_url
    httpd.password = password
    httpd.verbose = verbose
    return httpd


def lan_ip():
    """Best-effort local IP, only used for the startup message."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packets are sent
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="anki-phonedeck",
        description="Review Anki decks from a phone browser (needs Anki + AnkiConnect).",
    )
    parser.add_argument("--host", default="0.0.0.0", help="address to bind (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="port to listen on (default: 8000)")
    parser.add_argument(
        "--anki-url",
        default="http://127.0.0.1:8765",
        help="AnkiConnect URL (default: http://127.0.0.1:8765)",
    )
    parser.add_argument(
        "--password",
        default=os.environ.get("ANKI_PHONEDECK_PASSWORD"),
        help="require this password (any username); or set ANKI_PHONEDECK_PASSWORD",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log every request")
    args = parser.parse_args(argv)

    try:
        httpd = make_server(args.host, args.port, args.anki_url, args.password, args.verbose)
    except OSError as exc:
        sys.exit(f"Cannot listen on {args.host}:{args.port}: {exc}")

    shown = lan_ip() if args.host in ("0.0.0.0", "") else args.host
    print(f"Anki Phonedeck running at http://{shown}:{args.port}/")
    if not args.password and args.host not in ("127.0.0.1", "localhost", "::1"):
        print("Note: anyone who can reach this address can review your cards. "
              "Use --password or a VPN/firewall.")
    try:
        anki_call(args.anki_url, "version", timeout=3)
    except AnkiError as exc:
        print(f"Warning: {exc}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
