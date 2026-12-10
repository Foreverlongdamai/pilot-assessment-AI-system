"""Generate an offline HTML debrief and its machine-readable evidence."""

import argparse
import csv
import hashlib
import json
import shutil
import sqlite3
import sys
from contextlib import closing, nullcontext
from pathlib import Path
from tempfile import mkdtemp

from .briefing import SCENES, assess, load_log
from .briefing_history import pending_session
from .briefing_report import render_report

REPORT_FILES = ("report.json", "report.html")
PUBLICATION_LOCK = ".briefing-publish.lock"


def _publish(args, report, data):
    directory = args.output_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    # SQLite's OS-backed writer lock also serializes CLI runs without a history archive.
    with closing(sqlite3.connect(directory / PUBLICATION_LOCK, timeout=15)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        stage = Path(mkdtemp(prefix=".briefing-stage-", dir=directory))
        changed = []
        keep_backups = False
        try:
            history = (
                pending_session(args.history, args.pilot, args.session_id, report)
                if args.history
                else nullcontext(None)
            )
            with history as entries:
                if entries is not None:
                    report["history"] = entries
                html = render_report(report, data)
                evidence = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
                (stage / "report.json").write_text(evidence, encoding="utf-8")
                (stage / "report.html").write_text(html, encoding="utf-8")
                for name in REPORT_FILES:
                    dest = directory / name
                    if dest.exists() or dest.is_symlink():
                        shutil.copy2(dest, stage / (name + ".prior"), follow_symlinks=False)
                for name in REPORT_FILES:
                    (stage / name).replace(directory / name)
                    changed.append(name)
                # The history transaction commits on exit, while backups and the lock remain.
        except BaseException:
            for name in reversed(changed):
                prior = stage / (name + ".prior")
                try:
                    if prior.exists() or prior.is_symlink():
                        prior.replace(directory / name)
                    else:
                        (directory / name).unlink(missing_ok=True)
                except OSError:
                    keep_backups = True
            if keep_backups:
                raise OSError(f"恢复旧报告未完成，备份保留于 {stage}。") from None
            raise
        finally:
            if not keep_backups and stage.resolve().parent == directory:
                shutil.rmtree(stage, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从模拟器 CSV 生成人员训练讲评和信号回放。")
    parser.add_argument("csv", type=Path)
    parser.add_argument("--scene", choices=tuple(SCENES), required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--pilot", help="报告中显示的飞行员标识")
    parser.add_argument("--history", type=Path, help="可选，本机飞行员档案 SQLite 文件")
    parser.add_argument("--session-id", help="真实训练批次标识；写入档案时必填")
    args = parser.parse_args(argv)
    if args.history and not (args.pilot and args.session_id):
        parser.error("--history 需要 --pilot 和 --session-id")
    try:
        files = [
            args.csv,
            args.output_dir / PUBLICATION_LOCK,
            *(args.output_dir / name for name in REPORT_FILES),
        ]
        if args.history:
            files.append(args.history)
        if len({f.resolve() for f in files}) != len(files):
            raise ValueError("原始 CSV、报告和档案必须使用不同的文件路径。")
        with args.csv.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        data = load_log(args.csv)
        report = assess(args.scene, data, record=args.csv.name, pilot=args.pilot)
        report["source_sha256"] = digest
        report["session_id"] = args.session_id
        _publish(args, report, data)
    except (OSError, ValueError, csv.Error, sqlite3.Error) as exc:
        print(f"无法生成评估报告：{exc}", file=sys.stderr)
        return 2
    print(args.output_dir.resolve() / "report.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
