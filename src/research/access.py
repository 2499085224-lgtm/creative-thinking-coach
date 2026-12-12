"""学生登录：参与码校验、并发会话与恢复。

把“输入参与码”这件事集中到一个可测试的纯 Python 模块，Streamlit 页面只负责
展示结果，避免把安全判断散落在 UI 里。
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Callable

from src.research.codes import EntryCodeError, hash_entry_code, normalize_entry_code
from src.research.models import Participant
from src.research.store import ResearchStore

SESSION_STALE_SECONDS = 20 * 60  # 20 分钟无活动视为离开
MAX_FAILURES = 5
LOCK_SECONDS = 60

STATUS_OK = "ok"
STATUS_INVALID = "invalid"
STATUS_LOCKED = "locked"
STATUS_BUSY = "busy"
STATUS_MALFORMED = "malformed"


@dataclass(frozen=True)
class LoginResult:
    status: str
    participant: Participant | None = None
    token: str = ""
    message: str = ""
    remaining_attempts: int | None = None

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK


def _token_hash(token: str) -> str:
    import hashlib

    return hashlib.sha256(f"ct.session:{token}".encode("utf-8")).hexdigest()


def login(
    store: ResearchStore,
    raw_code: str,
    pepper: str,
    *,
    token_factory: Callable[[], str] | None = None,
    stale_seconds: int = SESSION_STALE_SECONDS,
    force: bool = False,
) -> LoginResult:
    """校验参与码并建立会话；不会在码错误时泄露“编号是否存在”。

    ``force=True`` 只应在学生确认“另一台设备是我自己、已不再使用”后调用：
    它会作废旧会话，让当前设备接管。页面必须把这个动作做成明确的二次确认。
    """

    try:
        normalized = normalize_entry_code(raw_code)
    except EntryCodeError as error:
        return LoginResult(STATUS_MALFORMED, message=str(error))

    digest = hash_entry_code(normalized, pepper)
    if store.is_entry_locked(digest):
        return LoginResult(
            STATUS_LOCKED,
            message="尝试次数过多，请 1 分钟后再试，或联系研究者。",
        )

    participant = store.find_participant_by_entry_hash(digest)
    if participant is None:
        failures, _ = store.register_entry_failure(
            digest, max_failures=MAX_FAILURES, lock_seconds=LOCK_SECONDS
        )
        remaining = max(0, MAX_FAILURES - failures)
        return LoginResult(
            STATUS_INVALID,
            message="参与码不正确，请核对后重试。",
            remaining_attempts=remaining,
        )

    store.clear_entry_failures(digest)
    if (
        store.active_session_count(participant.id, stale_seconds=stale_seconds) > 0
        and not force
    ):
        return LoginResult(
            STATUS_BUSY,
            participant=participant,
            message="这个编号正在另一台设备上作答。若那是你自己的设备，请回到原设备继续。",
        )

    token = (token_factory or (lambda: secrets.token_urlsafe(24)))()
    token_hash = _token_hash(token)
    if force:
        store.revoke_other_sessions(participant.id, token_hash)
    store.create_participant_session(participant.id, token_hash)
    return LoginResult(STATUS_OK, participant=participant, token=token)


def resume(store: ResearchStore, token: str) -> Participant | None:
    """用会话令牌恢复身份；令牌作废则返回 None。"""

    if not token:
        return None
    participant_id = store.touch_participant_session(_token_hash(token))
    if participant_id is None:
        return None
    try:
        return store.get_participant(participant_id)
    except Exception:
        return None


def logout(store: ResearchStore, token: str) -> None:
    if token:
        store.revoke_session(_token_hash(token))


def session_token_hash(token: str) -> str:
    return _token_hash(token)