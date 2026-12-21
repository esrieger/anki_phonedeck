import base64
import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from anki_phonedeck.server import make_server


class FakeAnki(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeAnki.calls.append(req)
        if req["action"] == "retrieveMediaFile":
            name = req["params"]["filename"]
            result = base64.b64encode(b"PNGDATA").decode() if name == "cat.png" else False
        else:
            result = 6
        body = json.dumps({"result": result, "error": None}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(httpd):
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def request(httpd, path, data=None, headers=None, method=None):
    url = f"http://127.0.0.1:{httpd.server_address[1]}{path}"
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req) as rsp:
            return rsp.status, rsp.read(), rsp.headers
    except urllib.error.HTTPError as err:
        return err.code, err.read(), err.headers


def post_api(httpd, payload, headers=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    return request(httpd, "/api", json.dumps(payload).encode(), h)


class ServerTest(unittest.TestCase):
    def setUp(self):
        FakeAnki.calls.clear()
        self.anki = serve(HTTPServer(("127.0.0.1", 0), FakeAnki))
        url = f"http://127.0.0.1:{self.anki.server_address[1]}"
        self.srv = serve(make_server("127.0.0.1", 0, url))

    def tearDown(self):
        for s in (self.srv, self.anki):
            s.shutdown()
            s.server_close()

    def test_static_index(self):
        status, body, _ = request(self.srv, "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Anki Phonedeck", body)

    def test_no_path_traversal(self):
        status, _, _ = request(self.srv, "/%2e%2e/server.py")
        self.assertEqual(status, 404)

    def test_allowed_action_is_proxied(self):
        status, body, _ = post_api(self.srv, {"action": "guiCurrentCard"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["result"], 6)
        self.assertEqual(FakeAnki.calls[-1]["action"], "guiCurrentCard")

    def test_disallowed_action_is_blocked(self):
        status, _, _ = post_api(self.srv, {"action": "deleteDecks", "params": {}})
        self.assertEqual(status, 403)
        self.assertEqual(FakeAnki.calls, [])

    def test_requires_json_content_type(self):
        status, _, _ = request(
            self.srv, "/api", b"action=version", {"Content-Type": "application/x-www-form-urlencoded"}
        )
        self.assertEqual(status, 415)

    def test_media(self):
        status, body, hdrs = request(self.srv, "/media/cat.png")
        self.assertEqual((status, body, hdrs["Content-Type"]), (200, b"PNGDATA", "image/png"))
        self.assertEqual(request(self.srv, "/media/missing.png")[0], 404)
        self.assertEqual(request(self.srv, "/media/..%2Fsecret")[0], 400)

    def test_anki_down_gives_502(self):
        self.anki.shutdown()
        self.anki.server_close()
        status, body, _ = post_api(self.srv, {"action": "version"})
        self.assertEqual(status, 502)
        self.assertIn("Anki", json.loads(body)["error"])
        self.anki = self.srv  # so tearDown can still close both


class PasswordTest(unittest.TestCase):
    def test_password(self):
        srv = serve(make_server("127.0.0.1", 0, "http://127.0.0.1:1", password="s3cret"))
        try:
            status, _, hdrs = request(srv, "/")
            self.assertEqual(status, 401)
            self.assertIn("Basic", hdrs["WWW-Authenticate"])
            bad = "Basic " + base64.b64encode(b"u:wrong").decode()
            self.assertEqual(request(srv, "/", headers={"Authorization": bad})[0], 401)
            good = "Basic " + base64.b64encode(b"u:s3cret").decode()
            self.assertEqual(request(srv, "/", headers={"Authorization": good})[0], 200)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
