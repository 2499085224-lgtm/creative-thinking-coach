"""学生登录：参与码校验、并发会话与恢复。

把“输入参与码”这件事集中到一个可测试的纯 Python 模块，Streamlit 页面只负责
展示结果，避免把安全判断散落在 UI 里。
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Callable

from src.research.codes import (
    EntryCodeError,
    hash_entry_code,
    hash_open_code,
    normalize_entry_code,
    normalize_open_code,
)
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
class OpenEntryPolicy:
    """“任意编号都能进”的放置策略。

    预先生成、已导入的参与码仍按名单分组；名单里没有的编号自动归入
    ``batch_label`` 批次，按 ``control_prefix`` 判断对照组，其余归
    ``default_group``。研究者不希望放开时不要传这个参数。
    """

    study_id: str
    batch_label: str = "自由编号"
    default_group: str = "experiment"
    control_prefix: str = "C"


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


def _provision_participant(
    store: ResearchStore,
    policy: OpenEntryPolicy,
    normalized: str,
    digest: str,
) -> Participant:
    """为名单外的编号建立一条匿名参与者记录。"""

    batch = store.ensure_batch(
        policy.study_id,
        policy.batch_label,
        note="学生直接输入编号，未使用预生成名单",
    )
    prefix = (policy.control_prefix or "").strip().upper()
    group = "control" if prefix and normalized.startswith(prefix) else policy.default_group
    code = normalized
    if store.find_participant(policy.study_id, code) is not None:
        code = f"{code}-{secrets.token_hex(2).upper()}"
    try:
        return store.add_participant(
            policy.study_id,
            code,
            batch_id=batch.id,
            group_name=group,
            mode="formal",
            entry_hash=digest,
            actor="student",
        )
    except Exception:
        # 并发下另一台设备可能刚创建了同一编号。
        existing = store.find_participant_by_entry_hash(digest)
        if existing is not None:
            return existing
        raise


def login(
    store: ResearchStore,
    raw_code: str,
    pepper: str,
    *,
    token_factory: Callable[[], str] | None = None,
    stale_seconds: int = SESSION_STALE_SECONDS,
    force: bool = False,
    open_entry: OpenEntryPolicy | None = None,
) -> LoginResult:
    """校验参与码并建立会话；不会在码错误时泄露“编号是否存在”。

    ``force=True`` 只应在学生确认“另一台设备是我自己、已不再使用”后调用：
    它会作废旧会话，让当前设备接管。页面必须把这个动作做成明确的二次确认。

    ``open_entry`` 不为空时，任何 1–24 位编号都能进入；名单内编号仍按名单分组，
    名单外编号自动建档。为 None 时保持严格的名单校验。
    """

    try:
        normalized = normalize_entry_code(raw_code)
    except EntryCodeError as strict_error:
        if open_entry is None:
            return LoginResult(STATUS_MALFORMED, message=str(strict_error))
        try:
            normalized = normalize_open_code(raw_code)
        except EntryCodeError as error:
            return LoginResult(STATUS_MALFORMED, message=str(error))
        digest = hash_open_code(normalized, pepper)
    else:
        digest = hash_entry_code(normalized, pepper)

    if store.is_entry_locked(digest):
        return LoginResult(
            STATUS_LOCKED,
            message="尝试次数过多，请 1 分钟后再试，或联系研究者。",
        )

    participant = store.find_participant_by_entry_hash(digest)
    if participant is None and open_entry is not None:
        participant = _provision_participant(store, open_entry, normalized, digest)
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