"""Command line: run, list, history."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import ConfigError, load_config
from .env import load_env_file
from .pipeline import run
from .store import Store


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobwatch",
        description="Watch career pages and report new jobs that match your keywords. Never reports the same job twice.",
    )
    parser.add_argument("--version", action="version", version=f"jobwatch {__version__}")
    parser.add_argument(
        "-c", "--config", default="config.toml", help="path to config.toml (default: ./config.toml)"
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="check all sources once")
    p_run.add_argument("--source", help="check only one source (by name)")
    p_run.add_argument(
        "--dry-run", action="store_true", help="fetch and filter, but do not save or write files"
    )
    p_run.add_argument(
        "--http-only", action="store_true", help="never start a browser, even for JS pages"
    )

    p_list = sub.add_parser("list", help="show saved jobs")
    p_list.add_argument("--company", help="filter by company name")
    p_list.add_argument("--keyword", help="filter by title or matched keyword")
    p_list.add_argument("--limit", type=int, default=50)

    p_hist = sub.add_parser("history", help="show past runs")
    p_hist.add_argument("--limit", type=int, default=20)

    return parser


def _cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    summary = run(
        cfg,
        dry_run=args.dry_run,
        only_source=args.source,
        http_only=args.http_only,
        log=print,
    )

    for r in summary.results:
        if r.error:
            print(f"[error] {r.source}: {r.error}")
        else:
            print(f"{r.source}: {r.fetched} found, {r.matched} matched, {r.new_count} new")

    if summary.new_jobs:
        verb = "Would add" if summary.dry_run else "New"
        print(f"\n{verb} {len(summary.new_jobs)} job(s):")
        for job in summary.new_jobs:
            where = job.location or "location not listed"
            print(f"- {job.title} — {job.company} — {where}")
            print(f"  {job.url}")
        if summary.digest_path:
            print(f"\nDigest saved: {summary.digest_path}")
        elif summary.dry_run:
            print("\n(dry run: nothing saved, no digest written)")
    else:
        print("\nNo new matching jobs.")

    if summary.all_failed:
        print("\nAll selected sources failed.", file=sys.stderr)
        return 3
    if summary.failed_sources:
        return 1
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    db_path = cfg.resolve(cfg.settings.db_path)
    if not Path(db_path).is_file():
        print("No saved jobs yet. Run `jobwatch run` first.")
        return 0
    with Store(db_path) as store:
        rows = store.list_jobs(company=args.company, keyword=args.keyword, limit=args.limit)
    if not rows:
        print("No matching jobs in the database.")
        return 0
    for row in rows:
        seen = row["first_seen"][:10]
        where = row["location"] or "location not listed"
        print(f"{seen}  {row['company']}  |  {row['title']}  |  {where}")
        print(f"          {row['url']}")
    print(f"\n{len(rows)} job(s).")
    return 0


def _cmd_history(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    db_path = cfg.resolve(cfg.settings.db_path)
    if not Path(db_path).is_file():
        print("No runs recorded yet.")
        return 0
    with Store(db_path) as store:
        rows = store.history(limit=args.limit)
    if not rows:
        print("No runs recorded yet.")
        return 0
    for row in rows:
        status = f"ERROR: {row['error']}" if row["error"] else "ok"
        stamp = row["started_at"].replace("T", " ")[:19]
        print(
            f"{stamp}  {row['source']}: {row['fetched']} found, "
            f"{row['matched']} matched, {row['new']} new  [{status}]"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    load_env_file()  # .env in the current folder, if it exists
    try:
        if args.command == "run":
            return _cmd_run(args)
        if args.command == "list":
            return _cmd_list(args)
        if args.command == "history":
            return _cmd_history(args)
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2
    return 2
