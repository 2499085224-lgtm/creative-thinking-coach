"""研究者本地一键收件：扫描学生交回的 JSON，去重、查漏、打包。

用法（双击 run_receiver.bat 也可以）：
    python tools/research_receiver.py --inbox 收到 --out 回收
可选 --roster 名单.csv（含 participant_id 列），用于报告"谁还没交"。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.research import receiver  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查并打包学生交回的实验 JSON")
    parser.add_argument("--inbox", default=str(PROJECT_ROOT / "收到"), help="放学生 JSON 的文件夹")
    parser.add_argument("--roster", default="", help="名单 CSV（可选，含 participant_id 列）")
    parser.add_argument("--out", default=str(PROJECT_ROOT / "回收"), help="报告与压缩包输出目录")
    args = parser.parse_args(argv)

    inbox = Path(args.inbox)
    if not inbox.is_dir():
        print(f"找不到收件文件夹：{inbox}")
        print("请把所有学生交来的 .json 文件放进这个文件夹后重试。")
        return 1
    roster = receiver.read_roster_codes(Path(args.roster)) if args.roster else []
    result = receiver.scan(sorted(inbox.glob("*.json")), roster=roster)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    summary = receiver.write_summary(out / f"交卷清单_{stamp}.csv", result)
    archive = receiver.package_zip(result, out / f"交卷打包_{stamp}.zip")

    print("=" * 52)
    print(receiver.report_text(result))
    print("=" * 52)
    print(f"清单：{summary}")
    print(f"打包：{archive}")
    if result.invalid:
        print("提示：校验失败的文件已跳过，请让学生重新下载后再发一次。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())