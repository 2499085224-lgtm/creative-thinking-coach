"""生成研究编号表并直接导入学生端数据库（无需研究者控制台）。

双击“生成编号表.bat”按提示输入人数即可；也可以命令行：
    python tools/make_roster.py --n 40 --study 研究一
    python tools/make_roster.py --csv 编号表.csv --study 研究一

生成两份东西：
- 编号表 CSV（含参与码，务必单独保管，不要公开）；
- 导入 data/research.db，学生输码即可自动识别组别。
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.research.codes import load_or_create_pepper  # noqa: E402
from src.research.roster import (  # noqa: E402
    RosterError,
    generate_rows,
    import_roster,
    read_roster_csv,
    rows_from_dicts,
    write_roster_csv,
)
from src.research.store import ResearchStore  # noqa: E402


def _db_path() -> Path:
    raw = os.getenv("CREATIVE_THINKING_DB", "").strip()
    return Path(raw) if raw else PROJECT_ROOT / "data" / "research.db"


def _ask(prompt: str, default: str) -> str:
    value = input(f"{prompt}（默认 {default}）：").strip()
    return value or default


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成/导入研究编号表")
    parser.add_argument("--n", type=int, default=0, help="总人数")
    parser.add_argument("--study", default="", help="研究名称，如 研究一")
    parser.add_argument("--prefix", default="P", help="编号前缀")
    parser.add_argument("--ratio-control", type=float, default=0.5, help="对照组比例")
    parser.add_argument("--mode", default="formal", choices=("formal", "rehearsal", "demo"))
    parser.add_argument("--csv", default="", help="导入已有的编号表 CSV（不再生成）")
    parser.add_argument("--out", default="", help="生成的编号表保存路径")
    args = parser.parse_args(argv)

    study = args.study
    if not study:
        study = _ask("研究名称（只用于研究者识别）", "研究一")
    db = _db_path()
    db.parent.mkdir(parents=True, exist_ok=True)
    store = ResearchStore(db_path=db)

    if args.csv:
        path = Path(args.csv)
        if not path.exists():
            print(f"找不到编号表：{path}")
            return 1
        rows = rows_from_dicts(read_roster_csv(path))
        report = import_roster(store, rows, load_or_create_pepper(PROJECT_ROOT / "data"), study_title=study)
        _print_report(report)
        return 0 if report.ok else 1

    n = args.n
    if not n:
        n = int(_ask("总人数", "30") or 30)
    n_control = round(n * max(0.0, min(1.0, args.ratio_control)))
    n_experiment = n - n_control
    batch = datetime.now().strftime("batch-%Y%m%d")
    rows = generate_rows(
        study_id=study,
        batch_id=batch,
        n_experiment=n_experiment,
        n_control=n_control,
        mode=args.mode,
        code_prefix=args.prefix,
    )
    out = Path(args.out) if args.out else PROJECT_ROOT / f"编号表_{study}_{datetime.now():%Y%m%d-%H%M}.csv"
    write_roster_csv(out, rows)
    report = import_roster(store, rows, load_or_create_pepper(PROJECT_ROOT / "data"), study_title=study)
    _print_report(report)
    print("")
    print(f"编号表：{out}")
    print("把“参与码”逐个发给学生；编号表请单独保管，不要发到班级群。")
    print(f"学生端数据库：{db}")
    return 0 if report.ok else 1


def _print_report(report) -> None:
    if report.errors:
        print("导入失败（未写入任何数据）：")
        for error in report.errors[:12]:
            print(" -", error)
        return
    print(f"已导入 {len(report.created)} 人（新建研究 {report.studies_created} 个，批次 {report.batches_created} 个）。")
    for item in report.created[:60]:
        print(
            f"  {item['participant_id']:<6} {item['group']:<10} {item['entry_code']}"
        )
    if len(report.created) > 60:
        print(f"  ……其余 {len(report.created) - 60} 人见编号表 CSV")
    if report.skipped_existing:
        print(f"已存在、未改动：{'、'.join(report.skipped_existing[:10])}")


if __name__ == "__main__":
    raise SystemExit(main())
