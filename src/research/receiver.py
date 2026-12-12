"""研究者本地收件检查：扫描学生交上来的 JSON，去重、查漏、打包。

不依赖数据库、不联网：学生在自己设备上下载的 JSON 通过微信/邮件/U 盘交回，
研究者双击脚本即可得到"收了多少、缺谁、重复了谁、能不能直接分析"的报告。
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from src.research.submission import SNAPSHOT_KEYS, integrity_ok, validate


@dataclass(frozen=True)
class Receipt:
    path: Path
    participant_id: str
    study_id: str
    group: str
    mode: str
    completed_at: str
    submission_id: str
    ok: bool
    errors: tuple[str, ...] = ()
    integrity_ok: bool = False

    @property
    def file_hash(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()


@dataclass
class ScanResult:
    receipts: list[Receipt] = field(default_factory=list)
    accepted: list[Receipt] = field(default_factory=list)
    invalid: list[Receipt] = field(default_factory=list)
    duplicates: list[dict[str, str]] = field(default_factory=list)
    conflicts: list[dict[str, str]] = field(default_factory=list)
    unexpected: list[dict[str, str]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    studies: set[str] = field(default_factory=set)


def _as_text(value: Any) -> str:
    return str(value or "").strip()


def read_receipt(path: Path) -> Receipt:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:  # noqa: BLE001
        return Receipt(path, "", "", "", "", "", "", False, (f"无法解析 JSON：{error}",))
    if not isinstance(payload, Mapping):
        return Receipt(path, "", "", "", "", "", "", False, ("顶层不是对象。",))
    meta = payload.get("meta") or {}
    errors = validate(payload)
    missing_keys = [key for key in SNAPSHOT_KEYS if key not in payload]
    if missing_keys:
        errors.append("缺少快照：" + "、".join(missing_keys))
    return Receipt(
        path=path,
        participant_id=_as_text(meta.get("participant_id")),
        study_id=_as_text(meta.get("study_id")),
        group=_as_text(meta.get("group")),
        mode=_as_text(meta.get("mode")),
        completed_at=_as_text(meta.get("completed_at")),
        submission_id=_as_text(meta.get("submission_id")),
        ok=not errors,
        errors=tuple(dict.fromkeys(errors)),
        integrity_ok=integrity_ok(payload),
    )


def read_roster_codes(path: Path | None) -> list[str]:
    if path is None:
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        codes = []
        for row in reader:
            code = _as_text(row.get("participant_id") or row.get("participant_code") or row.get("编号"))
            if code:
                codes.append(code.upper())
        return codes


def scan(paths: Iterable[Path], *, roster: Iterable[str] = ()) -> ScanResult:
    files = [Path(item) for item in paths if Path(item).suffix.lower() == ".json"]
    result = ScanResult()
    expected = {code.upper() for code in roster if code}
    valid: list[Receipt] = []

    for path in files:
        receipt = read_receipt(path)
        if not receipt.ok:
            result.invalid.append(receipt)
            continue
        result.receipts.append(receipt)
        result.studies.add(receipt.study_id)
        if receipt.participant_id and expected and receipt.participant_id.upper() not in expected:
            result.unexpected.append(
                {"participant": receipt.participant_id, "path": str(path),
                 "reason": "研究名单里没有这个编号"}
            )
            continue
        valid.append(receipt)

    # 1) 完全相同的文件（同一内容）只留一份
    unique: list[Receipt] = []
    seen_hashes: dict[str, Receipt] = {}
    for receipt in valid:
        digest = receipt.file_hash
        if digest in seen_hashes:
            result.duplicates.append(
                {"participant": receipt.participant_id, "path": str(receipt.path),
                 "same_as": str(seen_hashes[digest].path)}
            )
            continue
        seen_hashes[digest] = receipt
        unique.append(receipt)

    # 2) 同一交卷 ID 出现不同内容：优先保留能通过完整性校验的那份
    grouped: dict[str, list[Receipt]] = {}
    for receipt in unique:
        key = receipt.submission_id or f"file:{receipt.path}"
        grouped.setdefault(key, []).append(receipt)
    chosen: list[Receipt] = []
    for group in grouped.values():
        ordered = sorted(group, key=lambda item: (not item.integrity_ok, item.path.name))
        keep = ordered[0]
        for other in ordered[1:]:
            result.conflicts.append(
                {
                    "participant": other.participant_id,
                    "kept": str(keep.path),
                    "ignored": str(other.path),
                    "reason": "同一交卷 ID 出现两份不同内容的文件",
                }
            )
        chosen.append(keep)

    # 3) 同一编号的不同交卷：保留先收到的（或完整性可验证的那份）
    by_participant: dict[str, Receipt] = {}
    for receipt in chosen:
        previous = by_participant.get(receipt.participant_id)
        if previous is None:
            by_participant[receipt.participant_id] = receipt
            continue
        if receipt.integrity_ok and not previous.integrity_ok:
            result.conflicts.append(
                {
                    "participant": receipt.participant_id,
                    "kept": str(receipt.path),
                    "ignored": str(previous.path),
                    "reason": "同一编号的两份交卷不同，保留可验证完整性的一份",
                }
            )
            by_participant[receipt.participant_id] = receipt
        else:
            result.conflicts.append(
                {
                    "participant": receipt.participant_id,
                    "kept": str(previous.path),
                    "ignored": str(receipt.path),
                    "reason": "同一编号的两份交卷不同，保留先收到的一份",
                }
            )

    result.accepted = [by_participant[code] for code in sorted(by_participant)]
    if expected:
        result.missing = sorted(expected - {code.upper() for code in by_participant})
    return result


def canonical_files(result: ScanResult) -> list[Receipt]:
    """去重后的有效交卷，按参与码排序（写入打包目录用）。"""

    latest: dict[str, Receipt] = {}
    for receipt in result.accepted:
        if receipt.participant_id not in latest or receipt.completed_at > latest[receipt.participant_id].completed_at:
            latest[receipt.participant_id] = receipt
    return [latest[code] for code in sorted(latest)]


def summary_rows(result: ScanResult) -> list[dict[str, str]]:
    rows = []
    for receipt in canonical_files(result):
        rows.append(
            {
                "participant_id": receipt.participant_id,
                "study_id": receipt.study_id,
                "group": receipt.group,
                "mode": receipt.mode,
                "completed_at": receipt.completed_at,
                "submission_id": receipt.submission_id,
                "source_file": str(receipt.path),
            }
        )
    return rows


def write_summary(path: Path, result: ScanResult) -> Path:
    rows = summary_rows(result)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else [
            "participant_id", "study_id", "group", "mode", "completed_at",
            "submission_id", "source_file",
        ])
        writer.writeheader()
        writer.writerows(rows)
    return path


def _safe_name(receipt: Receipt) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", f"{receipt.study_id}_{receipt.participant_id}") or "submission"


def package_zip(result: ScanResult, target: Path) -> Path:
    """把去重后的交卷打包成可直接归档的 zip（含清单）。"""

    target.parent.mkdir(parents=True, exist_ok=True)
    rows = summary_rows(result)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("_manifest.csv", _csv_text(rows))
        for index, receipt in enumerate(canonical_files(result), start=1):
            arcname = f"{index:02d}_{_safe_name(receipt)}.json"
            bundle.write(receipt.path, arcname)
    return target


def _csv_text(rows: list[dict[str, str]]) -> str:
    from io import StringIO

    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]) if rows else [
        "participant_id", "study_id", "group", "mode", "completed_at",
        "submission_id", "source_file",
    ])
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def report_text(result: ScanResult) -> str:
    valid = len(canonical_files(result))
    lines = [
        f"有效交卷（按编号去重）：{valid} 份",
        f"无法解析/校验失败：{len(result.invalid)} 份",
        f"重复文件（已忽略）：{len(result.duplicates)} 份",
        f"同一参与码/交卷 ID 冲突（保留先收到的）：{len(result.conflicts)} 份",
    ]
    if result.studies:
        lines.append("研究编号：" + "、".join(sorted(result.studies)))
    if result.missing:
        lines.append("尚未收到：" + "、".join(result.missing))
    else:
        lines.append("尚未收到：无（按名单全部到齐）")
    if result.unexpected:
        lines.append("名单外编号（未计入交卷）：" + "、".join(sorted({item["participant"] for item in result.unexpected})))
    if result.invalid:
        lines.append("")
        lines.append("需要肉眼检查的文件：")
        for receipt in result.invalid:
            lines.append(f"- {receipt.path.name}：{receipt.errors[0]}")
    if result.conflicts:
        lines.append("")
        lines.append("冲突文件（同一编号出现不同内容）：")
        for item in result.conflicts:
            lines.append(
                f"- {item['participant']}：保留 {Path(item['kept']).name}，忽略 {Path(item['ignored']).name}（{item['reason']}）"
            )
    return "\n".join(lines)
