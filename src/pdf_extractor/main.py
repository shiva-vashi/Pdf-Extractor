"""Entry point: read the command line and config, set up logging, then hand over to tasks.run_task().

Exit code: 0 every page of every book was written, 1 something failed (a book or a page), 2 bad usage or config.

Started by ActionHub, the run takes ACTIONHUB_RUN_ID as its run ID and writes progress events to
ACTIONHUB_EVENTS_FILE (services/actionhub.py).
"""

from __future__ import annotations

import sys

from pdf_extractor.cli.arguments import build_parser, load_settings, to_request
from pdf_extractor.cli.console import ConsoleReporter, use_utf8_console
from pdf_extractor.core.events import LogContext, configure_logging, new_run_id, shutdown_logging
from pdf_extractor.core.exceptions import ConfigError
from pdf_extractor.services import actionhub
from pdf_extractor.services.exit_codes import ExitCode
from pdf_extractor.tasks import run_task


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    args = build_parser().parse_args(argv)
    if args.write_task_manifest:
        print(f"wrote {actionhub.write_task_manifest()}")
        return ExitCode.OK
    try:
        settings = load_settings(args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return ExitCode.USAGE

    run_id = actionhub.environment_run_id() or new_run_id()
    events = actionhub.from_environment(run_id)
    configure_logging(settings.log_dir, run_id, verbose=args.verbose, quiet=args.quiet, extra_handler=events)
    ctx = LogContext(run_id)
    code = ExitCode.FAILED
    try:
        code = run_task(to_request(args), settings, ctx, ConsoleReporter())
    except Exception:
        ctx.error("run.crash", "the run crashed", exc_info=True)
    finally:
        ctx.info("run.finish", "run finished", exit_code=int(code))
        shutdown_logging()
    return code


if __name__ == "__main__":
    sys.exit(main())
