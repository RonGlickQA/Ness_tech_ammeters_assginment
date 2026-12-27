import logging
import os
import threading

LOGGER_NAME = "ammeter"  # Parent of every logger in the project

# Without a TestLogger (for example when the framework is imported elsewhere) nothing is written or printed
logging.getLogger(LOGGER_NAME).addHandler(logging.NullHandler())


def get_logger(part: str) -> logging.Logger:
    """The logger for one part of the project. Its messages go to the file opened by TestLogger."""
    return logging.getLogger(f"{LOGGER_NAME}.{part}")


class TestLogger:
    """The log file of one execution: results/logs/{run_id}_{test_name}.log."""
    def __init__(self, test_name: str, run_id: str):
        """Create the log file for this execution; run_id is the start of its name."""
        self._test_name = test_name
        self._run_id = run_id  # The start of the file name, chosen by main()
        self.log_file = None
        self.logger = self._setup_logger()

    def _setup_logger(self) -> logging.Logger:
        """Create the log folder and attach this execution's log file, with a time, level and part name on each line."""
        log_dir = "results/logs"
        os.makedirs(log_dir, exist_ok=True)

        self.log_file = f"{log_dir}/{self._run_id}_{self._test_name}.log"  # The ID, then the command

        logger = logging.getLogger(LOGGER_NAME)
        logger.setLevel(logging.DEBUG)
        logger.propagate = False  # The file only; the console output stays as it is
        handler = logging.FileHandler(self.log_file, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
        logger.addHandler(handler)

        return logger

    def info(self, message: str):
        """Write an INFO line."""
        self.logger.info(message)

    def error(self, message: str):
        """Write an ERROR line."""
        self.logger.error(message)

    def debug(self, message: str):
        """Write a DEBUG line."""
        self.logger.debug(message)

    def warning(self, message: str):
        """Write a WARNING line."""
        self.logger.warning(message)

    def exception(self, message: str):
        """Log an error together with the traceback of the exception being handled."""
        self.logger.exception(message)


def log_thread_error(failure):
    """Record a crash inside an emulator thread in the log, then report it as usual."""
    get_logger("main").error("A thread stopped with an unexpected error",
                             exc_info=(failure.exc_type, failure.exc_value, failure.exc_traceback))
    threading.__excepthook__(failure)
