import argparse
import os
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import httpx

from . import checks, report
from .client import SalesforceClient
from .config import ConfigError, load_config

DEFAULT_OBJECTS = "Account,Contact,Opportunity,Case,Lead"


def _object_list(value: str) -> list[str]:
    names = [name.strip() for name in value.split(",") if name.strip()]
    if not names:
        raise argparse.ArgumentTypeError("needs at least one object API name")
    for name in names:
        # Names go into SOQL and URL paths, so only accept plain API names.
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
            raise argparse.ArgumentTypeError(f"not an object API name: {name!r}")
    return names


def _positive_int(value: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise argparse.ArgumentTypeError(f"must be a positive whole number, got {value!r}")
    return int(value)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sfoh", description="Read-only health scan of one Salesforce org."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="scan the org and write report.json and report.html")
    scan.add_argument(
        "--objects",
        type=_object_list,
        default=_object_list(DEFAULT_OBJECTS),
        help=f"comma-separated objects to check for unused fields (default: {DEFAULT_OBJECTS})",
    )
    scan.add_argument(
        "--idle-days",
        type=_positive_int,
        default=90,
        help="flag active users with no login in this many days (default: 90)",
    )
    scan.add_argument(
        "--flow-days",
        type=_positive_int,
        default=30,
        help="look back this many days for flow errors (default: 30)",
    )
    scan.add_argument(
        "--out-dir",
        type=Path,
        default=Path("sfoh-report"),
        help="where to write report.json and report.html (default: ./sfoh-report)",
    )
    return parser


def run(
    argv: list[str],
    env: Mapping[str, str],
    transport: httpx.BaseTransport | None = None,
    now: datetime | None = None,
) -> int:
    """Exit codes: 0 all checks ran, 1 one or more checks errored, 2 bad arguments or config."""
    args = _parser().parse_args(argv)
    try:
        config = load_config(env)
    except ConfigError as exc:
        print(f"sfoh: {exc}", file=sys.stderr)
        return 2

    with SalesforceClient(config, transport) as client:
        result = checks.scan(
            client,
            config,
            objects=args.objects,
            idle_days=args.idle_days,
            flow_days=args.flow_days,
            now=now or datetime.now(UTC),
        )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / "report.json"
    html_path = args.out_dir / "report.html"
    json_path.write_text(report.render_json(result), encoding="utf-8")
    html_path.write_text(report.render_html(result), encoding="utf-8")

    print(report.console_summary(result))
    print(f"Wrote {json_path} and {html_path}")
    failed = checks.failed_sections(result)
    if failed:
        print(f"Checks with errors: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


def main() -> None:
    sys.exit(run(sys.argv[1:], os.environ))
