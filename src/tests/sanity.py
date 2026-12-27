"""
Sanity: the configured (valid) ports and the data that comes back from them, and that the program runs at all.
Each test names the part of ammeter-test-specification.md that it checks.
The helpers are in src/utils/test_helpers.py and the fixtures in src/tests/conftest.py.

Run from the project root:  python -m pytest -v src/tests/sanity.py
Ports: an ammeter, real or stand-in, only ever uses the ports in config.yaml (5000-5002). So main.py must not
be running, and only one test run can use this computer at a time.
Each test writes results/logs/{name}.log with its steps (see conftest.py).
"""
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # So that the file also runs directly

from src.testing.test_framework import AmmeterTestFramework, successful_readings  # noqa: E402
from src.utils.Utils import show_comparison, show_saved_runs, start_emulators  # noqa: E402
from src.utils.test_helpers import (  # noqa: E402
    AMMETERS, EXPECTED_RANGES, RESULT_FIELDS, ROOT, SAMPLES, copy_project, known_run, log, make_framework,
    run_main,
)


# ---------------------------------------------------------------------------------------------------------------------
# The configured ports: spec 1 (Unified Measurement API) and 2 (Measurement Sampling)

# Spec: Before You Start > "make the main.py script work and return data from the ammeters"
# Spec: 1. Unified Measurement API > "Work with multiple ammeter types (Greenlee, ENTES, CIRCUTOR)"
def test_every_configured_port_is_ready(step):
    """Starting the emulators opens every port of the config, with none skipped."""
    framework = make_framework()
    with step("all configured ports are open"):
        ready, skipped = start_emulators(framework)
        log.debug(f"ready: {ready}, skipped: {skipped}")
        assert skipped == {}, "a port is busy: stop main.py or the program using it"
        assert sorted(ready) == sorted(EXPECTED_RANGES)


# Spec: 1. Unified Measurement API > "Work with multiple ammeter types (Greenlee, ENTES, CIRCUTOR)"
# Spec: Technical Constraints > "if you get an error in the code, please fix it"
def test_each_ammeter_returns_a_valid_reading(emulators, step, subtests):
    """Each ammeter answers with an 'ok' reading inside the range of its formula."""
    for name, (low, high) in EXPECTED_RANGES.items():
        with subtests.test(name), step(f"read {name}, expect {low}-{high} A"):
            result = emulators.run_test(name)
            log.debug(f"result: {result}")
            assert (result["status"], result["error"]) == ("ok", None)
            assert isinstance(result["current_a"], float)
            assert low <= result["current_a"] <= high, f"{result['current_a']} A is out of range"


# Spec: 1. Unified Measurement API > "Provide consistent result reporting"
def test_every_ammeter_reports_the_same_fields(emulators, step, subtests):
    """Every ammeter's result has the same five fields, with a timestamp that has a time zone."""
    for name in AMMETERS:
        with subtests.test(name), step(f"check the result fields of {name}"):
            result = emulators.run_test(name)
            log.debug(f"fields: {sorted(result)}")
            assert set(result) == RESULT_FIELDS
            assert result["ammeter_type"] == name
            assert datetime.fromisoformat(result["timestamp"]).tzinfo is not None


# Spec: 2. Measurement Sampling > "Ensure precise timing and data collection"
# Spec: 3. Result Analysis > "Mean current", "Median current", "Standard deviation", "Minimum and maximum values"
def test_sampling_gives_valid_readings_and_statistics(emulators, step, subtests):
    """Each ammeter gives all its sampled readings in range, and min <= median, mean <= max."""
    for name, (low, high) in EXPECTED_RANGES.items():
        with subtests.test(name):
            with step(f"sample {name} {SAMPLES} times"):
                run = emulators.run_sampling(name)
                readings = successful_readings(run)
                log.debug(f"readings (A): {readings}")
                assert len(readings) == SAMPLES
                assert all(low <= current <= high for current in readings), readings
            with step(f"check the statistics of {name}"):
                metrics = emulators.analyze(run)["metrics"]
                log.debug(f"metrics: {metrics}")
                assert metrics["min"] <= metrics["median"] <= metrics["max"], metrics
                assert metrics["min"] <= metrics["mean"] <= metrics["max"], metrics

# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
def test_no_runs_empty_list(archive, step, capsys, tmp_path):
    """An archive with no run lists as empty, --list says so, and looking does not create the folder."""
    with step("list an archive that holds no run"):
        assert archive.list_results() == []
    with step("--list says that there are no saved runs"):
        show_saved_runs(archive)
        shown = capsys.readouterr().out
        log.debug(f"--list printed: {shown!r}")
        assert shown.startswith("No saved runs in")
    with step("a results folder that was never created is an empty history too"):
        archive.results_dir = tmp_path / "never_created"
        assert archive.list_results() == []
        assert not archive.results_dir.exists()  # Looking at the history does not create the folder

# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
def test_list_runs_count(archive, step, capsys):
    """Three saved runs are listed as three, and --list prints one line, starting with the ID, for each."""
    with step("save three runs"):
        ids = [archive.save_results([known_run("greenlee", 1.0, 2.0)]) for _ in range(3)]
        log.debug(f"IDs: {ids}")
    with step("list_results returns three summaries, one per saved run"):
        listed = archive.list_results()
        assert len(listed) == 3
        assert [summary["run_id"] for summary in listed] == ids
        assert all(summary["error"] is None and summary["ammeters"] == ["greenlee"] for summary in listed)
    with step("--list prints one line per run, starting with its ID"):
        show_saved_runs(archive)
        lines = capsys.readouterr().out.splitlines()
        log.debug(f"--list printed: {lines}")
        assert [line.split()[0] for line in lines] == ids


# Spec: 4. Result Management > "Create a robust result archiving system"
# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
def test_a_saved_run_reads_back_unchanged(emulators, tmp_path, step):
    """A run that is saved and loaded again has exactly the samples it was saved with."""
    emulators.results_dir = tmp_path  # Your results folder gets no result file
    with step("sample greenlee and save the run"):
        run = emulators.run_sampling("greenlee")
        run_id = emulators.save_results([run])
        log.debug(f"saved as {run_id} in {tmp_path}")
    with step("load the run and compare the samples"):
        saved = emulators.load_results(run_id)["ammeters"]["greenlee"]
        assert saved["samples"] == run["samples"]

# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
# Spec: 3. Result Analysis > "Mean current", "Median current", "Standard deviation", "Minimum and maximum values"
def test_compare_two_runs(archive, step, capsys):
    """Two saved runs are compared on all five statistics, each with both values and the change."""
    with step("save a run and a second run with doubled readings"):
        first = archive.save_results([known_run("greenlee", 1.0, 3.0)])
        second = archive.save_results([known_run("greenlee", 2.0, 6.0)])
    with step("every statistic shows its value in both runs and the change"):
        metrics = archive.compare_results(first, second)["ammeters"]["greenlee"]
        log.debug(f"comparison: {metrics}")
        root2 = 2 ** 0.5  # The sample standard deviation of 1, 3 is the square root of 2; of 2, 6 it is twice that
        expected = {"mean": (2.0, 4.0), "median": (2.0, 4.0), "std_dev": (root2, 2 * root2),
                    "min": (1.0, 2.0), "max": (3.0, 6.0)}
        assert list(metrics) == list(expected)
        for name, (old, new) in expected.items():
            assert metrics[name] == pytest.approx({"first": old, "second": new, "change": new - old}), name
    with step("--compare prints the five statistics"):
        show_comparison(archive, first, second)
        shown = capsys.readouterr().out
        assert shown.count("->") == 5
        assert "Warning" not in shown  # Same sampling settings


# ---------------------------------------------------------------------------------------------------------------------
# Spec "Before You Start": main.py works and returns data from the ammeters

# Spec: Before You Start > "make the main.py script work and return data from the ammeters"
# Spec: 4. Result Management > "Create a robust result archiving system"
def test_main_returns_data_from_all_ammeters_and_saves_the_run(tmp_path, step):
    """main.py, run on a copy of the project, reads every ammeter, saves one run and one log."""
    with step("copy the project and run main.py"):
        copy_project(tmp_path)
        done = run_main(tmp_path)
        assert done.returncode == 0, done.stderr
        assert "Traceback" not in done.stderr
    with step("check the data, the result file and the log"):
        assert done.stdout.count(f"{SAMPLES}/{SAMPLES} ok") == len(EXPECTED_RANGES)
        assert len(list(tmp_path.glob("results/*.json"))) == 1
        assert len(list(tmp_path.glob("results/logs/*_test.log"))) == 1


# ---------------------------------------------------------------------------------------------------------------------
# More of the specification, with valid ports and data

# Spec: 2. Measurement Sampling > "Number of measurements"
# Spec: 2. Measurement Sampling > "Total test duration"
# Spec: 2. Measurement Sampling > "Sampling frequency"
# Spec: 2. Measurement Sampling > "Ensure precise timing and data collection"
@pytest.mark.parametrize("count, frequency", [(1, 20), (7, 10), (25, 50)])
def test_sampling_follows_the_configured_count_and_frequency(emulators, monkeypatch, step, count, frequency):
    """Spec 2: the number of measurements, the duration and the frequency are configurable."""
    monkeypatch.setitem(emulators.config["testing"], "sampling",
                        {"measurements_count": count, "sampling_frequency_hz": frequency})
    with step(f"take {count} samples at {frequency} Hz"):
        started = time.perf_counter()
        run = emulators.run_sampling("greenlee")
        elapsed = time.perf_counter() - started
        log.debug(f"{len(run['samples'])} samples in {elapsed:.3f} s")
        assert len(run["samples"]) == count
        assert run["total_duration_seconds"] == pytest.approx(count / frequency)
        assert [sample["scheduled_s"] for sample in run["samples"]] == [index / frequency for index in range(count)]
        assert elapsed >= (count - 1) / frequency - 0.02  # The last sample is not taken early


# Spec: 1. Unified Measurement API > "Provide consistent result reporting"
# Spec: 2. Measurement Sampling > "Ensure precise timing and data collection"
@pytest.mark.parametrize("name", AMMETERS)
def test_every_sample_has_the_same_fields_and_a_later_time(emulators, step, name):
    """Spec 1 (consistent result reporting) and 2 (data collection)."""
    with step(f"sample {name} and check each record"):
        samples = emulators.run_sampling(name)["samples"]
        log.debug(f"first sample: {samples[0]}")
        assert all(set(sample) == RESULT_FIELDS | {"scheduled_s", "offset_s"} for sample in samples)
        times = [datetime.fromisoformat(sample["timestamp"]) for sample in samples]
        assert times == sorted(times)


# Spec: 1. Unified Measurement API > "Work with multiple ammeter types (Greenlee, ENTES, CIRCUTOR)"
# Spec: Evaluation Criteria > "2. Flexibility of the testing framework"
# Spec: Evaluation Criteria > "5. Potential for extension and reuse"
# Spec: Bonus Challenges > "Create a configuration-driven testing approach"
def test_a_new_ammeter_needs_only_a_config_entry(stand_in, step):
    """Criteria 2 and 5 (flexibility, extension): the framework measures any device that is in the config."""
    framework = make_framework()
    framework.config["ammeters"]["lab_meter"] = {"port": stand_in(b"1.25"), "command": "READ"}
    with step("measure, sample and analyse the new ammeter"):
        assert framework.run_test("lab_meter")["current_a"] == 1.25
        analysis = framework.analyze(framework.run_sampling("lab_meter"))
        log.debug(f"analysis: {analysis}")
        assert (analysis["samples_used"], analysis["metrics"]["mean"]) == (SAMPLES, 1.25)


# Spec: Bonus Challenges > "Create a configuration-driven testing approach"
def test_the_settings_come_from_the_yaml_file(tmp_path, stand_in, step):
    """Bonus: configuration-driven testing."""
    config = {
        "testing": {"sampling": {"measurements_count": 3, "sampling_frequency_hz": 30}},
        "ammeters": {"bench": {"port": stand_in(b"2.5"), "command": "READ"}},
        "analysis": {"statistical_metrics": ["max"]},
        "result_management": {"directory": str(tmp_path / "archive")},
    }
    path = tmp_path / "bench.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    with step("load a config file of our own and run with it"):
        framework = AmmeterTestFramework(str(path))
        run = framework.run_sampling("bench")
        run_id = framework.save_results([run])
        log.debug(f"saved {run_id}")
        assert len(run["samples"]) == 3
        assert framework.analyze(run)["metrics"] == {"max": 2.5}
        assert (tmp_path / "archive" / f"{run_id}.json").is_file()


# Spec: Technical Constraints > "Minimize external library dependencies"
def test_measuring_does_not_load_the_charting_library(step):
    """Technical constraint: minimize external libraries. matplotlib is only needed for --plot."""
    code = "import sys, src.testing.test_framework, src.utils.Utils; print('matplotlib' in sys.modules)"
    with step("import the framework in a new Python and look for matplotlib"):
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
        log.debug(f"exit code {done.returncode}: {done.stdout}{done.stderr}")
        assert (done.returncode, done.stdout.strip()) == (0, "False")


# Spec: Evaluation Criteria > "4. Clear and informative result reporting"
# Spec: 3. Result Analysis > "Mean current", "Median current", "Standard deviation", "Minimum and maximum values"
# Spec: 5. Accuracy Assessment, bonus > "Identify most reliable measurement method"
def test_main_reports_statistics_and_a_ranking_for_every_ammeter(tmp_path, step):
    """Criterion 4 (clear and informative result reporting)."""
    with step("run main.py on a copy of the project"):
        copy_project(tmp_path)
        done = run_main(tmp_path)
        assert done.returncode == 0, done.stderr
    with step("the report names each ammeter, its statistics and its place"):
        for name in AMMETERS:
            assert f"  {name}" in done.stdout
        assert done.stdout.count("statistics (A): mean") == len(AMMETERS)
        assert all(f"  {place}. " in done.stdout for place in (1, 2, 3))


if __name__ == "__main__":
    sys.exit(pytest.main(["-v", __file__]))
