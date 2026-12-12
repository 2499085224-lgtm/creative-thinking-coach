"""研究者本地收件服务（可选，默认不启动）。

在研究者的电脑上运行：
    python tools/upload_server.py --port 8765
学生端配置（或启动学生端时设置）：
    CT_UPLOAD_URL=http://<研究者电脑局域网 IP>:8765/submissions
手机与电脑必须在同一 Wi-Fi；不需要云数据库。

服务只接受通过数据自检的 JSON，单份上限 2 MB，按"研究/参与码/提交号"落盘，
重复提交不会覆盖旧文件（文件名带时间戳），并记录回执与日志。
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import threading
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.research.submission import payload_sha256, validate  # noqa: E402

MAX_BYTES = 2 * 1024 * 1024
SAFE = re.compile(r"[^A-Za-z0-9_-]")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _safe(value: Any, fallback: str = "unknown") -> str:
    text = SAFE.sub("", str(value or ""))
    return text[:40] or fallback


def _digest(payload: dict[str, Any]) -> str:
    """内容摘要：始终按正文重算，防止过期的 integrity 声明误导去重判断。"""
    stripped = {key: value for key, value in payload.items() if key not in ("integrity", "validation")}
    return payload_sha256(stripped)


class Receiver:
    def __init__(self, inbox: Path, token: str = "") -> None:
        self.inbox = inbox
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.token = token
        self.log_path = self.inbox / "receipts.csv"
        self._lock = threading.Lock()

    def accept(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        errors = validate(payload)
        if errors:
            return 400, {"ok": False, "errors": errors[:6]}
        meta = payload["meta"]
        study = _safe(meta.get("study_id"))
        participant = _safe(meta.get("participant_id"))
        submission = _safe(meta.get("submission_id"), "nosub")
        folder = self.inbox / study
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{participant}_{submission}.json"
        receipt_path = target.with_suffix(".receipt")
        digest = _digest(payload)

        with self._lock:
            if target.exists():
                try:
                    stored = json.loads(target.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    return 409, {"ok": False, "error": "已有同名文件但无法读取，请人工核对。"}
                if _digest(stored) == digest:
                    receipt = self._read_receipt(receipt_path) or {
                        "ok": True,
                        "receipt_id": f"{study}-{participant}-{submission[:8]}",
                        "received_at": _now(),
                        "stored_as": target.name,
                        "sha256": digest,
                    }
                    receipt["duplicate"] = True
                    receipt["same_content"] = True
                    self._log(receipt, study, participant, meta.get("group"), submission, True, target.name)
                    return 200, receipt
                return 409, {
                    "ok": False,
                    "error": "同一提交号的内容与原文件不一致，已拒绝覆盖。",
                    "conflict": True,
                }

            temp = folder / f".upload-{uuid.uuid4().hex}.tmp"
            temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, target)
            receipt = {
                "ok": True,
                "receipt_id": f"{study}-{participant}-{submission[:8]}",
                "received_at": _now(),
                "duplicate": False,
                "same_content": True,
                "stored_as": target.name,
                "sha256": digest,
            }
            receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
            self._log(receipt, study, participant, meta.get("group"), submission, False, target.name)
        return 200, receipt

    def _read_receipt(self, path: Path) -> dict[str, Any] | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _log(self, receipt: dict[str, Any], study: str, participant: str, group: Any, submission: str, duplicate: bool, stored_as: str) -> None:
        with self.log_path.open("a", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            if handle.tell() == 0:
                writer.writerow(["received_at", "study_id", "participant_id", "group", "submission_id", "duplicate", "file"])
            writer.writerow([receipt["received_at"], study, participant, group, submission, duplicate, stored_as])


def make_handler(receiver: Receiver):
    class Handler(BaseHTTPRequestHandler):
        server_version = "CTUpload/1.0"

        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: N802 - 标准接口
            print(f"[{_now()}] {self.address_string()} {fmt % args}")

        def _send(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.rstrip("/") in {"", "/health"}:
                self._send(200, {"ok": True, "service": "ct-upload", "time": _now()})
            else:
                self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path.rstrip("/") != "/submissions":
                self._send(404, {"ok": False, "error": "not found"})
                return
            if receiver.token and self.headers.get("X-Upload-Token") != receiver.token:
                self._send(401, {"ok": False, "error": "token mismatch"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BYTES:
                self._send(413, {"ok": False, "error": "文件为空或超过 2MB"})
                return
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:  # noqa: BLE001
                self._send(400, {"ok": False, "error": "不是合法的 UTF-8 JSON"})
                return
            if not isinstance(payload, dict):
                self._send(400, {"ok": False, "error": "顶层必须是对象"})
                return
            try:
                status, body = receiver.accept(payload)
            except Exception as error:  # noqa: BLE001
                self._send(500, {"ok": False, "error": f"服务端写入失败：{error}"})
                return
            self._send(status, body)

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="可选的本地收件服务")
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 允许同一局域网手机访问")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--inbox", default=str(PROJECT_ROOT / "上传收件"))
    parser.add_argument("--token", default="", help="可选：学生端需配置同一个上传口令")
    args = parser.parse_args(argv)
    receiver = Receiver(Path(args.inbox), token=args.token)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(receiver))
    print(f"收件服务已启动：http://{args.host}:{args.port}/submissions")
    print(f"文件保存在：{receiver.inbox}")
    print("按 Ctrl+C 停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())