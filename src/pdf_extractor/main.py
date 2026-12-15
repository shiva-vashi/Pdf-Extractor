"""Entry point: read the command line and config, set up logging, then hand over to tasks.run_task().

Exit code: 0 every page of every book was written, 1 something failed (a book or a page), 2 bad usage or config.
"""

from __future__ import annotations

import sys

from pdf_extractor.cli.arguments import build_parser, load_settings, to_request
from pdf_extractor.cli.console import ConsoleReporter, use_utf8_console
from pdf_extractor.core.events import LogContext, configure_logging, new_run_id, shutdown_logging
from pdf_extractor.core.exceptions import ConfigError
from pdf_extractor.services.exit_codes import ExitCode
from pdf_extractor.tasks import run_task


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings(args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return ExitCode.USAGE

    run_id = new_run_id()
    configure_logging(settings.log_dir, run_id, verbose=args.verbose, quiet=args.quiet)
    ctx = LogContext(run_id)
    try:
        return run_task(to_request(args), settings, ctx, ConsoleReporter())
    except Exception:
        ctx.error("run.crash", "the run crashed", exc_info=True)
        return ExitCode.FAILED
    finally:
        ctx.info("run.finish", "run finished")
        shutdown_logging()


if __name__ == "__main__":
    sys.exit(main())
