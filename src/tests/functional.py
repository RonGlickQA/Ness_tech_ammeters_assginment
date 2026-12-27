"""
Functional: what the framework does, grouped by the parts of ammeter-test-specification.md,
and busy ports: an ammeter whose port is taken is skipped, and the others are still tested.

Run from the project root:  python -m pytest -v src/tests/functional.py
Each test writes results/logs/{name}.log with its steps (see conftest.py).
"""
import json
import platform
import statistics
import struct
import sys
from pathlib import Path
import time

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # So that the file also runs directly

from src.testing.test_framework import METRICS, successful_readings  # noqa: E402
from src.utils.Utils import plot_run, run_tests, show_comparison, start_emulators  # noqa: E402
from src.utils.test_helpers import (  # noqa: E402
    MATPLOTLIB, NAMES, PORTS, SOME_BUSY, another_program_on, assert_only_free_ports_are_tested, copy_project,
    known_run, log, make_framework, run_main, running_framework,
)


# ---------------------------------------------------------------------------------------------------------------------
# Spec 2: configurable number of measurements, duration and frequency, with precise timing

# Spec: 2. Measurement Sampling > "Number of measurements"
# Spec: 2. Measurement Sampling > "Total test duration"
# Spec: 2. Measurement Sampling > "Sampling frequency"
def test_any_two_settings_give_the_third(step, subtests):
    """Any two of count, duration and frequency give the third, whichever one is left out."""
    values = {"measurements_count": 10, "total_duration_seconds": 0.5, "sampling_frequency_hz": 20}
    with step("start the emulators"):
        framework = running_framework()
    for left_out in values:
        with subtests.test(left_out=left_out), step(f"sample without setting {left_out}"):
            framework.config["testing"]["sampling"] = {k: v for k, v in values.items() if k != left_out}
            run = framework.run_sampling("greenlee")
            log.debug(f"used: {({key: run[key] for key in values})}")
            assert len(run["samples"]) == 10
            assert {key: run[key] for key in values} == values


# Spec: 2. Measurement Sampling > "Sampling frequency"
# Spec: 2. Measurement Sampling > "Ensure precise timing and data collection"
def test_each_measurement_is_taken_on_schedule(step):
    """Each of 20 samples at 20 Hz starts within 0.1 s of its scheduled time."""
    with step("sample entes 20 times at 20 Hz"):
        framework = running_framework()
        framework.config["testing"]["sampling"] = {"measurements_count": 20, "sampling_frequency_hz": 20}
        samples = framework.run_sampling("entes")["samples"]
    with step("each sample is taken within 0.1 s of its time"):
        delays = [sample["offset_s"] - sample["scheduled_s"] for sample in samples]
        log.debug(f"largest delay: {max(delays) * 1000:.1f} ms")
        assert [sample["scheduled_s"] for sample in samples] == [index / 20 for index in range(20)]
        for sample in samples:
            assert sample["offset_s"] == pytest.approx(sample["scheduled_s"], abs=0.1)


# Spec: 2. Measurement Sampling > "Ensure precise timing and data collection"
def test_one_slow_sample_does_not_delay_the_rest(emulators, monkeypatch, step):
    """Precise timing: each sample is scheduled from the start, so delays do not add up."""
    real = emulators.run_test

    def slow_first_time(name, calls=[]):
        """Delay only the first sample by 0.12 s, then measure as usual."""
        calls.append(name)
        if len(calls) == 1:
            log.warning("On purpose: the first sample takes 0.12 s longer")
            time.sleep(0.12)
        return real(name)

    monkeypatch.setattr(emulators, "run_test", slow_first_time)
    monkeypatch.setitem(emulators.config["testing"], "sampling",
                        {"measurements_count": 10, "sampling_frequency_hz": 20})
    with step("sample 10 times at 20 Hz with a slow first sample"):
        late = [s["offset_s"] - s["scheduled_s"] for s in emulators.run_sampling("greenlee")["samples"]]
        log.debug(f"delays (ms): {[round(value * 1000) for value in late]}")
        assert late[1] > 0.05  # The next sample waits for the slow one
        assert late[-1] < 0.05  # and the schedule is met again later


# ---------------------------------------------------------------------------------------------------------------------
# Spec 3: mean, median, standard deviation, minimum and maximum

# Spec: 3. Result Analysis > "Mean current", "Median current", "Standard deviation", "Minimum and maximum values"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_statistics_of_known_readings_and_failures_left_out(step):
    """The five statistics of known readings are right, and failed readings are left out and counted."""
    with step("analyse the readings 1, 2, failed, 3, 4, 10"):
        analysis = make_framework().analyze(known_run("greenlee", 1.0, 2.0, None, 3.0, 4.0, 10.0))
        log.debug(f"analysis: {analysis}")
    with step("compare each statistic with its known value"):
        assert (analysis["samples_used"], analysis["samples_failed"]) == (5, 1)
        expected = {"mean": 4.0, "median": 3.0, "std_dev": 12.5 ** 0.5, "min": 1.0, "max": 10.0}
        assert analysis["metrics"] == pytest.approx(expected)


# Spec: 3. Result Analysis > "Statistical metrics" chosen by the config
# Spec: Bonus Challenges > "Create a configuration-driven testing approach"
def test_the_config_chooses_the_statistics(step):
    """Only the statistics listed in the config are calculated."""
    with step("choose only max and mean"):
        framework = make_framework()
        framework.config["analysis"]["statistical_metrics"] = ["max", "mean"]
        metrics = framework.analyze(known_run("greenlee", 1.0, 3.0))["metrics"]
        log.debug(f"metrics: {metrics}")
        assert metrics == {"max": 3.0, "mean": 2.0}


# Spec: 3. Result Analysis > "Standard deviation"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_too_few_readings_give_no_value_instead_of_an_error(step):
    """One reading has no standard deviation, and no successful reading has no statistics: None, not an error."""
    with step("analyse one reading"):
        one = make_framework().analyze(known_run("greenlee", 5.0))["metrics"]
        log.debug(f"metrics: {one}")
        assert (one["mean"], one["std_dev"]) == (5.0, None)
    with step("analyse no successful reading"):
        none = make_framework().analyze(known_run("greenlee", None))["metrics"]
        log.debug(f"metrics: {none}")
        assert set(none.values()) == {None}


@pytest.mark.parametrize("readings, mean, median, std_dev, low, high", [
    ((1.0, 2.0, 3.0, 4.0), 2.5, 2.5, statistics.stdev([1, 2, 3, 4]), 1.0, 4.0),
    ((5.0, 5.0, 5.0, 5.0), 5.0, 5.0, 0.0, 5.0, 5.0),
    ((10.0, 1.0, 7.0), 6.0, 7.0, 21 ** 0.5, 1.0, 10.0),
], ids=["even-count", "identical", "unsorted"])
# Spec: 3. Result Analysis > "Mean current", "Median current", "Standard deviation", "Minimum and maximum values"
def test_statistics_for_more_data_sets(step, readings, mean, median, std_dev, low, high):
    """The five statistics are right for an even count, identical readings and unsorted readings."""
    with step(f"analyse {readings}"):
        metrics = make_framework().analyze(known_run("greenlee", *readings))["metrics"]
        log.debug(f"metrics: {metrics}")
        assert metrics == pytest.approx({"mean": mean, "median": median, "std_dev": std_dev, "min": low, "max": high})


# Spec: 3. Result Analysis, bonus > "Visualization of measurement data"
def test_a_saved_run_is_drawn_as_an_image(archive, step):
    """Bonus: visualization of measurement data."""
    with step("save a run and plot it"):
        if not MATPLOTLIB:
            pytest.skip("charts need matplotlib")  # step() logs this as a warning
        runs = [known_run("greenlee", 1.0, None, 3.0), known_run("entes", 10.0, 11.0, 12.0)]
        run_id = archive.save_results(runs)
        plot_run(archive, run_id)
    with step("the chart is a PNG image"):
        assert (archive.results_dir / f"{run_id}.png").read_bytes()[:4] == b"\x89PNG"


# ---------------------------------------------------------------------------------------------------------------------
# Spec 4: unique identification, metadata, retrieval and comparison of historical results

# Spec: 3. Result Analysis, bonus > "Visualization of measurement data"
# Spec: Bonus Challenges > "Add advanced visualization techniques"
# Spec: Bonus Challenges > "Create a configuration-driven testing approach"
def test_a_saved_run_is_drawn_as_a_histogram_per_ammeter(archive, step, subtests):
    """A saved run is drawn as a histogram with one panel per ammeter, also for odd data; plot_types picks them."""
    cases = {
        "ordinary readings": [known_run("greenlee", 1.0, 2.0, 2.5, 3.0, 9.0), known_run("entes", 10.0, 11.0, 12.0)],
        "a spike, which needs a log scale": [known_run("greenlee", 0.10, 0.12, 0.11, 0.10, 30.0)],
        "identical readings": [known_run("greenlee", 5.0, 5.0, 5.0)],
        "failed readings and an ammeter with none": [known_run("greenlee", 1.0, None, 3.0),
                                                     known_run("entes", None, None)],
    }
    with step("charts need matplotlib"):
        if not MATPLOTLIB:
            pytest.skip("charts need matplotlib")  # step() logs this as a warning
    archive.config["analysis"]["visualization"] = {"enabled": True, "plot_types": ["histogram"]}
    for case, runs in cases.items():
        with subtests.test(case), step(f"plot a run with {case}"):
            run_id = archive.save_results(runs)
            plot_run(archive, run_id)
            chart = archive.results_dir / f"{run_id}_histogram.png"
            data = chart.read_bytes()
            width, height = struct.unpack(">II", data[16:24])  # The size follows the PNG signature
            log.debug(f"{chart.name}: {len(data)} bytes, {width} x {height} pixels")
            assert data[:8] == b"\x89PNG\r\n\x1a\n"
            assert (width, height) == (1000, 300 * len(runs))  # One panel per ammeter
            assert not (archive.results_dir / f"{run_id}.png").exists()  # Only the type that was asked for
    with step("both plot types give two images with the names of their types"):
        archive.config["analysis"]["visualization"]["plot_types"] = ["time_series", "histogram"]
        run_id = archive.save_results(cases["ordinary readings"])
        plot_run(archive, run_id)
        assert sorted(path.name for path in archive.results_dir.glob(f"{run_id}*.png")) == [
            f"{run_id}.png", f"{run_id}_histogram.png"]


# Spec: 4. Result Management > "Unique identification for each test run"
def test_every_saved_run_gets_its_own_id(archive, step):
    """Three saves give three different IDs and three files."""
    with step("save three runs"):
        ids = [archive.save_results([known_run("greenlee", 1.0, 2.0)]) for _ in range(3)]
        log.debug(f"IDs: {ids}")
    with step("three different IDs and three files"):
        assert len(set(ids)) == 3
        assert len(list(archive.results_dir.glob("*.json"))) == 3

# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
def test_list_added_run(archive, step):
    """A run that is saved joins the end of the list, and the earlier entries stay as they were."""
    with step("save two runs and list them"):
        first, second = (archive.save_results([known_run("greenlee", 1.0, 2.0)]) for _ in range(2))
        before = archive.list_results()
        assert [summary["run_id"] for summary in before] == [first, second]
    with step("save a third run: the list grows by one and the new run comes last"):
        third = archive.save_results([known_run("entes", 10.0, 12.0)])
        after = archive.list_results()
        log.debug(f"listed: {[summary['run_id'] for summary in after]}")
        assert [summary["run_id"] for summary in after] == [first, second, third]
        assert after[:2] == before  # The earlier runs are listed as they were
        assert after[2]["ammeters"] == ["entes"]


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_list_deleted_run(archive, step):
    """A run whose file is deleted leaves the list, and cannot be loaded or compared; the others still work."""
    with step("save three runs"):
        first, second, third = (archive.save_results([known_run("greenlee", 1.0, 2.0)]) for _ in range(3))
    with step("delete the middle run's file: it leaves the list and the other two stay"):
        (archive.results_dir / f"{second}.json").unlink()
        listed = [summary["run_id"] for summary in archive.list_results()]
        log.debug(f"listed: {listed}")
        assert listed == [first, third]
    with step("the deleted run cannot be loaded or compared, and the message says so"):
        with pytest.raises(ValueError, match="No saved run with ID"):
            archive.load_results(second)
        with pytest.raises(SystemExit) as stop:
            show_comparison(archive, first, second)
        log.debug(f"stopped with: {stop.value.code}")
        assert "Cannot compare" in stop.value.code and second in stop.value.code
    with step("the runs that are left still load and compare"):
        assert archive.compare_results(first, third)["not_in_both"] == []


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
# Spec: 1. Unified Measurement API > "Work with multiple ammeter types (Greenlee, ENTES, CIRCUTOR)"
def test_compare_missing_ammeter(archive, step, capsys):
    """An ammeter that is in only one of two runs is named, not compared, whichever run comes first."""
    with step("save a run of greenlee and entes, and a run of greenlee only"):
        both = archive.save_results([known_run("greenlee", 1.0, 3.0), known_run("entes", 10.0, 20.0)])
        only_greenlee = archive.save_results([known_run("greenlee", 2.0, 6.0)])
    with step("only greenlee is compared and entes is named as missing from one run"):
        comparison = archive.compare_results(both, only_greenlee)
        log.debug(f"comparison: {comparison}")
        assert list(comparison["ammeters"]) == ["greenlee"]
        assert comparison["not_in_both"] == ["entes"]
    with step("the order of the two runs does not change which ammeter is missing"):
        assert archive.compare_results(only_greenlee, both)["not_in_both"] == ["entes"]
    with step("--compare prints the comparison of greenlee and names entes"):
        show_comparison(archive, both, only_greenlee)
        shown = capsys.readouterr().out
        assert shown.count("->") == 5  # Five statistics, of greenlee only
        assert "Only in one run: entes" in shown


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
def test_compare_identical_run(archive, step, capsys):
    """Comparing a run with itself, or with a copy of it, shows a change of zero for every statistic."""
    run = known_run("greenlee", 1.0, 2.0, 4.0, 5.0)
    with step("compare a saved run with itself"):
        run_id = archive.save_results([run])
        comparison = archive.compare_results(run_id, run_id)
        log.debug(f"comparison: {comparison}")
        assert comparison["same_sampling"] is True
        assert comparison["not_in_both"] == []
        assert list(comparison["ammeters"]["greenlee"]) == list(METRICS)
        for name, values in comparison["ammeters"]["greenlee"].items():
            assert values["first"] == values["second"] and values["change"] == 0, name
    with step("compare two separate saves of the same readings"):
        twin = archive.save_results([run])
        assert twin != run_id  # A second ID, so this is a different run with the same data
        changes = archive.compare_results(run_id, twin)["ammeters"]["greenlee"]
        assert {name: values["change"] for name, values in changes.items()} == dict.fromkeys(METRICS, 0)
    with step("--compare prints a change of zero for every statistic"):
        show_comparison(archive, run_id, run_id)
        shown = capsys.readouterr().out
        assert shown.count("change 0.0000") == 5
        assert "Warning" not in shown


# Spec: 4. Result Management > "Create a robust result archiving system"
def test_saving_again_never_changes_an_earlier_run(archive, step):
    """Saving another run leaves the file of an earlier run byte for byte the same."""
    with step("save a run, then another one"):
        first = archive.results_dir / f"{archive.save_results([known_run('greenlee', 1.0, 2.0)])}.json"
        before = first.read_bytes()
        archive.save_results([known_run("greenlee", 9.0, 9.0)])
        assert first.read_bytes() == before


# Spec: 4. Result Management > "Metadata storage"
def test_the_metadata_describes_the_run(archive, step):
    """A saved run holds its creation time, Python version, system, settings and the analysis."""
    with step("save a run and load it"):
        record = archive.load_results(archive.save_results([known_run("greenlee", 1.0, 2.0)]))
        log.debug(f"metadata: {record['metadata']}")
    with step("check the metadata and the statistics"):
        assert {"created", "python_version", "operating_system", "sampling", "ammeters",
                "error_simulation"} <= set(record["metadata"])
        assert "analysis" in record["ammeters"]["greenlee"]


# Spec: 4. Result Management > "Metadata storage"
def test_the_metadata_records_how_the_run_was_made(archive, step):
    """The saved metadata matches this environment and the settings the run used."""
    with step("save a run and compare its metadata with this environment"):
        metadata = archive.load_results(archive.save_results([known_run("greenlee", 1.0, 2.0)]))["metadata"]
        log.debug(f"metadata: {metadata}")
        assert metadata["python_version"] == platform.python_version()
        assert metadata["sampling"] == archive.config["testing"]["sampling"]
        assert metadata["ammeters"] == archive.config["ammeters"]
        assert metadata["error_simulation"] == {"enabled": False}


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
def test_saved_runs_are_listed_oldest_first(archive, step):
    """The list is ordered by creation time, whatever the file names are."""
    with step("save a run and add an older one"):
        saved = archive.save_results([known_run("greenlee", 1.0, 2.0)])
        record = archive.load_results(saved)
        record["metadata"]["created"] = "2000-01-01T00:00:00"
        (archive.results_dir / "zz_old.json").write_text(json.dumps(record), encoding="utf-8")
    with step("list the runs, oldest first"):
        listed = [summary["run_id"] for summary in archive.list_results()]
        log.debug(f"listed: {listed}")
        assert listed == ["zz_old", saved]


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
def test_a_later_execution_can_read_the_history(archive, step):
    """A new framework can list and load what an earlier one saved."""
    run = known_run("entes", 10.0, None, 14.0)
    with step("save with one framework and read with a new one"):
        run_id = archive.save_results([run])
        later = make_framework()
        later.results_dir = archive.results_dir
        assert [summary["run_id"] for summary in later.list_results()] == [run_id]
        saved = later.load_results(run_id)["ammeters"]["entes"]
        assert saved["samples"] == run["samples"]
        assert saved["analysis"] == archive.analyze(run)


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
def test_two_runs_are_compared_statistic_by_statistic(archive, step):
    """Two runs are compared on both values and the change of each statistic; an ammeter in one run only is named."""
    with step("save two runs"):
        first = archive.save_results([known_run("greenlee", 1.0, 3.0), known_run("entes", 10.0, 20.0)])
        second = archive.save_results([known_run("greenlee", 2.0, 6.0)])
    with step("compare them"):
        comparison = archive.compare_results(first, second)
        log.debug(f"comparison: {comparison}")
        assert comparison["ammeters"]["greenlee"]["mean"] == {"first": 2.0, "second": 4.0, "change": 2.0}
        assert comparison["not_in_both"] == ["entes"]
        assert comparison["same_sampling"]


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
def test_runs_with_different_sampling_are_flagged(archive, step):
    """A comparison says when the two runs used different sampling settings."""
    with step("compare runs of 2 and of 3 samples"):
        first = archive.save_results([known_run("greenlee", 1.0, 2.0)])
        second = archive.save_results([known_run("greenlee", 1.0, 2.0, 3.0)])
        assert archive.compare_results(first, second)["same_sampling"] is False


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
# Spec: Evaluation Criteria > "4. Clear and informative result reporting"
def test_list_and_compare_show_earlier_runs(tmp_path, step):
    """Easy retrieval and comparison of historical results, from the command line."""
    with step("copy the project and run two tests"):
        copy_project(tmp_path)
        ids = [run_main(tmp_path).stdout.split("Saved as run ")[1].split()[0] for _ in range(2)]
        log.debug(f"IDs: {ids}")
    with step("--list shows both runs"):
        listed = run_main(tmp_path, "--list")
        assert [line.split()[0] for line in listed.stdout.splitlines()] == ids
    with step("--compare shows every statistic and logs one table per ammeter"):
        compared = run_main(tmp_path, "--compare", *ids)
        assert compared.returncode == 0, compared.stderr
        assert compared.stdout.count("->") == 15  # 3 ammeters x 5 statistics
        text = next(tmp_path.glob("results/logs/*_compare.log")).read_text(encoding="utf-8")
        assert text.count("Comparison of ") == 3


# ---------------------------------------------------------------------------------------------------------------------
# Spec 3 bonus (performance consistency) and 5 (compare across types, identify the most reliable).
# This is consistency (precision). Relative accuracy needs a known reference current, so it is not tested.

# Spec: 5. Accuracy Assessment, bonus > "Compare measurements across different ammeter types"
# Spec: 5. Accuracy Assessment, bonus > "Identify most reliable measurement method"
# Spec: 5. Accuracy Assessment, bonus > "Use statistical techniques to quantify measurement precision"
# Spec: 3. Result Analysis, bonus > "Performance consistency evaluation"
def test_ranks_by_spread_relative_to_the_current(step):
    """The ranking uses standard deviation divided by the mean, so a large steady current beats a small noisy one."""
    with step("rank a steady large current against a noisy small one"):
        steady_but_large = known_run("entes", 99.0, 100.0, 101.0)
        noisy_but_small = known_run("circutor", 0.01, 0.02, 0.03)
        ranking = make_framework().compare_ammeters([noisy_but_small, steady_but_large])
        log.debug(f"ranking: {ranking}")
        assert [entry["ammeter_type"] for entry in ranking["ranking"]] == ["entes", "circutor"]
        assert ranking["most_consistent"] == "entes"
        assert ranking["ranking"][1]["relative_spread"] == pytest.approx(0.5)


# Spec: 5. Accuracy Assessment, bonus > "Identify most reliable measurement method"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_an_ammeter_without_readings_is_last_and_never_the_best(step):
    """An ammeter with no readings is ranked last, and is never the most consistent."""
    with step("rank an ammeter with no readings against one with readings"):
        ranking = make_framework().compare_ammeters(
            [known_run("greenlee", None, None), known_run("entes", 1.0, 2.0)])
        log.debug(f"ranking: {ranking}")
        assert [entry["ammeter_type"] for entry in ranking["ranking"]] == ["entes", "greenlee"]
    with step("no ammeter has readings"):
        nothing = make_framework().compare_ammeters([known_run("greenlee", None)])
        assert nothing["most_consistent"] is None


# Spec: 5. Accuracy Assessment, bonus > "Compare measurements across different ammeter types"
# Spec: 5. Accuracy Assessment, bonus > "Use statistical techniques to quantify measurement precision"
@pytest.mark.parametrize("scale", [0.001, 1.0, 1000.0])
def test_consistency_does_not_depend_on_the_current_range(step, scale):
    """The same relative spread gives the same ranking value at any scale of current."""
    with step(f"rank readings scaled by {scale}"):
        run = known_run("greenlee", *(value * scale for value in (9.0, 10.0, 11.0)))
        entry = make_framework().compare_ammeters([run])["ranking"][0]
        log.debug(f"entry: {entry}")
        assert entry["relative_spread"] == pytest.approx(0.1)


# Spec: 1. Unified Measurement API > "Work with multiple ammeter types (Greenlee, ENTES, CIRCUTOR)"
# Spec: 5. Accuracy Assessment, bonus > "Compare measurements across different ammeter types"
# Spec: 5. Accuracy Assessment, bonus > "Identify most reliable measurement method"
# Spec: 5. Accuracy Assessment, bonus > "Use statistical techniques to quantify measurement precision"
def test_the_ranking_matches_the_readings_of_the_three_emulators(emulators, step):
    """The ranking of the real emulators matches a calculation made from their readings."""
    with step("sample all three ammeters"):
        runs = [emulators.run_sampling(name) for name in NAMES]
    with step("rank them and check each value"):
        ranking = emulators.compare_ammeters(runs)
        log.debug(f"ranking: {ranking}")
        spread = {run["ammeter_type"]: statistics.stdev(successful_readings(run))
                  / statistics.mean(successful_readings(run)) for run in runs}
        assert [entry["ammeter_type"] for entry in ranking["ranking"]] == sorted(spread, key=spread.get)
        assert ranking["most_consistent"] == min(spread, key=spread.get)


# ---------------------------------------------------------------------------------------------------------------------
# Error simulation (bonus) and evaluation criterion 3, comprehensive error handling

# Spec: Bonus Challenges > "Implement error simulation"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_missing_reply_and_a_bad_value_are_reported(stop_emulators, step, subtests):
    """Simulated missing replies and bad values are reported as errors on every ammeter."""
    for kind, expected in [("no_reply", "No data received"), ("bad_value", "ValueError")]:
        with subtests.test(kind), step(f"read every ammeter while the emulators simulate {kind}"):
            stop_emulators()  # The previous case still holds the ports
            framework = running_framework({"types": [kind]})
            for name in NAMES:
                result = framework.run_test(name)
                log.debug(f"result: {result}")
                assert result["status"] == "error"
                assert expected in result["error"]


# Spec: Bonus Challenges > "Implement error simulation"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_delayed_reply_is_still_read(step):
    """A reply that is only late is still read, and the measurement takes that long."""
    with step("read greenlee while every reply is 0.3 s late"):
        framework = running_framework({"types": ["delay"], "delay_seconds": 0.3})
        started = time.perf_counter()
        status = framework.run_test("greenlee")["status"]
        elapsed = time.perf_counter() - started
        log.debug(f"status {status} after {elapsed:.3f} s")
        assert status == "ok"
        assert elapsed >= 0.3


# Spec: Bonus Challenges > "Implement error simulation"
# Spec: 2. Measurement Sampling > "Ensure precise timing and data collection"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_sampling_continues_through_failures_and_counts_them(step):
    """Sampling goes on when every reply fails, and the failures are counted."""
    with step("sample circutor while every reply is a bad value"):
        framework = running_framework({"types": ["bad_value"]})
        run = framework.run_sampling("circutor")
        failed = framework.analyze(run)["samples_failed"]
        log.debug(f"{failed} of {len(run['samples'])} samples failed")
        assert failed == len(run["samples"])


# Spec: Bonus Challenges > "Implement error simulation"
def test_no_failures_when_the_error_probability_is_zero(step):
    """With error simulation on but a probability of 0, no measurement fails."""
    framework = make_framework()
    framework.config["error_simulation"] = {"enabled": True, "probability": 0,
                                            "types": ["no_reply", "bad_value", "delay"]}
    with step("sample every ammeter with simulation on but probability 0"):
        start_emulators(framework)
        statuses = {sample["status"] for name in NAMES for sample in framework.run_sampling(name)["samples"]}
        assert statuses == {"ok"}


# ---------------------------------------------------------------------------------------------------------------------
# Busy ports

# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Technical Constraints > "if you get an error in the code, please fix it"
def test_ports_held_by_another_program(stop_emulators, step, subtests):
    """Whichever ports another program holds, only those ammeters are skipped and the rest are read."""
    for busy in SOME_BUSY:
        with subtests.test(busy=busy), step(f"another program holds the ports of {busy}"):
            stop_emulators()  # The previous case still holds the other ports
            with another_program_on(*busy):
                assert_only_free_ports_are_tested(make_framework(), busy)


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Bonus Challenges > "Create a configuration-driven testing approach"
def test_ports_held_by_the_busy_ports_setting(stop_emulators, step, subtests):
    """Whichever ports busy_ports holds, only those ammeters are skipped and the rest are read."""
    for busy in SOME_BUSY:
        with subtests.test(busy=busy), step(f"busy_ports holds the ports of {busy}"):
            stop_emulators()
            framework = make_framework()
            framework.config["testing"]["busy_ports"] = [PORTS[name] for name in busy]
            assert_only_free_ports_are_tested(framework, busy)


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Evaluation Criteria > "4. Clear and informative result reporting"
def test_all_ports_busy_stops_with_a_message(step):
    """If all three ports are busy, starting stops with a message."""
    with step("starting the emulators stops with a message while all three ports are held"):
        with another_program_on(*NAMES), pytest.raises(SystemExit) as stop:
            start_emulators(make_framework())
        log.debug(f"stopped with: {stop.value.code}")
        assert "Cannot start the emulators" in stop.value.code


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: 4. Result Management > "Metadata storage"
def test_a_partial_run_is_saved_with_the_skipped_ammeter(tmp_path, step):
    """A run with a busy port is saved with the others, and the file names the skipped ammeter."""
    with step("run the tests while greenlee's port is busy"):
        framework = make_framework()
        framework.results_dir = tmp_path  # Your results folder gets no result file
        with another_program_on("greenlee"):
            skipped = run_tests(framework)
    with step("the saved run names the skipped ammeter"):
        record = framework.load_results(framework.list_results()[0]["run_id"])
        log.debug(f"skipped: {skipped}, saved ammeters: {sorted(record['ammeters'])}")
        assert list(skipped) == ["greenlee"]
        assert sorted(record["ammeters"]) == ["circutor", "entes"]
        assert "greenlee" in record["metadata"]["skipped"]


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Evaluation Criteria > "4. Clear and informative result reporting"
def test_main_with_a_busy_port_tests_the_others_and_exits_with_1(tmp_path, step):
    """From the command line: the incomplete run must not look like a pass."""
    copy_project(tmp_path)
    path = tmp_path / "config" / "config.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config["testing"]["busy_ports"] = [config["ammeters"]["greenlee"]["port"]]
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    with step("run main.py with greenlee's port busy"):
        done = run_main(tmp_path)
        assert done.returncode == 1
        assert "greenlee will not be tested" in done.stdout
        assert done.stdout.count("/5 ok") == 2
    with step("the saved run says what is missing"):
        record = json.loads(next(tmp_path.glob("results/*.json")).read_text(encoding="utf-8"))
        assert list(record["metadata"]["skipped"]) == ["greenlee"]


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_port_can_be_used_again_once_it_is_free(step):
    """Skipping an ammeter is not permanent."""
    with step("start while another program holds greenlee's port"):
        with another_program_on("greenlee"):
            _, skipped = start_emulators(make_framework())
            assert list(skipped) == ["greenlee"]
    with step("start greenlee again after the port is released"):
        only_greenlee = make_framework()
        only_greenlee.config["ammeters"] = {"greenlee": only_greenlee.config["ammeters"]["greenlee"]}
        ready, skipped = start_emulators(only_greenlee)
        assert (ready, skipped) == (["greenlee"], {})


if __name__ == "__main__":
    sys.exit(pytest.main(["-v", __file__]))
