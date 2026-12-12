"""本地上传收件服务：成功、重复、校验失败、口令。"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from src.research.submission import finalize
from tools.upload_server import Receiver, make_handler
from tests.test_research_receiver import _payload


class UploadServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.receiver = Receiver(Path(self.tmp.name))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.receiver))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/submissions"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _post(self, payload: dict, token: str = "") -> tuple[int, dict]:
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "X-Upload-Token": token},
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def test_accept_and_duplicate(self) -> None:
        payload = _payload("P001")
        status, body = self._post(payload)
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertFalse(body["duplicate"])
        stored = list(Path(self.tmp.name).rglob("*.json"))
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0].read_text(encoding="utf-8").count("submission_id"), 1)
        status, body = self._post(payload)
        self.assertEqual(status, 200)
        self.assertTrue(body["duplicate"])
        self.assertEqual(len(list(Path(self.tmp.name).rglob("*.json"))), 1)
        self.assertTrue((Path(self.tmp.name) / "receipts.csv").exists())

    def test_same_submission_different_content_is_rejected(self) -> None:
        payload = _payload("P003")
        status, _ = self._post(payload)
        self.assertEqual(status, 200)
        changed = json.loads(json.dumps(payload))
        changed["posttest"]["answers"]["concept"] = "完全不同的回答"
        status, body = self._post(changed)
        self.assertEqual(status, 409)
        self.assertTrue(body["conflict"])
        self.assertFalse(body["ok"])

    def test_reject_bad_payload(self) -> None:
        status, body = self._post({"meta": {}})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertEqual(list(Path(self.tmp.name).rglob("*.json")), [])

    def test_token_required(self) -> None:
        receiver = Receiver(Path(self.tmp.name) / "token", token="s3cret")
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(receiver))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/submissions"
        try:
            payload = finalize(_payload("P002"))
            request = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"), method="POST",
                headers={"Content-Type": "application/json"},
            )
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(caught.exception.code, 401)
        finally:
            server.shutdown()
            server.server_close()