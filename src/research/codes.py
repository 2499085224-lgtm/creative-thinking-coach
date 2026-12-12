"""学生参与码（entry code）的生成、规范化与校验。

设计要点：

- 参与码是学生唯一需要输入的凭据，必须足够随机、不可按编号推算；
- 只保存加盐摘要（pepper 存在服务器本地、不进仓库），数据库泄露也无法
  直接还原参与码；
- 展示时只显示前后各两位，页面、日志、导出文件都不写完整码。

用法::

    code = generate_entry_code()          # 例如 "K7Q2-M9X4"
    digest = hash_entry_code(code, pepper)
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from pathlib import Path

# 去掉容易看错的 I、L、O、0、1，兼顾手机输入。
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
_GROUP_SIZE = 4
_NORMALIZE_RE = re.compile(r"[^A-Z0-9]")
_ALLOWED_RE = re.compile(r"^[A-Z0-9]+$")

PEPPER_ENV = "CT_ENTRY_PEPPER"
PEPPER_FILE_NAME = "entry_pepper.txt"


class EntryCodeError(ValueError):
    """参与码格式不合法。"""


def generate_entry_code(rng: secrets.SystemRandom | None = None) -> str:
    """生成 ``ABCD-EFGH`` 形式的随机参与码。"""

    picker = rng or secrets.SystemRandom()
    raw = "".join(picker.choice(ALPHABET) for _ in range(CODE_LENGTH))
    return f"{raw[:_GROUP_SIZE]}-{raw[_GROUP_SIZE:]}"


def normalize_entry_code(raw: str) -> str:
    """去掉空格/短横线并转大写，返回 8 位规范形式。

    学生从微信里复制时常夹带空格、全角字符；这里尽量宽容，但长度必须正确。
    """

    text = (raw or "").strip().upper()
    text = text.replace("－", "-").replace("—", "-").replace(" ", "")
    text = _NORMALIZE_RE.sub("", text)
    if not text:
        raise EntryCodeError("请输入参与码。")
    if len(text) != CODE_LENGTH or not _ALLOWED_RE.match(text):
        raise EntryCodeError("参与码应为 8 位字母和数字，例如 K7Q2-M9X4。")
    return text


OPEN_CODE_MIN_LENGTH = 1
OPEN_CODE_MAX_LENGTH = 24


def normalize_open_code(raw: str) -> str:
    """宽松编号：字母/数字 1–24 位，允许空格、短横线。

    用于“任何编号都能进”的模式；预先生成的参与码仍走严格格式。
    """

    text = (raw or "").strip().upper()
    text = text.replace("－", "-").replace("—", "-")
    text = _NORMALIZE_RE.sub("", text)
    if not text:
        raise EntryCodeError("请输入编号。")
    if len(text) < OPEN_CODE_MIN_LENGTH or len(text) > OPEN_CODE_MAX_LENGTH:
        raise EntryCodeError("编号应为 1–24 位字母或数字。")
    if not _ALLOWED_RE.match(text):
        raise EntryCodeError("编号只能包含字母和数字。")
    return text


def hash_open_code(raw: str, pepper: str) -> str:
    """宽松编号的 HMAC 摘要；与严格参与码互不相同的命名空间。"""

    normalized = normalize_open_code(raw)
    key = (pepper or "").encode("utf-8")
    if not key:
        raise EntryCodeError("服务端缺少参与码密钥，无法校验。")
    return hmac.new(key, f"open:{normalized}".encode("utf-8"), hashlib.sha256).hexdigest()


def format_entry_code(normalized: str) -> str:
    text = normalize_entry_code(normalized)
    return f"{text[:_GROUP_SIZE]}-{text[_GROUP_SIZE:]}"


def mask_entry_code(raw: str) -> str:
    """只显示前后各两位，用于页面和清单。"""

    try:
        normalized = normalize_entry_code(raw)
    except EntryCodeError:
        return "****-****"
    return f"{normalized[:2]}**-**{normalized[-2:]}"


def hash_entry_code(raw: str, pepper: str) -> str:
    """返回参与码的 HMAC-SHA256 摘要（hex）。

    用 HMAC 而不是裸 sha256： pepper 相当于服务端密钥，猜码者即使拿到
    数据库也无法离线穷举。
    """

    normalized = normalize_entry_code(raw)
    key = (pepper or "").encode("utf-8")
    if not key:
        raise EntryCodeError("服务端缺少参与码密钥，无法校验。")
    return hmac.new(key, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def load_or_create_pepper(directory: Path | str) -> str:
    """读取本地 pepper；不存在则生成并写入（仅本人可读）。

    环境变量 ``CT_ENTRY_PEPPER`` 优先，便于测试与临时部署。
    """

    import os

    env_value = (os.environ.get(PEPPER_ENV) or "").strip()
    if env_value:
        return env_value
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / PEPPER_FILE_NAME
    if path.exists():
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
    value = secrets.token_hex(32)
    path.write_text(value, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return value