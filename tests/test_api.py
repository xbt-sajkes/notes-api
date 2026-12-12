"""Тести: піднімають сервер на випадковому порту з тимчасовими файлами.
Запуск: python3 -m unittest discover tests
НБУ підміняється фейковою функцією, щоб тести не залежали від інтернету."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
TMP = tempfile.mkdtemp()
os.environ["KEYS_FILE"] = os.path.join(TMP, "keys.json")
os.environ["NOTES_FILE"] = os.path.join(TMP, "notes.json")

import app  # noqa: E402
import auth  # noqa: E402
import nbu  # noqa: E402

FAKE_RATES = {
    "USD": {"code": "USD", "name": "Долар США", "rate": 40.0, "date": "12.12.2026"},
    "EUR": {"code": "EUR", "name": "Євро", "rate": 50.0, "date": "12.12.2026"},
}


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = auth.create_key("test")
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        nbu._cache.update(rates=None, fetched_at=0.0, last_error=None)
        nbu._fetch = lambda: dict(FAKE_RATES)

    def call(self, method, path, body=None, key="default"):
        key = self.key if key == "default" else key
        headers = {"Content-Type": "application/json"}
        if key:
            headers["X-API-Key"] = key
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_service_endpoints_are_public(self):
        for path in ("/", "/version", "/health"):
            status, _ = self.call("GET", path, key=None)
            self.assertEqual(status, 200, path)
        _, v = self.call("GET", "/version", key=None)
        self.assertEqual(v["version"], app.APP_VERSION)
        self.assertIn("git_commit", v)

    def test_at_least_10_main_endpoints(self):
        _, data = self.call("GET", "/", key=None)
        main = [e for e in data["endpoints"] if not e["public"]]
        self.assertGreaterEqual(len(main), 10)

    def test_401_without_or_with_wrong_key(self):
        self.assertEqual(self.call("GET", "/notes", key=None)[0], 401)
        self.assertEqual(self.call("GET", "/notes", key="wrong")[0], 401)
        self.assertEqual(self.call("POST", "/notes", {"text": "x"}, key=None)[0], 401)

    def test_notes_crud(self):
        s, n = self.call("POST", "/notes", {"text": "Купити хліб", "tag": "дім"})
        self.assertEqual(s, 201)
        nid = n["id"]
        self.assertEqual(self.call("GET", f"/notes/{nid}")[1]["text"], "Купити хліб")
        s, n = self.call("PUT", f"/notes/{nid}", {"text": "Купити молоко"})
        self.assertEqual((s, n["text"], n["tag"]), (200, "Купити молоко", "дім"))
        self.assertTrue(self.call("POST", f"/notes/{nid}/pin")[1]["pinned"])
        self.assertFalse(self.call("DELETE", f"/notes/{nid}/pin")[1]["pinned"])
        self.assertEqual(self.call("GET", "/notes?q=" + urllib.parse.quote("молоко"))[1]["count"], 1)
        self.assertEqual(self.call("DELETE", f"/notes/{nid}")[0], 200)
        self.assertEqual(self.call("GET", f"/notes/{nid}")[0], 404)

    def test_validation(self):
        self.assertEqual(self.call("POST", "/notes", {"text": ""})[0], 400)
        self.assertEqual(self.call("GET", "/notes/abc")[0], 400)
        self.assertEqual(self.call("GET", "/nothing")[0], 404)
        self.assertEqual(self.call("PUT", "/notes")[0], 405)

    def test_rates_and_convert(self):
        s, r = self.call("GET", "/rates/usd")
        self.assertEqual((s, r["rate"]), (200, 40.0))
        s, c = self.call("GET", "/convert?from=USD&to=EUR&amount=100")
        self.assertEqual(c["result"], 80.0)
        self.assertEqual(self.call("GET", "/rates/XXX")[0], 404)
        s, n = self.call("POST", "/notes/from-rate", {"code": "EUR"})
        self.assertEqual(s, 201)
        self.assertIn("50.0", n["text"])

    def test_nbu_down_without_cache_gives_503(self):
        def boom():
            raise OSError("network is unreachable")
        nbu._fetch = boom
        self.assertEqual(self.call("GET", "/rates")[0], 503)

    def test_nbu_down_with_cache_gives_stale(self):
        self.call("GET", "/rates")                 # наповнили кеш
        nbu._cache["fetched_at"] = 0.0             # кеш "застарів"

        def boom():
            raise TimeoutError("timed out")
        nbu._fetch = boom
        s, r = self.call("GET", "/rates")
        self.assertEqual(s, 200)
        self.assertTrue(r["meta"]["stale"])


if __name__ == "__main__":
    unittest.main()
