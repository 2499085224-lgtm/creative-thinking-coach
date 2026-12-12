"""研究编号表：批量生成、CSV 导入、自动识别组别。

研究者只需要准备一张表（或让工具生成），学生端只输入随机参与码。本模块
不依赖研究者工作台，可被 Windows 双击脚本直接调用。
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from src.research.codes import (
    EntryCodeError,
    format_entry_code,
    generate_entry_code,
    hash_entry_code,
    normalize_entry_code,
)
from src.research.store import (
    ResearchStore,
    ResearchValidationError,
    StudyNotFoundError,
    validate_participant_code,
)

STUDY_MODES = ("formal", "rehearsal", "demo")
GROUPS = ("experiment", "control")
COLUMNS = (
    "study_id",
    "batch_id",
    "participant_id",
    "entry_code",
    "group",
    "mode",
    "task_version",
)
REQUIRED_COLUMNS = ("study_id", "batch_id", "participant_id", "group", "mode")
_VERSION_RE = re.compile(r"^[A-Za-z0-9_.-]{1,20}$")


class RosterError(ValueError):
    """编号表整体不可用。"""


@dataclass(frozen=True)
class RosterRow:
    study_id: str
    batch_id: str
    participant_id: str
    group: str
    mode: str
    task_version: str = "v1"
    entry_code: str = ""


@dataclass
class ImportReport:
    created: list[dict[str, str]] = field(default_factory=list)
    skipped_existing: list[str] = field(default_factory=list)
    studies_created: int = 0
    batches_created: int = 0
    upgraded_existing: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def read_roster_csv(path: Path | str) -> list[dict[str, str]]:
    """读取 CSV（容忍 UTF-8 BOM 与 Excel 导出的空行）。"""

    text = Path(path).read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise RosterError("CSV 没有表头。")
    headers = [name.strip() for name in reader.fieldnames]
    missing = [name for name in REQUIRED_COLUMNS if name not in headers]
    if missing:
        raise RosterError(
            "缺少列：" + "、".join(missing) + "；需要的列是 " + ", ".join(COLUMNS)
        )
    rows: list[dict[str, str]] = []
    for raw in reader:
        cleaned = {
            (key or "").strip(): (value or "").strip()
            for key, value in raw.items()
            if key is not None
        }
        if not any(cleaned.get(name) for name in REQUIRED_COLUMNS):
            continue
        rows.append(cleaned)
    if not rows:
        raise RosterError("编号表里没有数据行。")
    return rows


def rows_from_dicts(items: Iterable[dict[str, Any]]) -> list[RosterRow]:
    rows: list[RosterRow] = []
    for item in items:
        rows.append(
            RosterRow(
                study_id=str(item.get("study_id", "")).strip(),
                batch_id=str(item.get("batch_id", "")).strip(),
                participant_id=str(item.get("participant_id", "")).strip(),
                group=str(item.get("group", "")).strip().lower(),
                mode=str(item.get("mode", "")).strip().lower(),
                task_version=str(item.get("task_version", "") or "v1").strip(),
                entry_code=str(item.get("entry_code", "") or "").strip(),
            )
        )
    return rows


def validate_rows(rows: Sequence[RosterRow]) -> list[str]:
    """只做表内校验；数据库冲突在 import_roster 里检查。"""

    errors: list[str] = []
    if not rows:
        return ["编号表没有数据行。"]
    seen_codes: dict[str, int] = {}
    seen_participants: dict[tuple[str, str], int] = {}
    modes_by_study: dict[str, set[str]] = {}
    for index, row in enumerate(rows, start=2):
        where = f"第 {index} 行"
        if not row.study_id:
            errors.append(f"{where}：study_id 不能为空。")
        if not row.batch_id:
            errors.append(f"{where}：batch_id 不能为空。")
        if not row.participant_id:
            errors.append(f"{where}：participant_id 不能为空。")
        try:
            validate_participant_code(row.participant_id)
        except ResearchValidationError as error:
            errors.append(f"{where}：{error}")
        if row.group not in GROUPS:
            errors.append(f"{where}：group 只能是 experiment 或 control。")
        if row.mode not in STUDY_MODES:
            errors.append(f"{where}：mode 只能是 formal/rehearsal/demo。")
        else:
            modes_by_study.setdefault(row.study_id, set()).add(row.mode)
        if row.task_version and not _VERSION_RE.match(row.task_version):
            errors.append(f"{where}：task_version 含不支持的字符。")
        key = (row.study_id, row.participant_id.upper())
        if key in seen_participants:
            errors.append(
                f"{where}：participant_id {row.participant_id} 与第 "
                f"{seen_participants[key]} 行重复。"
            )
        else:
            seen_participants[key] = index
        if row.entry_code:
            try:
                normalized = normalize_entry_code(row.entry_code)
            except EntryCodeError as error:
                errors.append(f"{where}：{error}")
            else:
                if normalized in seen_codes:
                    errors.append(
                        f"{where}：entry_code 与第 {seen_codes[normalized]} 行重复。"
                    )
                else:
                    seen_codes[normalized] = index
    for study, modes in modes_by_study.items():
        if len(modes) > 1:
            errors.append(
                f"研究 {study} 同时出现多种模式（{', '.join(sorted(modes))}）；"
                "正式、演练、演示数据必须分开建研究。"
            )
    return errors


def generate_rows(
    *,
    study_id: str,
    batch_id: str,
    n_experiment: int,
    n_control: int = 0,
    mode: str = "formal",
    task_version: str = "v1",
    code_prefix: str = "P",
    start_index: int = 1,
    generate_codes: bool = True,
) -> list[RosterRow]:
    """生成两组编号；参与者分析编号顺序编号，参与码随机。"""

    if mode not in STUDY_MODES:
        raise RosterError("模式只能是 formal/rehearsal/demo。")
    if n_experiment < 0 or n_control < 0 or n_experiment + n_control == 0:
        raise RosterError("人数必须为正数。")
    if not re.match(r"^[A-Za-z][A-Za-z0-9_-]{0,8}$", code_prefix):
        raise RosterError("编号前缀需以字母开头，最多 9 位。")
    rows: list[RosterRow] = []
    index = start_index
    for group, count in (("experiment", n_experiment), ("control", n_control)):
        for _ in range(count):
            code = f"{code_prefix.upper()}{index:03d}"
            index += 1
            rows.append(
                RosterRow(
                    study_id=study_id,
                    batch_id=batch_id,
                    participant_id=code,
                    group=group,
                    mode=mode,
                    task_version=task_version,
                    entry_code=generate_entry_code() if generate_codes else "",
                )
            )
    return rows


def write_roster_csv(path: Path | str, rows: Sequence[RosterRow]) -> Path:
    """写出可直接下发的编号表（含参与码，注意保管）。"""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=COLUMNS)
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                "study_id": row.study_id,
                "batch_id": row.batch_id,
                "participant_id": row.participant_id,
                "entry_code": row.entry_code,
                "group": row.group,
                "mode": row.mode,
                "task_version": row.task_version,
            }
        )
    # Windows 记事本/Excel 对 BOM 更友好。
    target.write_text(output.getvalue(), encoding="utf-8-sig", newline="")
    return target


def _resolve_study(store: ResearchStore, ref: str):
    """优先按内部 ID 找研究；找不到再按外部编号找（表里两种写法都接受）。"""

    if not ref:
        return None
    try:
        return store.get_study(ref)
    except StudyNotFoundError:
        return store.find_study_by_external_id(ref)


def _resolve_batch(store: ResearchStore, study_id: str, ref: str):
    if not ref:
        return None
    batch = store.get_batch(ref)
    if batch is not None and batch.study_id == study_id:
        return batch
    return store.find_batch(study_id, ref)


def import_roster(
    store: ResearchStore,
    rows: Sequence[RosterRow],
    pepper: str,
    *,
    study_title: str = "",
) -> ImportReport:
    """导入编号表；先整体校验，任何冲突都不写入（避免半套数据）。"""

    report = ImportReport(errors=validate_rows(rows))
    if report.errors:
        return report

    # 第二遍：检查数据库冲突，仍不写入。
    resolved: list[str] = []
    taken = {
        normalize_entry_code(row.entry_code) for row in rows if row.entry_code
    }
    for row in rows:
        if row.entry_code:
            resolved.append(row.entry_code)
            continue
        code = generate_entry_code()
        while normalize_entry_code(code) in taken:
            code = generate_entry_code()
        taken.add(normalize_entry_code(code))
        resolved.append(code)

    planned: list[tuple[RosterRow, Any, Any, str]] = []
    for index, (row, entry_code) in enumerate(zip(rows, resolved), start=2):
        study = _resolve_study(store, row.study_id)
        if study is None:
            continue
        existing = store.find_participant(study.id, row.participant_id.upper())
        if existing is not None:
            expected_hash = hash_entry_code(entry_code, pepper)
            if existing.group_name != row.group:
                report.errors.append(
                    f"第 {index} 行：{row.participant_id} 已存在且分组为 "
                    f"{existing.group_name}，与表中的 {row.group} 冲突。"
                )
            if existing.mode != row.mode:
                report.errors.append(
                    f"第 {index} 行：{row.participant_id} 已存在且模式为 "
                    f"{existing.mode}，与表中的 {row.mode} 冲突。"
                )
            if existing.has_entry_code:
                current = store.find_participant_by_entry_hash(expected_hash)
                if current is None or current.id != existing.id:
                    report.errors.append(
                        f"第 {index} 行：{row.participant_id} 已用其它参与码，"
                        "本表不能覆盖已下发的码。"
                    )
            batch = (
                store.get_batch(existing.batch_id) if existing.batch_id else None
            )
            if batch is not None and batch.label != row.batch_id:
                report.errors.append(
                    f"第 {index} 行：{row.participant_id} 已属于批次 "
                    f"{batch.label}，与表中的 {row.batch_id} 冲突。"
                )
    for index, (row, entry_code) in enumerate(zip(rows, resolved), start=2):
        digest = hash_entry_code(entry_code, pepper)
        owner = store.find_participant_by_entry_hash(digest)
        if owner is not None and owner.participant_code != row.participant_id.upper():
            report.errors.append(
                f"第 {index} 行：entry_code 已被 {owner.participant_code} 使用。"
            )
    if report.errors:
        return report

    for index, (row, entry_code) in enumerate(zip(rows, resolved), start=2):
        study = _resolve_study(store, row.study_id)
        if study is None:
            title = study_title.strip() or row.study_id
            study = store.create_study(
                title,
                external_id=row.study_id,
                description="由编号表导入创建。",
                config={
                    "support_condition": "by_group",
                    "scaffold_source": "real" if row.mode == "formal" else "mock",
                    "study_mode": row.mode,
                },
            )
            report.studies_created += 1
        batch = _resolve_batch(store, study.id, row.batch_id)
        if batch is None:
            batch = store.ensure_batch(study.id, row.batch_id)
            report.batches_created += 1

        existing = store.find_participant(study.id, row.participant_id.upper())
        digest = hash_entry_code(entry_code, pepper)
        if existing is not None:
            if not existing.has_entry_code and digest:
                store.set_entry_code(existing.id, digest)
                report.upgraded_existing.append(existing.participant_code)
            else:
                report.skipped_existing.append(existing.participant_code)
            continue

        participant = store.add_participant(
            study.id,
            row.participant_id,
            batch_id=batch.id,
            group_name=row.group,
            mode=row.mode,
            task_version=row.task_version or "v1",
            entry_hash=digest,
        )
        report.created.append(
            {
                "study_id": row.study_id,
                "batch_id": row.batch_id,
                "participant_id": participant.participant_code,
                "group": participant.group_name,
                "mode": participant.mode,
                "entry_code": format_entry_code(normalize_entry_code(entry_code)),
            }
        )
    return report