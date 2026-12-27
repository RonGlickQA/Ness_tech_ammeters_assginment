import json
import math
import platform
import secrets
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from Ammeters.client import request_current_from_ammeter
from ..utils.config import load_config
from ..utils.logger import get_logger

log = get_logger("framework")

# Set once, when the program starts: the ID of this execution, naming its saved run and, for a test run, its log file
CREATED = datetime.now()  # Local time, without a UTC offset
RUN_ID = f"{CREATED:%F_%H-%M-%S}_{secrets.token_hex(2)}"

SAMPLING_KEYS = ("measurements_count", "total_duration_seconds", "sampling_frequency_hz")
METRICS = {
    "mean": statistics.mean,
    "median": statistics.median,
    "std_dev": statistics.stdev,  # Sample standard deviation (n - 1)
    "min": min,
    "max": max,
}


def successful_readings(run: dict) -> list[float]:
    """The currents of the samples in a run that succeeded."""
    return [sample["current_a"] for sample in run["samples"] if sample["status"] == "ok"]


class AmmeterTestFramework:
    """The testing API: measure, sample, analyse, rank and archive ammeters, all driven by the config file."""
    def __init__(self, config_path: str = "config/config.yaml"):
        """Load the config file and set the folder for saved runs."""
        self.config = load_config(config_path)
        log.info(f"Configuration loaded from {config_path}")
        self.results_dir = Path(self.setting("result_management", "directory") or "results")

    def setting(self, *keys: str):
        """A nested config value, such as setting("testing", "sampling"); {} if it is missing or empty."""
        value = self.config
        for key in keys:
            value = (value or {}).get(key)
        return value or {}

    # --- Measuring ---

    def run_test(self, ammeter_type: str) -> dict:
        """
        Take one measurement from a configured ammeter.
        Every ammeter type returns a result with the same keys, for success and failure alike.
        """
        ammeters = self.setting("ammeters")
        if ammeter_type not in ammeters:
            raise ValueError(f"Unknown ammeter type '{ammeter_type}'. Configured: {list(ammeters)}")

        timestamp = datetime.now(timezone.utc).isoformat()
        current, error = self._read_current(ammeters[ammeter_type])
        if error:
            log.warning(f"{ammeter_type}: measurement failed: {error}")
        else:
            log.debug(f"{ammeter_type}: measured {current} A")
        return {
            "ammeter_type": ammeter_type,
            "status": "error" if error else "ok",
            "current_a": current,
            "timestamp": timestamp,
            "error": error,
        }

    @staticmethod
    def _read_current(settings: dict) -> tuple[float | None, str | None]:
        """Ask one ammeter for its current. Returns (current, None) or (None, reason for the failure)."""
        try:
            current = request_current_from_ammeter(settings["port"], settings["command"].encode("utf-8"))
        except (OSError, ValueError, OverflowError, TypeError) as error:  # The last two: an impossible port
            return None, f"{type(error).__name__}: {error}"
        if current is None:
            return None, "No data received (wrong command, or the device did not answer)"
        if not math.isfinite(current):  # float() also accepts "nan" and "inf"
            return None, f"Invalid reading: {current}"
        return current, None

    def run_sampling(self, ammeter_type: str) -> dict:
        """
        Sample one ammeter on a fixed schedule, using testing.sampling from the config.
        A failed measurement is kept in the samples and does not stop the run.
        """
        count, duration, frequency = self._resolve_sampling()
        log.info(f"{ammeter_type}: sampling started: {count} measurements at {frequency:g} Hz over {duration:g} s")

        samples = []
        start = time.perf_counter()
        for index in range(count):
            # Each sample is scheduled from the start time, so small delays do not accumulate
            scheduled = index / frequency
            time.sleep(max(0.0, start + scheduled - time.perf_counter()))
            offset = time.perf_counter() - start
            sample = self.run_test(ammeter_type)
            sample.update(scheduled_s=scheduled, offset_s=offset)
            samples.append(sample)

        failed = sum(sample["status"] != "ok" for sample in samples)
        log.info(f"{ammeter_type}: sampling finished: {count - failed} ok, {failed} failed")
        return {"ammeter_type": ammeter_type, **dict(zip(SAMPLING_KEYS, (count, duration, frequency))),
                "samples": samples}

    def _resolve_sampling(self) -> tuple[int, float, float]:
        """
        Return (count, duration, frequency). The config sets any two of them and
        the third is calculated (count = duration x frequency).
        """
        sampling = self.setting("testing", "sampling")
        count, duration, frequency = (sampling.get(key) for key in SAMPLING_KEYS)

        given = [value for value in (count, duration, frequency) if value is not None]
        if len(given) < 2:
            raise ValueError(f"Set at least two of {', '.join(SAMPLING_KEYS)}")
        if not all(isinstance(value, (int, float)) and 0 < value < math.inf for value in given):
            raise ValueError(f"Sampling values must be positive, finite numbers, got {given}")

        if count is None:
            count = duration * frequency
        elif duration is None:
            duration = count / frequency
        elif frequency is None:
            frequency = count / duration
        elif not math.isclose(count, duration * frequency):
            raise ValueError(f"Sampling settings disagree: {count} measurements != {duration} s x {frequency} Hz")

        if round(count) < 1 or not math.isclose(count, round(count)):
            raise ValueError(f"The number of measurements must be a whole number, got {count}")
        return round(count), duration, frequency

    # --- Analysing ---

    def selected_metrics(self) -> list[str]:
        """The statistics chosen by analysis.statistical_metrics (all if empty). ValueError for an unknown name.
        main.py calls it before sampling, so a typo in the config is found at once, not after the measurements."""
        selected = self.setting("analysis", "statistical_metrics") or list(METRICS)
        unknown = [name for name in selected if name not in METRICS]
        if unknown:
            raise ValueError(f"Unknown statistical metrics {unknown}. Available: {list(METRICS)}")
        return selected

    def analyze(self, run: dict) -> dict:
        """
        Statistics for the successful samples of a run_sampling result.
        analysis.statistical_metrics selects them (all if empty). A metric without enough data is None.
        """
        selected = self.selected_metrics()
        values = successful_readings(run)
        metrics = {}
        for name in selected:
            needed = 2 if name == "std_dev" else 1
            metrics[name] = METRICS[name](values) if len(values) >= needed else None

        return {
            "ammeter_type": run["ammeter_type"],
            "samples_used": len(values),
            "samples_failed": len(run["samples"]) - len(values),
            "metrics": metrics,
        }

    def compare_ammeters(self, runs: list[dict]) -> dict:
        """
        Rank ammeters by consistency: standard deviation / |mean| of the successful samples, lowest first.
        It has no unit, so ammeters with very different current ranges can be compared.
        This is precision, not accuracy: accuracy needs a known reference current.
        """
        ranking = []
        for run in runs:
            values = successful_readings(run)
            spread = None
            if len(values) >= 2 and statistics.mean(values) != 0:
                spread = statistics.stdev(values) / abs(statistics.mean(values))
            ranking.append({
                "ammeter_type": run["ammeter_type"],
                "relative_spread": spread,
                "samples_used": len(values),
                "samples_failed": len(run["samples"]) - len(values),
            })

        # Ammeters without enough readings go last
        ranking.sort(key=lambda entry: (entry["relative_spread"] is None, entry["relative_spread"] or 0.0))
        log.info(f"Consistency ranking: {', '.join(entry['ammeter_type'] for entry in ranking)}")
        has_best = bool(ranking) and ranking[0]["relative_spread"] is not None
        return {"ranking": ranking, "most_consistent": ranking[0]["ammeter_type"] if has_best else None}

    # --- Archiving ---

    def save_results(self, runs: list[dict], skipped: dict[str, str] | None = None) -> str:
        """
        Archive run_sampling results, with their statistics and metadata, in one JSON file.
        Returns the unique ID of the test run: RUN_ID, with _02, _03, ... if this execution saves again.
        skipped names the ammeters that could not be tested, with the reason.
        """
        run_id, number = RUN_ID, 1
        while (self.results_dir / f"{run_id}.json").exists():
            number += 1
            run_id = f"{RUN_ID}_{number:02d}"
        record = {
            "run_id": run_id,
            "metadata": {
                "created": CREATED.isoformat(),
                "python_version": platform.python_version(),
                "operating_system": platform.platform(),
                "sampling": self.setting("testing", "sampling"),
                "ammeters": self.setting("ammeters"),
                "error_simulation": self.setting("error_simulation"),  # Marks runs with injected errors
            },
            "ammeters": {run["ammeter_type"]: {**run, "analysis": self.analyze(run)} for run in runs},
        }
        if skipped:
            record["metadata"]["skipped"] = skipped  # Marks an incomplete run
        text = json.dumps(record, indent=2, allow_nan=False)  # Fail before creating the file

        self.results_dir.mkdir(parents=True, exist_ok=True)
        with open(self.results_dir / f"{run_id}.json", "x", encoding="utf-8") as file:  # "x" never overwrites
            file.write(text)
        for name, saved in record["ammeters"].items():
            log.info(f"{name}: statistics {saved['analysis']['metrics']}")
        log.info(f"Saved run {run_id} to {self.results_dir}")
        return run_id

    def list_results(self) -> list[dict]:
        """Summaries of all saved runs, oldest first. A damaged file is listed with its error."""
        summaries = []
        for path in self.results_dir.glob("*.json"):
            summary = {"run_id": path.stem, "created": None, "ammeters": [], "error": None}
            try:
                record = self.load_results(path.stem)
                created = record["metadata"]["created"]
                datetime.fromisoformat(created)  # Sorting needs a real time; anything else means a damaged file
                summary.update(created=created, ammeters=list(record["ammeters"]))
            except (OSError, ValueError, KeyError, TypeError) as error:
                summary["error"] = f"{type(error).__name__}: {error}"
                log.warning(f"Saved run {path.stem} cannot be read: {summary['error']}")
            summaries.append(summary)
        log.info(f"Listed {len(summaries)} saved runs in {self.results_dir}")
        # By full creation time: two IDs from the same second differ only in their random part
        # Compared as moments, not as text: the UTC offset changes with daylight saving time
        return sorted(summaries, key=lambda summary: (
            datetime.fromisoformat(summary["created"]).timestamp() if summary["created"] else 0, summary["run_id"]))

    def load_results(self, run_id: str) -> dict:
        """Return one saved run. Raises ValueError if the ID is unknown or the file is damaged."""
        path = self.results_dir / f"{run_id}.json"
        if Path(run_id).name != run_id or not path.is_file():
            raise ValueError(f"No saved run with ID '{run_id}' in '{self.results_dir}'")
        try:
            with open(path, encoding="utf-8") as file:
                record = json.load(file)
        except json.JSONDecodeError as error:
            raise ValueError(f"Saved run '{run_id}' is damaged: {error}") from error
        if not isinstance(record, dict) or not isinstance(record.get("ammeters"), dict):
            raise ValueError(f"Saved run '{run_id}' is damaged: it is not a test result")
        log.debug(f"Loaded saved run {run_id}")
        return record

    def compare_results(self, first_id: str, second_id: str) -> dict:
        """Compare the statistics of two saved runs, for every ammeter present in both."""
        first = self.load_results(first_id)["ammeters"]
        second = self.load_results(second_id)["ammeters"]
        common = [name for name in first if name in second]

        ammeters = {}
        for name in common:
            before = first[name]["analysis"]["metrics"]
            after = second[name]["analysis"]["metrics"]
            ammeters[name] = {}
            for metric in {**before, **after}:
                old, new = before.get(metric), after.get(metric)
                change = None if old is None or new is None else new - old
                ammeters[name][metric] = {"first": old, "second": new, "change": change}

        log.info(f"Compared saved runs {first_id} and {second_id}")
        return {
            "same_sampling": all(first[name][key] == second[name][key] for name in common for key in SAMPLING_KEYS),
            "ammeters": ammeters,
            "not_in_both": sorted(set(first) ^ set(second)),
        }
