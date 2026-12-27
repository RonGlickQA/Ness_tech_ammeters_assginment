"""Small functions shared by the emulators and the framework, and the work behind main.py's commands."""
import os
import random
import socket
import sys
import threading

from src.testing.test_framework import AmmeterTestFramework, successful_readings
from src.utils.logger import get_logger

log = get_logger("main")  # The commands log under the same name as main.py
CHART_COLORS = ("#257de0", "#dc3c3d", "#191919", "#666666", "#e7e7e7")  # blue, red, ink, grey, grid


def generate_random_float(min_value: float, max_value: float) -> float:
    """Generate a random float between min_value and max_value."""
    return random.uniform(min_value, max_value)


def format_number(value: float | None, spec: str = ".4f") -> str:
    """Format a result for display; "n/a" when there is no value."""
    return "n/a" if value is None else format(value, spec)


def save_chart(record: dict, path):
    """Save a saved run's readings over time as an image: one panel per ammeter, as their ranges differ widely."""
    import matplotlib  # Imported here, so that running tests does not depend on it
    matplotlib.use("Agg")  # Draw straight to a file; needs no display
    import matplotlib.pyplot as plt

    blue, red, ink, grey, grid = CHART_COLORS
    ammeters = record["ammeters"]
    figure, axes = plt.subplots(len(ammeters), 1, sharex=True, squeeze=False,
                                figsize=(10, 3 * len(ammeters)), layout="constrained")
    for axis, (name, run) in zip(axes[:, 0], ammeters.items()):
        samples, metrics = run["samples"], run["analysis"]["metrics"]
        # A failed sample becomes "nan", which leaves a gap in the line
        axis.plot([sample["offset_s"] for sample in samples],
                  [sample["current_a"] if sample["status"] == "ok" else float("nan") for sample in samples],
                  color=blue, linewidth=1.4, marker="o", markersize=2.5, label="reading")

        failed = [sample["offset_s"] for sample in samples if sample["status"] != "ok"]
        if failed:  # Marked on the bottom edge of the panel, whatever the current scale
            axis.plot(failed, [0] * len(failed), "x", color=red, markersize=7, clip_on=False,
                      transform=axis.get_xaxis_transform(), label="failed reading")
            axis.legend(frameon=False, loc="lower right", bbox_to_anchor=(1, 1), ncols=2)

        if metrics.get("median") is not None:
            axis.axhline(metrics["median"], color=grey, linestyle="--", linewidth=1.1)
            axis.annotate(f"median {metrics['median']:.3g}", xy=(1, metrics["median"]), color=grey,
                          xycoords=axis.get_yaxis_transform(), xytext=(4, 0), textcoords="offset points", va="center")

        summary = ", ".join(f"{key} {value:.3g}" for key, value in metrics.items() if value is not None)
        axis.set_title(f"{name}: {run['analysis']['samples_used']} of {len(samples)} ok\n{summary}",
                       loc="left", color=ink, fontsize=10)
        axis.set_ylabel("Current (A)", color=grey)
        # A few large spikes would flatten all other readings: use a logarithmic scale then, and say so
        if metrics.get("median") and metrics.get("min", 0) > 0 and metrics.get("max", 0) > 10 * metrics["median"]:
            axis.set_yscale("log")
            axis.yaxis.set_major_formatter("{x:g}")
            axis.set_ylabel("Current (A, log scale)", color=grey)
        axis.grid(axis="y", color=grid, linewidth=0.8)
        axis.spines[["top", "right"]].set_visible(False)
        axis.spines[["left", "bottom"]].set_color("#c2c2c2")
        axis.tick_params(colors=grey)

    axes[-1, 0].set_xlabel("Time since start (s)", color=grey)
    simulated = (record["metadata"].get("error_simulation") or {}).get("enabled")
    figure.suptitle(f"Test run {record['run_id']}" + ("  (error simulation on)" if simulated else ""), color=ink)
    figure.savefig(path, dpi=100)
    plt.close(figure)


def save_histogram(record: dict, path):
    """Save how often each current occurred in a saved run as an image: one histogram per ammeter."""
    import matplotlib  # Imported here, so that running tests does not depend on it
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    blue, _, ink, grey, grid = CHART_COLORS
    ammeters = record["ammeters"]
    figure, axes = plt.subplots(len(ammeters), 1, squeeze=False, figsize=(10, 3 * len(ammeters)), layout="constrained")
    for axis, (name, run) in zip(axes[:, 0], ammeters.items()):
        metrics = run["analysis"]["metrics"]
        values = successful_readings(run)
        failed = len(run["samples"]) - len(values)
        axis.set_title(f"{name}: {len(values)} of {len(run['samples'])} ok" + (f", {failed} failed" if failed else ""),
                       loc="left", color=ink, fontsize=10)
        axis.set_ylabel("Readings", color=grey)
        if not values:
            axis.text(0.5, 0.5, "no successful readings", transform=axis.transAxes, ha="center", color=grey)
            continue

        low, high = min(values), max(values)
        count = max(5, min(20, 2 * round(len(values) ** 0.5)))  # About twice the square root of the readings
        if low == high:  # One value only: a bar around it
            width = abs(low) * 0.05 or 0.5
            edges = [low - width, low + width]
        elif metrics.get("median") and low > 0 and high > 10 * metrics["median"]:
            # A few large spikes would squeeze every other reading into one bar:
            # use equal steps in the logarithm, and say so
            edges = [low * (high / low) ** (index / count) for index in range(count + 1)]
            axis.set_xscale("log")
            axis.xaxis.set_major_formatter("{x:g}")
            axis.set_xlabel("Current (A, log scale)", color=grey)
        else:
            edges = [low + (high - low) * index / count for index in range(count + 1)]
            axis.set_xlabel("Current (A)", color=grey)
        axis.hist(values, bins=edges, color=blue, edgecolor="white")
        if metrics.get("median") is not None:
            axis.axvline(metrics["median"], color=grey, linestyle="--", linewidth=1.1,
                         label=f"median {metrics['median']:.3g}")
            axis.legend(frameon=False, loc="upper right")
        axis.grid(axis="y", color=grid, linewidth=0.8)
        axis.spines[["top", "right"]].set_visible(False)
        axis.spines[["left", "bottom"]].set_color("#c2c2c2")
        axis.tick_params(colors=grey)

    simulated = (record["metadata"].get("error_simulation") or {}).get("enabled")
    title = f"Histogram of test run {record['run_id']}" + ("  (error simulation on)" if simulated else "")
    figure.suptitle(title, color=ink)
    figure.savefig(path, dpi=100)
    plt.close(figure)


# The plot types of analysis.visualization.plot_types: the function that draws it, and what its file name ends with
CHARTS = {"time_series": (save_chart, ""), "histogram": (save_histogram, "_histogram")}


def occupy_ports(ports) -> list:
    """
    For testing the busy-port handling: listen on testing.busy_ports, as another program would.
    Returns the open sockets, which keep the ports busy until they are closed.
    """
    if not ports:
        return []
    if not isinstance(ports, list) or not all(isinstance(port, int) and 0 < port < 65536 for port in ports):
        sys.exit(f"testing.busy_ports must be a list of port numbers, such as [5000], got {ports!r}")

    print(f"Testing: ports {ports} are held busy on purpose (testing.busy_ports)")
    log.warning(f"Testing: holding ports {ports} busy on purpose")
    blockers = []
    for port in ports:
        blocker = socket.socket()
        if os.name != "nt":  # As the emulators do, so that a just finished run does not prevent this
            blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            blocker.bind(("localhost", port))
            blocker.listen()
            blockers.append(blocker)
        except OSError as error:  # Already busy for real, which the emulator will report
            log.warning(f"Port {port} could not be held: {error}")
            blocker.close()
    return blockers


def start_emulators(framework: AmmeterTestFramework) -> tuple[list[str], dict[str, str]]:
    """
    Start each configured ammeter in a separate thread.
    Returns the ammeters that are ready, and the reason for each one that could not open its port.
    Stops the program only if none could.
    """
    error_simulation = framework.setting("error_simulation")
    if error_simulation.get("enabled"):
        print("Error simulation is ON: some measurements will fail or be late")
        log.warning(f"Error simulation is ON: {error_simulation}")

    # Imported here: the emulators import generate_random_float from this file, so importing them at the top
    # would make each side wait for the other
    from Ammeters.registry import EMULATORS  # The emulator class of each ammeter name in config/config.yaml

    unknown = [name for name in framework.setting("ammeters") if name not in EMULATORS]
    if unknown:
        sys.exit(f"No emulator for {unknown}. Add its class to Ammeters/registry.py, or remove it from the config.")

    blockers = occupy_ports(framework.setting("testing", "busy_ports"))
    emulators = {}
    for ammeter_type, settings in framework.setting("ammeters").items():
        # Created here, not in the thread, so that invalid settings stop the program
        emulator = EMULATORS[ammeter_type](settings["port"], error_simulation)
        threading.Thread(target=emulator.start_server, daemon=True).start()
        emulators[ammeter_type] = emulator

    # Sample only ammeters whose own emulator holds its port; otherwise another program could answer in its place
    ready, skipped = [], {}
    for ammeter_type, emulator in emulators.items():
        if emulator.ready.wait(timeout=5) and not emulator.start_error:
            ready.append(ammeter_type)
        else:
            reason = emulator.start_error or "the port was not opened within 5 s"
            skipped[ammeter_type] = f"port {emulator.port}: {reason}"
    for blocker in blockers:  # Skipped ammeters are not sampled, so their ports can be released
        blocker.close()

    if skipped and not ready:
        sys.exit("\n".join(["Cannot start the emulators:",
                            *[f"  {emulators[name].name}, {reason}" for name, reason in skipped.items()],
                            "Close the program using the port (for example another main.py), "
                            "or change the port in config/config.yaml."]))
    for name, reason in skipped.items():
        print(f"{name} will not be tested: {reason}")
        log.warning(f"{name} will not be tested: {reason}")
    return ready, skipped


def print_run_report(framework: AmmeterTestFramework, run: dict):
    """Print what one ammeter's sampling gave: counts, timing, the readings, the statistics and the distinct errors."""
    readings = successful_readings(run)
    max_delay_ms = max(sample["offset_s"] - sample["scheduled_s"] for sample in run["samples"]) * 1000
    print(f"  {run['ammeter_type']:<10} {len(readings)}/{run['measurements_count']} ok, "
          f"{run['sampling_frequency_hz']:g} Hz over {run['total_duration_seconds']:g} s, "
          f"max delay {max_delay_ms:.1f} ms")
    print("    current (A):", ", ".join(format_number(current) for current in readings))
    metrics = framework.analyze(run)["metrics"]
    print("    statistics (A):", ", ".join(f"{name} {format_number(value)}" for name, value in metrics.items()))
    for error in sorted({sample["error"] for sample in run["samples"] if sample["error"]}):
        print(f"    error: {error}")


def print_ranking(framework: AmmeterTestFramework, runs: list[dict]):
    """Print the ammeters from the most to the least consistent, with their relative spread."""
    print("\nConsistency ranking (std dev / mean, lower is better; not a measure of accuracy):")
    for place, entry in enumerate(framework.compare_ammeters(runs)["ranking"], start=1):
        print(f"  {place}. {entry['ammeter_type']:<10} {format_number(entry['relative_spread'], '.1%'):>7}  "
              f"({entry['samples_used']} readings, {entry['samples_failed']} failed)")


def run_tests(framework: AmmeterTestFramework) -> dict[str, str]:
    """Sample every ammeter that could start, report and save the results. Returns the skipped ammeters."""
    try:
        framework.selected_metrics()  # Before any emulator starts: a bad statistics list must not cost a whole run
    except ValueError as error:
        sys.exit(f"Invalid analysis.statistical_metrics in config.yaml: {error}")
    ready, skipped = start_emulators(framework)
    try:
        runs = [framework.run_sampling(ammeter_type) for ammeter_type in ready]
    except (ValueError, OverflowError) as error:  # Bad testing.sampling values; OverflowError: absurdly large ones
        sys.exit(f"Invalid testing.sampling in config.yaml: {error}")

    print("\nResults:")
    for run in runs:
        print_run_report(framework, run)
    print_ranking(framework, runs)
    if skipped:
        print("\nNot tested (port unavailable):")
        for name, reason in skipped.items():
            print(f"  {name:<10} {reason}")

    print(f"\nSaved as run {framework.save_results(runs, skipped)}")
    return skipped


def show_saved_runs(framework: AmmeterTestFramework):
    """--list: print every saved run, oldest first, or say that there are none."""
    saved_runs = framework.list_results()
    for saved in saved_runs:
        details = saved["error"] or f"{saved['created']}  {', '.join(saved['ammeters'])}"
        print(f"{saved['run_id']}  {details}")
    if not saved_runs:
        print(f"No saved runs in '{framework.results_dir}'")


def show_comparison(framework: AmmeterTestFramework, first_id: str, second_id: str):
    """--compare: print each statistic of two saved runs and its change, and log one table per ammeter."""
    try:
        comparison = framework.compare_results(first_id, second_id)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:  # The last two: a wrong shape
        sys.exit(f"Cannot compare: {error}")

    if not comparison["same_sampling"]:
        print("Warning: the two runs used different sampling settings")
    for name, metrics in comparison["ammeters"].items():
        print(name)
        table = [f"{'':<8}  {first_id}  {second_id}  {'Change':>10}"]  # Each value is as wide as its run ID
        for metric, values in metrics.items():
            first, second, change = (format_number(values[key]) for key in ("first", "second", "change"))
            print(f"  {metric:<8} {first:>10} -> {second:>10}   change {change}")
            table.append(f"{metric:<8}  {first:>{len(first_id)}}  {second:>{len(second_id)}}  {change:>10}")
        log.info("\n".join([f"Comparison of {name}:", *table]))  # One table per ammeter
    if comparison["not_in_both"]:
        print("Only in one run:", ", ".join(comparison["not_in_both"]))


def plot_run(framework: AmmeterTestFramework, run_id: str):
    """--plot: draw every plot type of analysis.visualization.plot_types for a saved run."""
    visualization = framework.setting("analysis", "visualization")
    if not visualization.get("enabled", True):
        sys.exit("Charts are turned off (analysis.visualization.enabled in the config)")
    kinds = visualization.get("plot_types") or ["time_series"]
    unsupported = [kind for kind in kinds if kind not in CHARTS]
    if unsupported:
        sys.exit(f"Unsupported plot types {unsupported}. Available: {list(CHARTS)}")

    try:
        record = framework.load_results(run_id)
        for kind in kinds:
            draw, ending = CHARTS[kind]
            chart = framework.results_dir / f"{run_id}{ending}.png"
            draw(record, chart)
            log.info(f"Chart ({kind}) saved to {chart}")
            print(f"Chart saved to {chart}")
    except ImportError:
        sys.exit("Charts need matplotlib: install the libraries in requirements.txt")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:  # The last two: a wrong shape
        sys.exit(f"Cannot plot: {error}")
