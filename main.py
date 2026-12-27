"""Command line for the ammeter testing framework. Run with --help to see the options."""
import argparse
import sys
import threading

from src.testing.test_framework import CREATED, RUN_ID, AmmeterTestFramework
from src.utils.Utils import plot_run, run_tests, show_comparison, show_saved_runs
from src.utils.logger import TestLogger, log_thread_error


def main():
    """Read the command line, start the log of this execution and run the chosen command."""
    parser = argparse.ArgumentParser(description="Test the ammeters, or look up saved results.")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--list", action="store_true", help="list saved test runs")
    options.add_argument("--compare", nargs=2, metavar=("ID1", "ID2"), help="compare two saved test runs")
    options.add_argument("--plot", metavar="RUN_ID", help="save a chart of a saved test run as an image")
    args = parser.parse_args()

    command = "list" if args.list else "compare" if args.compare else "plot" if args.plot else "test"
    # A --plot log: this execution's time, then the test's unique ID. A run ID is YYYY-MM-DD_HH-MM-SS_xxxx, so the
    # unique ID is the third part. The length check and isalnum() handle a mistyped ID and keep paths out
    parts = args.plot.split("_") if args.plot else []
    log_id = f"{CREATED:%F_%H-%M-%S}_{parts[2]}" if len(parts) > 2 and parts[2].isalnum() else RUN_ID
    if args.list or args.compare:
        log_id = f"{CREATED:%F_%H-%M-%S}"  # No unique ID: these look up saved runs and belong to no single test
    logger = TestLogger(command, log_id)  # One log file for each execution
    logger.info(f"Started: main.py {' '.join(sys.argv[1:])}".rstrip())
    threading.excepthook = log_thread_error
    skipped = {}
    try:
        framework = AmmeterTestFramework()
        # Only a test run needs the emulators; the other options read saved results
        if args.list:
            show_saved_runs(framework)
        elif args.compare:
            show_comparison(framework, *args.compare)
        elif args.plot:
            plot_run(framework, args.plot)
        else:
            skipped = run_tests(framework)
            print(f"Log written to {logger.log_file}")
    except SystemExit as stop:  # A command refused to continue and said why
        logger.error(f"Stopped: {stop.code}")
        raise
    except KeyboardInterrupt:
        logger.warning("Interrupted by the user")
        raise
    except Exception:
        logger.exception("Stopped by an unexpected error")
        raise
    logger.info("Finished")
    if skipped:
        sys.exit(1)  # An incomplete run must not look like a full pass to a script or CI job


if __name__ == "__main__":
    main()
