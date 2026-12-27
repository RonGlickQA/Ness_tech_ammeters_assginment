"""
Invalid: ports that do not exist, and other input the framework must refuse or report: bad replies, bad settings
and bad result files. The specification asks for comprehensive error handling (evaluation criterion 3).

Run from the project root:  python -m pytest -v src/tests/invalid.py
Each test writes results/logs/{name}.log with its steps (see conftest.py).
"""
from datetime import datetime
import sys
from pathlib import Path
import time

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # So that the file also runs directly

from src.testing.test_framework import AmmeterTestFramework  # noqa: E402
from src.utils.Utils import plot_run, show_comparison, start_emulators  # noqa: E402
from src.utils.test_helpers import (  # noqa: E402
    IMPOSSIBLE_PORTS, MATPLOTLIB, MISSING_PORTS, PORTS, RESULT_FIELDS, copy_project, framework_without_greenlee,
    log, make_framework, run_main, save_file,
)


# ---------------------------------------------------------------------------------------------------------------------
# A port where nothing listens

# Spec: 1. Unified Measurement API > "Provide consistent result reporting"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_measurement_reports_an_error_and_no_value(step):
    """Measuring where nothing listens gives status 'error', no value and a reason."""
    framework = framework_without_greenlee()
    with step("read greenlee and expect an error"):
        result = framework.run_test("greenlee")
        log.debug(f"result: {result}")
        assert result["status"] == "error"
        assert result["current_a"] is None
        assert "Error" in result["error"]


# Spec: 2. Measurement Sampling > "Ensure precise timing and data collection"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_sampling_records_every_failure_and_still_finishes(step):
    """Sampling an ammeter that never answers keeps every failure and still finishes."""
    framework = framework_without_greenlee()
    with step("sample greenlee twice and expect two failures"):
        run = framework.run_sampling("greenlee")
        log.debug(f"samples: {run['samples']}")
        assert [sample["status"] for sample in run["samples"]] == ["error", "error"]


# ---------------------------------------------------------------------------------------------------------------------
# A port number that cannot exist

# Spec: 1. Unified Measurement API > "Provide consistent result reporting"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_measurement_reports_an_error_for_an_impossible_port(step, subtests):
    """A port that cannot exist (too big, negative, text, 0, missing) is reported as an error, not raised."""
    for port in [*IMPOSSIBLE_PORTS, None]:
        with subtests.test(port=port), step(f"read greenlee on port {port!r}"):
            result = make_framework(greenlee=port).run_test("greenlee")
            log.debug(f"result: {result}")
            assert (result["status"], result["current_a"]) == ("error", None)
            assert "Error" in result["error"]


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Technical Constraints > "if you get an error in the code, please fix it"
def test_that_ammeter_is_skipped_and_the_others_are_tested(stop_emulators, step, subtests):
    """An ammeter with an impossible port is skipped and named; the other two are started and read."""
    for port in IMPOSSIBLE_PORTS:
        with subtests.test(port=port):
            with step(f"start the emulators with greenlee on port {port!r}"):
                stop_emulators()  # The previous case still holds the ports of entes and circutor
                framework = make_framework(greenlee=port)
                ready, skipped = start_emulators(framework)
                log.debug(f"ready: {ready}, skipped: {skipped}")
                assert ready == ["entes", "circutor"]
                assert list(skipped) == ["greenlee"]
                assert f"port {port}" in skipped["greenlee"]
            with step("read the ammeters that were not skipped"):
                assert [framework.run_test(name)["status"] for name in ready] == ["ok", "ok"]


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Evaluation Criteria > "4. Clear and informative result reporting"
def test_no_usable_port_stops_with_a_message(step):
    """If no ammeter has a usable port, starting stops with a message."""
    with step("start the emulators with no usable port"):
        with pytest.raises(SystemExit) as stop:
            start_emulators(make_framework(greenlee=70000, entes="abc", circutor=0))
        log.debug(f"stopped with: {stop.value.code}")
        assert "Cannot start the emulators" in stop.value.code


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Bonus Challenges > "Create a configuration-driven testing approach"
def test_an_invalid_busy_ports_setting_is_refused(step, subtests):
    """A busy_ports setting that is not a list of port numbers stops with a message."""
    for value in ([70000], [0], ["abc"], 5000):
        with subtests.test(busy_ports=value), step(f"set busy_ports to {value!r}"):
            framework = make_framework()
            framework.config["testing"]["busy_ports"] = value
            with pytest.raises(SystemExit) as stop:
                start_emulators(framework)
            log.debug(f"stopped with: {stop.value.code}")
            assert "testing.busy_ports must be" in stop.value.code


# ---------------------------------------------------------------------------------------------------------------------
# A wrong device or reply: spec 1 (Unified Measurement API), a failure is reported the same way for any device

# Spec: 1. Unified Measurement API > "Work with multiple ammeter types (Greenlee, ENTES, CIRCUTOR)"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_an_unknown_ammeter_is_refused(step):
    """Asking for an ammeter that is not configured raises ValueError."""
    with step("ask for an ammeter that is not configured"):
        with pytest.raises(ValueError, match="Unknown ammeter type 'fluke'"):
            make_framework().run_test("fluke")


# Spec: 1. Unified Measurement API > "Provide consistent result reporting"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_reply_that_is_not_a_current_is_reported(stand_in, step, subtests):
    """A reply that is not a finite number (ERR, empty, nan, inf) is an error result with the usual fields."""
    for reply in (b"ERR", b"", b"nan", b"inf"):
        with subtests.test(reply=reply), step(f"read a device that answers {reply!r}"):
            result = make_framework(greenlee=stand_in(reply)).run_test("greenlee")
            log.debug(f"result: {result}")
            assert set(result) == RESULT_FIELDS
            assert (result["status"], result["current_a"]) == ("error", None)
            assert result["error"]


# Spec: 1. Unified Measurement API > "Provide consistent result reporting"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Technical Constraints > "if you get an error in the code, please fix it"
def test_a_wrong_command_gets_no_data(step):
    """A wrong command gets no reply, and the result says that no data was received."""
    with step("start the emulators"):
        framework = make_framework()
        start_emulators(framework)
    with step("send greenlee a wrong command"):
        log.warning("On purpose: greenlee gets the command MEASURE_SOMETHING_ELSE")
        framework.config["ammeters"]["greenlee"]["command"] = "MEASURE_SOMETHING_ELSE"
        result = framework.run_test("greenlee")
        log.debug(f"result: {result}")
        assert result["status"] == "error"
        assert "No data received" in result["error"]


# ---------------------------------------------------------------------------------------------------------------------
# Bad sampling settings: spec 2 (Measurement Sampling), count, duration and frequency must make sense

# Spec: 2. Measurement Sampling > "Number of measurements"
# Spec: 2. Measurement Sampling > "Total test duration"
# Spec: 2. Measurement Sampling > "Sampling frequency"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_settings_that_cannot_be_sampled_are_refused(step, subtests):
    """Sampling settings that are missing, disagree, are not positive whole counts or are infinite raise ValueError."""
    cases = {
        "nothing set": {},
        "only one value": {"measurements_count": 10},
        "values that disagree": {"measurements_count": 10, "total_duration_seconds": 1, "sampling_frequency_hz": 5},
        "zero count": {"measurements_count": 0, "sampling_frequency_hz": 20},
        "negative frequency": {"measurements_count": 10, "sampling_frequency_hz": -20},
        "text instead of a number": {"measurements_count": "ten", "sampling_frequency_hz": 20},
        "half a measurement": {"total_duration_seconds": 0.25, "sampling_frequency_hz": 10},
        "infinite count": {"measurements_count": float("inf"), "sampling_frequency_hz": 20},
        "infinite duration": {"total_duration_seconds": float("inf"), "sampling_frequency_hz": 20},
        "infinite frequency": {"measurements_count": 5, "sampling_frequency_hz": float("inf")},
    }
    for case, sampling in cases.items():
        with subtests.test(case), step(f"sample with {case}"):
            log.debug(f"sampling settings: {sampling}")
            framework = make_framework()
            framework.config["testing"]["sampling"] = sampling
            with pytest.raises(ValueError) as refused:
                framework.run_sampling("greenlee")
            log.debug(f"refused: {refused.value}")


# Spec: 2. Measurement Sampling > "Number of measurements"
# Spec: 2. Measurement Sampling > "Total test duration"
# Spec: 2. Measurement Sampling > "Sampling frequency"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Evaluation Criteria > "4. Clear and informative result reporting"
def test_main_stops_with_only_the_message(tmp_path, step, subtests):
    """main.py with a bad sampling value exits with 1 and one message, no traceback, and saves nothing."""
    bad = {"zero": {"measurements_count": 0, "sampling_frequency_hz": 20},
           "infinite": {"measurements_count": float("inf"), "sampling_frequency_hz": 20},
           "too large": {"total_duration_seconds": 1e308, "sampling_frequency_hz": 1e308}}
    with step("copy the project"):
        copy_project(tmp_path)
        path = tmp_path / "config" / "config.yaml"
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
    for case, sampling in bad.items():
        with subtests.test(case), step(f"run main.py with a {case} sampling value"):
            config["testing"]["sampling"] = sampling
            path.write_text(yaml.safe_dump(config), encoding="utf-8")
            done = run_main(tmp_path)
            assert done.returncode == 1
            assert "Invalid testing.sampling in config.yaml" in done.stderr
            assert "Traceback" not in done.stderr
    with step("check that nothing half-finished was saved"):
        assert list(tmp_path.glob("results/*.json")) == []


# ---------------------------------------------------------------------------------------------------------------------
# Bad analysis and simulation settings: spec 3 (Result Analysis) and the error simulation bonus

# Spec: 3. Result Analysis > "Mean current", "Median current", "Standard deviation", "Minimum and maximum values"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_an_unknown_statistic_is_refused(step):
    """An unknown name in statistical_metrics raises ValueError."""
    with step("ask for the statistic 'mode'"):
        framework = make_framework()
        framework.config["analysis"]["statistical_metrics"] = ["mean", "mode"]
        with pytest.raises(ValueError, match="Unknown statistical metrics"):
            framework.analyze({"ammeter_type": "greenlee", "samples": []})


# Spec: 3. Result Analysis, bonus > "Visualization of measurement data"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Bonus Challenges > "Create a configuration-driven testing approach"
def test_charts_that_are_turned_off_or_unsupported_are_refused(step, subtests):
    """--plot with charts turned off, or with an unsupported plot type, stops with a message."""
    for visualization, message in [({"enabled": False}, "Charts are turned off"),
                                   ({"enabled": True, "plot_types": ["pie"]}, "Unsupported plot types")]:
        with subtests.test(message), step(f"plot with {visualization}"):
            framework = make_framework()
            framework.config["analysis"]["visualization"] = visualization
            with pytest.raises(SystemExit) as stop:
                plot_run(framework, "any")
            log.debug(f"stopped with: {stop.value.code}")
            assert message in stop.value.code


# Spec: Bonus Challenges > "Implement error simulation"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_invalid_error_simulation_settings_are_refused(step, subtests):
    """An error-simulation probability, type or delay that makes no sense is refused when the emulators start."""
    for setting in ({"probability": 2}, {"types": ["smoke"]}, {"delay_seconds": -1}):
        with subtests.test(setting=setting), step(f"start the emulators with {setting}"):
            framework = make_framework()
            framework.config["error_simulation"] = {"enabled": True, **setting}
            with pytest.raises(ValueError) as refused:
                start_emulators(framework)
            log.debug(f"refused: {refused.value}")


# ---------------------------------------------------------------------------------------------------------------------
# Bad saved runs: spec 4 (Result Management), a run that is not there, or cannot be read

# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_unknown_and_path_like_ids_are_refused(archive, step, subtests):
    """Loading an unknown run ID, or one that looks like a path, raises ValueError."""
    for run_id in ("nope", "../secret", "a/b"):
        with subtests.test(run_id=run_id), step(f"load the run ID {run_id!r}"):
            with pytest.raises(ValueError, match="No saved run with ID"):
                archive.load_results(run_id)


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_damaged_file_is_reported_and_does_not_stop_the_list(archive, step):
    """A damaged result file is reported as damaged, and the list still shows it."""
    with step("load a damaged file"):
        save_file(archive, "damaged", "{not json")
        with pytest.raises(ValueError, match="damaged"):
            archive.load_results("damaged")
    with step("list the runs with the damaged file among them"):
        listed = archive.list_results()
        log.debug(f"listed: {listed}")
        assert "damaged" in listed[0]["error"]


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
# Spec: 3. Result Analysis, bonus > "Visualization of measurement data"
# Spec: Evaluation Criteria > "4. Clear and informative result reporting"
def test_compare_and_plot_say_why_they_cannot_continue(archive, step, subtests):
    """--compare and --plot of a run that does not exist stop with 'Cannot compare' and 'Cannot plot'."""
    for command, message in [(lambda: show_comparison(archive, "nope", "nope"), "Cannot compare"),
                             (lambda: plot_run(archive, "nope"), "Cannot plot")]:
        with subtests.test(message), step(f"expect '{message}' for a missing run"):
            with pytest.raises(SystemExit) as stop:
                command()
            log.debug(f"stopped with: {stop.value.code}")
            assert message in stop.value.code


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_file_that_is_not_a_result_is_refused(archive, step, subtests):
    """Valid JSON that is not a test result is refused by --compare and --plot with a message."""
    for text in ("[]", "{}", '{"ammeters": []}'):
        save_file(archive, "odd", text)
        for name, command in [("--compare", lambda: show_comparison(archive, "odd", "odd")),
                              ("--plot", lambda: plot_run(archive, "odd"))]:
            with subtests.test(name, text=text), step(f"{name} a file holding {text}"):
                with pytest.raises(SystemExit) as stop:
                    command()
                log.debug(f"stopped with: {stop.value.code}")
                assert "it is not a test result" in stop.value.code


# Spec: 4. Result Management > "Easy retrieval and comparison of historical results"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_result_with_wrong_values_inside_is_refused(archive, step, subtests):
    """A result with wrong values inside is refused by --compare and --plot, not left to crash."""
    for text in ('{"ammeters": {"greenlee": 5}, "metadata": []}',
                 '{"ammeters": {"greenlee": {"samples": [], "analysis": {"metrics": []}}}, "metadata": []}'):
        with subtests.test(text=text):
            save_file(archive, "odd", text)
            with step("--compare a result with wrong values"):
                with pytest.raises(SystemExit) as stop:
                    show_comparison(archive, "odd", "odd")
                log.debug(f"stopped with: {stop.value.code}")
                assert "Cannot compare" in stop.value.code
            if not MATPLOTLIB:  # Without it, --plot stops earlier and asks for the library
                log.warning("matplotlib is not installed: --plot of a wrong result is not checked")
                continue
            with step("--plot a result with wrong values"):
                with pytest.raises(SystemExit) as stop:
                    plot_run(archive, "odd")
                log.debug(f"stopped with: {stop.value.code}")
                assert "Cannot plot" in stop.value.code


# ---------------------------------------------------------------------------------------------------------------------
# More of the specification, with ports that do not exist and other invalid input

# Spec: 1. Unified Measurement API > "Provide consistent result reporting"
@pytest.mark.parametrize("case", MISSING_PORTS)
def test_a_missing_port_is_reported_like_any_other_result(step, case):
    """Spec 1: consistent result reporting, for a failure too."""
    framework = framework_without_greenlee(case)
    with step("read greenlee and check the record"):
        result = framework.run_test("greenlee")
        log.debug(f"result: {result}")
        assert set(result) == RESULT_FIELDS
        assert (result["ammeter_type"], result["status"], result["current_a"]) == ("greenlee", "error", None)
        assert datetime.fromisoformat(result["timestamp"]).tzinfo is not None
        assert result["error"]


# Spec: 3. Result Analysis > "Mean current", "Median current", "Standard deviation", "Minimum and maximum values"
# Spec: 4. Result Management > "Metadata storage"
# Spec: 5. Accuracy Assessment, bonus > "Identify most reliable measurement method"
def test_a_run_without_readings_is_analysed_ranked_and_archived(archive, stand_in, step):
    """Spec 3, 4 and 5: an ammeter that never answers has no statistics, is never the best, and is still recorded."""
    framework = framework_without_greenlee()
    stand_in(b"10", PORTS["entes"])
    framework.results_dir = archive.results_dir
    with step("sample a missing and a working ammeter"):
        dead, alive = framework.run_sampling("greenlee"), framework.run_sampling("entes")
    with step("the missing one has no statistics and is ranked last"):
        analysis = framework.analyze(dead)
        ranking = framework.compare_ammeters([dead, alive])
        log.debug(f"analysis: {analysis}, ranking: {ranking}")
        assert set(analysis["metrics"].values()) == {None}
        assert ranking["most_consistent"] == "entes"
        assert ranking["ranking"][-1]["ammeter_type"] == "greenlee"
    with step("the saved run keeps every failure and its reason"):
        saved = framework.load_results(framework.save_results([dead, alive]))["ammeters"]["greenlee"]
        assert [sample["status"] for sample in saved["samples"]] == ["error", "error"]
        assert all(sample["error"] for sample in saved["samples"])


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_a_silent_device_times_out_instead_of_hanging(stand_in, step):
    """Criterion 3 (error handling). The client waits 5 s, so this test does too."""
    framework = make_framework(greenlee=stand_in(None))
    with step("read a device that never answers"):
        started = time.perf_counter()
        result = framework.run_test("greenlee")
        elapsed = time.perf_counter() - started
        log.debug(f"after {elapsed:.1f} s: {result}")
        assert result["status"] == "error"
        assert "TimeoutError" in result["error"] or "timed out" in result["error"]
        assert 4.5 <= elapsed < 8


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Bonus Challenges > "Create a configuration-driven testing approach"
def test_a_missing_or_empty_config_file_is_an_error(tmp_path, step):
    """Criterion 3 (error handling)."""
    with step("load a config file that does not exist"):
        with pytest.raises(FileNotFoundError):
            AmmeterTestFramework(str(tmp_path / "nope.yaml"))
    with step("measure with an empty config file"):
        (tmp_path / "empty.yaml").write_text("", encoding="utf-8")
        with pytest.raises(ValueError, match="Unknown ammeter type"):
            AmmeterTestFramework(str(tmp_path / "empty.yaml")).run_test("greenlee")


@pytest.mark.parametrize("ports, tested, saved", [([70000], 2, 1), ([70000, "abc", 0], 0, 0)],
                         ids=["one-missing", "all-missing"])
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Evaluation Criteria > "4. Clear and informative result reporting"
def test_main_says_which_ammeters_it_could_not_test(tmp_path, step, ports, tested, saved):
    """Criterion 3 and 4: a partial or impossible run is reported and exits with code 1."""
    copy_project(tmp_path)
    path = tmp_path / "config" / "config.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    for settings, port in zip(config["ammeters"].values(), ports):
        settings["port"] = port
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    with step(f"run main.py with the ports {ports}"):
        done = run_main(tmp_path)
        assert done.returncode == 1
        assert "Traceback" not in done.stderr
        assert "port 70000" in done.stdout + done.stderr
    with step("only the ammeters with a port are tested and saved"):
        assert done.stdout.count("/5 ok") == tested
        assert len(list(tmp_path.glob("results/*.json"))) == saved


# Spec: 3. Result Analysis > "Mean current", "Median current", "Standard deviation", "Minimum and maximum values"
# Spec: Evaluation Criteria > "3. Comprehensive error handling"
def test_main_refuses_an_unknown_statistic_before_sampling(tmp_path, step):
    """Criterion 3: a typo in analysis.statistical_metrics stops main.py at once, with a message and nothing saved."""
    copy_project(tmp_path)
    path = tmp_path / "config" / "config.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config["analysis"]["statistical_metrics"] = ["mean", "mode"]
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    with step("run main.py with the statistic 'mode'"):
        started = time.perf_counter()
        done = run_main(tmp_path)
        log.debug(f"stopped after {time.perf_counter() - started:.1f} s")
        assert done.returncode == 1
        assert "Invalid analysis.statistical_metrics in config.yaml" in done.stderr
        assert "Traceback" not in done.stderr
        assert "is running on port" not in done.stdout  # No emulator was started
        assert list(tmp_path.glob("results/*.json")) == []


# Spec: Evaluation Criteria > "3. Comprehensive error handling"
# Spec: Evaluation Criteria > "5. Potential for extension and reuse"
def test_an_ammeter_without_an_emulator_is_refused_with_a_message(step):
    """Criterion 3 and 5: a configured ammeter that has no emulator class says where to add it."""
    framework = make_framework()
    framework.config["ammeters"]["lab_meter"] = {"port": 5003, "command": "READ"}
    with step("start the emulators with an ammeter that is not in Ammeters/registry.py"):
        with pytest.raises(SystemExit) as stop:
            start_emulators(framework)
        log.debug(f"stopped with: {stop.value.code}")
        assert "Ammeters/registry.py" in stop.value.code and "lab_meter" in stop.value.code


if __name__ == "__main__":
    sys.exit(pytest.main(["-v", __file__]))
