# Ammeter Testing Framework

Emulators for three ammeters (Greenlee, ENTES and CIRCUTOR) and a framework that samples them, analyses the readings and archives the results. Each emulator runs on its own thread and answers current measurement requests over TCP on `localhost`.

## Project Structure

- `main.py`: The command line: reads the options and starts the chosen command.
- `Ammeters/`
  - `base_ammeter.py`: Base class (TCP server) for all ammeter emulators.
  - `Greenlee_Ammeter.py`, `Entes_Ammeter.py`, `Circutor_Ammeter.py`: The emulators.
  - `registry.py`: The emulator class of each ammeter name; the one place to add a new ammeter (see [Adding an Ammeter](#adding-an-ammeter)).
  - `client.py`: Client that requests a current measurement.
- `src/`
  - `testing/test_framework.py`: `AmmeterTestFramework`, the testing API.
  - `tests/`: Automated tests; see [Running the Tests](#running-the-tests). `conftest.py` holds the pytest fixtures (`step`, `emulators`, `archive`, `stand_in`, the per-test log), which every test file gets without importing them.
  - `utils/config.py`: Loads the YAML configuration.
  - `utils/logger.py`: `TestLogger`, which writes a log file for each execution, and the logging of crashes in emulator threads.
  - `utils/Utils.py`: Shared functions (random numbers, number formatting, charts) and the work behind each `main.py` command, including starting the emulators.
  - `utils/test_helpers.py`: What the tests share, apart from fixtures: constants (ports, expected ranges), `make_framework`, `known_run`, `copy_project`, `run_main`, stand-in ports and the helpers of the busy-port and invalid-input tests. Not used by `main.py`.
- `config/config.yaml`: Sampling, ammeter, analysis and result settings.
- `runners/`: pytest settings files that run all the tests or one group; see [Running the Tests](#running-the-tests).
- `results/`: Saved test runs, charts and logs. Created by the first execution. It ships with [sample results](#sample-results).
- `Exam/`: The exercise specification.

## Setup

Requires Python 3.11 or newer, PyYAML, Matplotlib for charts and pytest for the tests (all in `requirements.txt`). Run all commands from the project root.

Windows:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Linux or macOS:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Running, Comparing and Visualizing Tests

The steps use the Windows path. On Linux or macOS, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`.

### 1. Run a test

```powershell
.\.venv\Scripts\python.exe main.py
```

This starts the emulators, samples every ammeter in the config and prints, for each one:

- how many measurements succeeded, the sampling rate and duration, and the largest delay;
- the readings and their statistics;
- any distinct errors.

It then prints the consistency ranking, saves the run and names the log file. With the default settings it takes about 15 seconds. Ammeters are sampled one at a time, not in parallel, so their readings are not taken at the same moment. Each ammeter needs its port (5000-5002). If a port is busy, that ammeter is skipped and the others are tested; see [Busy Ports](#busy-ports).

### 2. Find the run IDs

```powershell
.\.venv\Scripts\python.exe main.py --list
```

Lists the saved runs, oldest first. A run ID has the form `YYYY-MM-DD_HH-MM-SS_xxxx`: the local time the execution started, then a random code, its unique ID. Result files and test logs therefore sort by time. The log file of that execution starts with the same ID. A test run also prints its own ID on the line `Saved as run ...`.

### 3. Compare two runs

Run a test at least twice, then give the two IDs:

```powershell
.\.venv\Scripts\python.exe main.py --compare ID1 ID2
```

For each ammeter and statistic it shows the value in `ID1`, the value in `ID2` and the change. It warns if the two runs used different sampling settings.

The log of this execution also holds one table per ammeter, with `ID1`, `ID2` and `Change` as the column headers.

### 4. Visualize a run

```powershell
.\.venv\Scripts\python.exe main.py --plot RUN_ID
```

Saves one image for each type in `analysis.visualization.plot_types` (both by default); open them with any image viewer. Each chart has one panel per ammeter, because their ranges differ widely.

**`time_series`** is saved as `results/RUN_ID.png`:

- readings over time, with a dashed line at the median;
- failed readings as red crosses on the bottom edge, with a gap in the line;
- a logarithmic scale on a panel whose maximum is more than 10 times its median.

**`histogram`** is saved as `results/RUN_ID_histogram.png`: how often each current occurred.

- the successful readings only, in 5 to 20 equal bars (about twice the square root of the number of readings);
- a dashed line at the median;
- the panel title says how many readings failed; an ammeter with no successful reading says so instead of a chart;
- a logarithmic current axis, with bars of equal width in the logarithm, on a panel whose maximum is more than 10 times its median.

### Using the framework from code

The emulators (or devices) must already be listening, as `main.py` arranges.

```python
from src.testing.test_framework import AmmeterTestFramework

framework = AmmeterTestFramework()
reading = framework.run_test("greenlee")      # one measurement
run = framework.run_sampling("greenlee")      # measurements on a schedule
stats = framework.analyze(run)                # statistics
ranking = framework.compare_ammeters([run])   # consistency ranking (pass one run per ammeter)
run_id = framework.save_results([run])        # archive
```

## Running the Tests

Run from the project root. Each file in `runners/` runs one set of tests:

| File | Runs | Tests |
|---|---|---|
| `runners/pytest.ini` | all three test files | 90 |
| `runners/sanity.ini` | valid ports and data | 19 |
| `runners/invalid.ini` | ports that do not exist and other invalid input | 31 |
| `runners/functional.ini` | what the framework does, and busy ports | 40 |

Windows:

```powershell
.\.venv\Scripts\python.exe -m pytest -c runners/pytest.ini --rootdir=.
.\.venv\Scripts\python.exe -m pytest -c runners/sanity.ini --rootdir=.
.\.venv\Scripts\python.exe -m pytest -c runners/invalid.ini --rootdir=.
.\.venv\Scripts\python.exe -m pytest -c runners/functional.ini --rootdir=.
```

Linux or macOS:

```sh
.venv/bin/python -m pytest -c runners/pytest.ini --rootdir=.
```

- `-c` chooses the settings file. pytest does not look inside `runners/` by itself, so plain `python -m pytest` no longer runs the tests: it stops with an import error.
- `--rootdir=.` tells pytest that the project root is the current folder. Without it the tests still run, but their names start with `runners` instead of the file name.
- Add `-v` to see each test name, or `-k` to pick tests by name, such as `-k busy`.
- A new test file goes into `python_files` in `runners/pytest.ini`.
- Stop `main.py` first when running `pytest.ini` or `sanity.ini`: the tests of the configured ports use them.

Each file follows its name, and together they cover the requirements in the specification (number of tests in brackets):

| Specification | `sanity.py` (19) | `invalid.py` (31) | `functional.py` (40) |
|---|---|---|---|
| Before You Start: `main.py` returns data | full run of `main.py` | | |
| 1. Unified measurement API | valid readings with the same fields from every ammeter and sample | unknown ammeter, wrong port or command, bad reply; a failure has the same fields as a result | |
| 2. Sampling | valid readings; configured count, duration and frequency | settings that cannot be sampled | any two settings give the third; samples on schedule, also after a slow one |
| 3. Analysis, with bonuses | statistics are consistent | unknown statistic, unsupported chart; a run with no readings | the five statistics on known readings; time-series chart and histogram images (also in `sanity.py`: its name and size) |
| 4. Result management | a saved run reads back unchanged; an empty archive, the count of listed runs, two runs compared | unknown or damaged run; failures are archived | unique IDs, metadata, earlier runs never change, list, compare, `--list` and `--compare`; a run added or deleted, an ammeter in only one run, a run compared with itself |
| 5. Accuracy assessment | | a silent ammeter is never the most reliable | ranking across ammeter types, independent of the current range |
| Flexibility and extension | a new ammeter and a new config file | an ammeter without an emulator class is refused with a message | |
| Error handling and reporting | the report from `main.py` | 5 s timeout, missing or empty config, exit code 1, an unknown statistic stops `main.py` before sampling | simulated errors are reported and counted |
| Busy and impossible ports | configured ports open | impossible ports, invalid `busy_ports` | busy ammeters skipped, all busy stops, a freed port works again |
| Minimal libraries | measuring does not load matplotlib | | |

The tests use your `config.yaml` ports and commands, but turn error simulation and `busy_ports` off and take short samples, so your settings do not change the outcome. They save no results in your `results/` folder: runs go to temporary folders, and `main.py` runs in a temporary copy of the project. The only files they add are their logs.

### Test logs

Each test writes its own file, `results/logs/{name}.log`, where `{name}` is the test's name (a test that runs once per input, such as `test_statistics_for_more_data_sets[identical]`, gets one file for each). The file holds the latest run of that test:

```
START  the test and the run ID
STEP   what the step does
PASS   the step (or FAIL, ERROR, SKIP)
END    PASSED, FAILED or SKIPPED, and how many steps passed
```

Between those lines is whatever the framework and the emulators logged while the test ran.

| Level | In a test log |
|---|---|
| `INFO` | The test starts and ends; a step starts and passes |
| `DEBUG` | The values a step saw: readings, results, messages, `main.py` output |
| `WARNING` | A condition set up on purpose (busy port, bad reply, bad file) or a skip |
| `ERROR` | A failed check or test, or an unexpected error with its traceback (written by `log.exception`) |
| `CRITICAL` | A configured-port test cannot start, because no configured port is free |

A passing test can still have `ERROR` lines from `ammeter.emulator`, where it makes ports busy or impossible on purpose. To see only the test steps, search for `ammeter.tests`. In a new test (a function in a file of `src/tests`), ask for the `step` fixture and write `with step("what it does"):`; the log file is created automatically.

### Which specification bullet a test shows

Every test has one or more comment lines above it that start with `# Spec:` and name the bullet of `Exam/ammeter-test-specification.md` that the test demonstrates, as `section > "bullet text"`. They cover the numbered sections 1-5, Before You Start, the Evaluation Criteria, the Bonus Challenges and the Technical Constraints. To list the tests of one bullet, search the test files for the text, for example `# Spec: 2. Measurement Sampling` or `Evaluation Criteria > "3.`. The "Accuracy" bullet *Determine relative accuracy* has no test, because it needs a reference current (see below).

The chart test is skipped if matplotlib is not installed. Relative accuracy needs a known reference current, which the emulators do not have, so only consistency is tested.

## Sample Results

`results/` holds the output of real executions with the default settings (100 of 100 readings per ammeter, error simulation off), so that the results can be seen without running anything. The first run is `2026-12-27_08-31-33_1b42` and the second `2026-12-27_08-31-48_8355`.

### Example files

| File | What it is | Made by |
|---|---|---|
| `results/2026-12-27_08-31-33_1b42.json` | The first saved run: samples, statistics and metadata (Python version, system, settings) of all three ammeters | `main.py` |
| `results/2026-12-27_08-31-48_8355.json` | The second saved run, for comparing | `main.py` |
| `results/sample_run.txt` | The report the first run printed (from `Results:` on, without the emulators' start-up lines): readings, statistics, the consistency ranking | `main.py` |
| `results/sample_compare.txt` | Each statistic of the two runs, with the change | `main.py --compare 2026-12-27_08-31-33_1b42 2026-12-27_08-31-48_8355` |
| `results/2026-12-27_08-31-33_1b42.png` | The time-series chart of the first run | `main.py --plot 2026-12-27_08-31-33_1b42` |
| `results/2026-12-27_08-31-33_1b42_histogram.png` | The histogram of the first run | `main.py --plot 2026-12-27_08-31-33_1b42` |

The IDs of saved runs are listed by `main.py --list`.

### Example logs

The logs are in `results/logs/`. Git ignores them, so they exist only after an execution or a test run:

| File | What it is | Made by |
|---|---|---|
| `2026-12-27_08-31-33_1b42_test.log`, `2026-12-27_08-31-48_8355_test.log` | Every request, reply and measured value of a test run, named by its run ID | `main.py` |
| `YYYY-MM-DD_HH-MM-SS_list.log` | The list command | `main.py --list` |
| `YYYY-MM-DD_HH-MM-SS_compare.log` | The comparison, with one table per ammeter | `main.py --compare` |
| `YYYY-MM-DD_HH-MM-SS_xxxx_plot.log` | The chart command, named by the plotted test's unique ID | `main.py --plot` |
| `test_each_ammeter_returns_a_valid_reading.log` and one file for each other test | The steps of one test, ending in `PASSED`, `FAILED` or `SKIPPED` | the tests |

See [Logs](#logs) and [Test logs](#test-logs) for what each level holds. The readings are random, so a new run gives different numbers. To make new samples, follow [Running, Comparing and Visualizing Tests](#running-comparing-and-visualizing-tests).

## Evaluation Criteria and Deliverables

Where `Exam/ammeter-test-specification.md` is met:

| Criterion | Where |
|---|---|
| 1. Code quality and structure | One file per concern: emulators in `Ammeters/`, the testing API in `src/testing/test_framework.py`, the work behind each command in `src/utils/Utils.py`, `main.py` only reads the options. Shared helpers instead of copies; what is reused is in `src/utils/` |
| 2. Flexibility | Ports, commands, sampling, statistics, charts, error simulation and the results folder are all in `config/config.yaml`; any two of count, duration and frequency; a config file of your own can be loaded |
| 3. Comprehensive error handling | A failure is a result, never a crash; 5 s timeout; bad settings, results files and ports stop with one message (31 tests in `invalid.py`); a busy port skips only its ammeter; a wrong `statistical_metrics` is found before sampling |
| 4. Clear and informative result reporting | The `main.py` report (counts, rate, largest delay, statistics, ranking, errors, skipped ammeters), `--list`, `--compare`, `--plot`, a log per execution and per test |
| 5. Potential for extension and reuse | [Adding an Ammeter](#adding-an-ammeter) takes one config entry and one registry line; the framework can be used from code; results are plain JSON |

| Deliverable | Where |
|---|---|
| 1. Complete Python implementation | `main.py`, `Ammeters/`, `src/` |
| 2. README with usage instructions | This file: [Setup](#setup), [Running, Comparing and Visualizing Tests](#running-comparing-and-visualizing-tests), [Running the Tests](#running-the-tests) |
| 3. Sample test results | [Sample Results](#sample-results) |
| 4. Brief documentation explaining design decisions | [Design Decisions](#design-decisions), [Fixes to the Original Code](#fixes-to-the-original-code), [Libraries Installed](#libraries-installed) |

## Configuration

All settings are in `config/config.yaml`.

| Section | Setting | Meaning |
|---|---|---|
| `testing.sampling` | `measurements_count`, `total_duration_seconds`, `sampling_frequency_hz` | Set any two and leave the third `NULL` (count = duration x frequency) |
| `testing` | `busy_ports` | Ports to occupy on purpose, to test [busy ports](#busy-ports) (`[]`, the default, is off) |
| `ammeters` | `port`, `command` | Where each ammeter listens and what it answers to |
| `analysis` | `statistical_metrics` | Any of `mean`, `median`, `std_dev`, `min`, `max`; an empty list means all |
| `analysis.visualization` | `enabled`, `plot_types` | Turns `--plot` on or off; the plot types are `time_series` and `histogram` (an empty list draws `time_series`) |
| `result_management` | `directory` | Folder for saved runs and charts |
| `error_simulation` | `enabled`, `probability`, `types`, `delay_seconds` | Makes the emulators fail on purpose (off by default) |

A bad `testing.sampling` value, or an unknown name in `analysis.statistical_metrics`, stops `main.py` with a message that says what is wrong. The statistics are checked before any emulator starts.

## Adding an Ammeter

1. Write its emulator class in `Ammeters/`, like `Greenlee_Ammeter.py`: a `command` and a `measure_current()`.
2. Add one line to `EMULATORS` in `Ammeters/registry.py`.
3. Give it a `port` and a `command` under `ammeters` in `config/config.yaml`.

`run_test`, `run_sampling`, `analyze`, saving, `--compare`, `--plot` and the ranking then work with it unchanged. From code, step 3 alone is enough to measure a device that is already listening on its port (`framework.run_test(name)`, see [Using the framework from code](#using-the-framework-from-code)). `main.py` starts emulators, so it stops with a message that names any configured ammeter that is not in the registry.

## Ammeters

### Greenlee

- **Port**: 5000
- **Command**: `MEASURE_GREENLEE -get_measurement`
- **Measurement Logic**: Calculates current using voltage (1V - 10V) and resistance (0.1Ω - 100Ω).
- **Measurement method**: Ohm's Law: I = V / R

### ENTES

- **Port**: 5001
- **Command**: `MEASURE_ENTES -get_data`
- **Measurement Logic**: Calculates current using magnetic field strength (0.01T - 0.1T) and calibration factor (500 - 2000).
- **Measurement method**: Hall Effect: I = B * K

### CIRCUTOR

- **Port**: 5002
- **Command**: `MEASURE_CIRCUTOR -get_measurement`
- **Measurement Logic**: Calculates current using voltage values (0.1V - 1.0V) over a number of samples and a random time step (0.001s - 0.01s).
- **Measurement method**: Rogowski Coil Integration: I = ∫V dt

## Accuracy Assessment

`main.py` ranks the ammeters by **relative spread** (standard deviation / mean of the successful readings), lowest first. It has no unit, so ammeters with very different current ranges can be compared.

**This measures consistency (precision), not accuracy.** Accuracy needs a known reference current, and each emulator generates its own random current.

The emulators' readings are random, so the ranking can differ between runs, especially with few readings. Use at least 100 readings per ammeter (the default). The ranking describes the emulators' random ranges, not real instruments.

The ranking is not stored in the result files; it can be recalculated from any saved run:

```python
saved = framework.load_results(run_id)
framework.compare_ammeters(list(saved["ammeters"].values()))
```

## Logs

Each execution of `main.py` writes one log file to `results/logs/` (the tests write their own; see [Test logs](#test-logs)). Its name depends on the command:

| Command | Log file |
|---|---|
| Test run | `RUN_ID_test.log`, where `RUN_ID` is the ID of the run, so it matches the result file |
| `--plot` | `YYYY-MM-DD_HH-MM-SS_TEST_ID_plot.log`, where `TEST_ID` is the unique ID of the plotted test, the third part of its `run_id` |
| `--list` | `YYYY-MM-DD_HH-MM-SS_list.log` |
| `--compare` | `YYYY-MM-DD_HH-MM-SS_compare.log` |

The date and time in the last three names are those of that execution, matching the entries inside. Two `--list` or two `--compare` executions started in the same second share one file.

| Level | What is logged |
|---|---|
| `INFO` | Start and end, configuration loaded, emulators started, sampling, ranking, statistics, saved, listed, compared (with a table per ammeter) and plotted runs |
| `DEBUG` | Every request an emulator receives, its reply and each measured value |
| `WARNING` | Failed measurements, unknown commands, simulated errors |
| `ERROR` | A command that stopped, an emulator that could not start, unexpected errors with their traceback |

A test run writes a few lines for every measurement. Log times, run IDs and a saved run's `created` value are local time, without a UTC offset. Sample timestamps in result files are UTC. Log files are not deleted automatically, and Git ignores them.

## Error Simulation

To see the error handling at work, set `error_simulation.enabled: true` in `config/config.yaml` and run `main.py`. Each request is then affected with the given `probability`, by one of the listed `types`:

| Type | What the emulator does | What the framework records |
|---|---|---|
| `no_reply` | Closes the connection without answering | `error`: no data received |
| `bad_value` | Replies `ERR` | `error`: `ValueError` |
| `delay` | Waits `delay_seconds` before answering | `ok`, with later samples starting late; `TimeoutError` if the wait exceeds 5 s |

Failed readings are left out of the statistics and counted. Saved runs record the `error_simulation` settings, so a run with injected errors can be told apart from a normal one. Set `enabled: false` again afterwards.

## Busy Ports

An ammeter is tested only if its own emulator could open its port. When a port is busy:

| Situation | What `main.py` does | Exit code |
|---|---|---|
| All ports free | Tests all three ammeters | 0 |
| One or two ports busy | Names the skipped ammeters, tests the others and saves the run | 1 |
| All ports busy | Stops; nothing is sampled or saved | 1 |

A partial run lists the skipped ammeters and the reasons on screen, in the log and in the result file (`metadata.skipped`). The exit code is 1 so that a script or CI job does not count it as a full pass. `--list`, `--compare` and `--plot` work with partial runs; `--compare` reports ammeters that are in only one run. A port that is not a valid number is treated the same way.

### Trying it from the config

To occupy ports on purpose, without starting a second program, list them in `config/config.yaml`:

```yaml
testing:
  # sampling: stays as it is
  busy_ports: [5000]
```

`[5000]` skips Greenlee, `[5001, 5002]` tests Greenlee only, and `[5000, 5001, 5002]` stops the run. `[]` or no setting turns it off. A port no ammeter uses, such as `[6000]`, has no effect. Set it back to `[]` afterwards.

## Design Decisions

- **One result format.** Every measurement returns `ammeter_type`, `status`, `current_a`, `timestamp` and `error`, on success and on failure.
- **Failures are data.** A refused connection, timeout, missing or invalid reply is recorded and sampling continues. Mistakes in the test setup (unknown ammeter, impossible sampling settings, unknown metric) raise `ValueError`.
- **Schedule from the start time.** Sample *n* is due at *n / frequency*, so delays do not accumulate. A measurement slower than the period makes later samples late; none are skipped, and each records `scheduled_s` and `offset_s`.
- **Statistics use successful samples only.** Standard deviation is the sample standard deviation (n - 1); a metric without enough data is empty.
- **JSON files for the archive.** Readable, no database, and never overwritten. Each holds the samples, statistics, settings, Python version and operating system. One ID per execution, in local time, names the saved run and the log; a second save in the same execution adds `_02`. Samples are stamped in UTC.
- **Sample only our own emulators.** An ammeter whose emulator cannot open its port is skipped, so its readings cannot come from another program. Each ammeter is independent of the others.
- **Check settings before measuring.** The sampling values and the list of statistics are validated up front, so a typo does not cost a 15 s run that is then not saved.
- **Standard library where possible.** Statistics, timing and storage need no extra packages.

## Fixes to the Original Code

| Problem | Fix |
|---|---|
| Emulators started on ports 5001-5003 instead of 5000-5002 | Ports corrected |
| Requests sent shortened commands, so no data came back | Full commands sent |
| CIRCUTOR expected an extra `-current` in its command | Command now matches this README |
| Measurement requests were commented out | Restored |
| Client printed the value but did not return it, and could wait forever | Returns the value; 5 s timeout |
| `test_framework.py` did not import `Dict` (fails on Python 3.12) | Import added |
| Before Python 3.15, Windows with output sent to a file or pipe: the Greenlee emulator crashed on the `Ω` in its log line | The line prints `Ohm` |
| Before Python 3.15, Windows: the config was read with the system's legacy encoding | Read as UTF-8 |
| Ammeter settings and sampling values in the config were empty or commented out | Filled in |
| On Linux, restarting within about a minute failed with `Address already in use` | `base_ammeter.py` sets `SO_REUSEADDR` on non-Windows systems |
| With a port already in use, the program carried on and read from whatever was listening | That ammeter is skipped and named; `main.py` stops if none can be tested |

## Libraries Installed

- **PyYAML**: reads `config/config.yaml`.
- **Matplotlib**: draws the charts (time series and histogram) for `main.py --plot`; tests run without it. It installs its own dependencies, including numpy and pillow.
- **pytest**: finds and runs the tests in `src/tests`; not needed to run `main.py`. It installs pluggy, iniconfig, packaging, Pygments and, on Windows, colorama.

The other libraries previously listed in `requirements.txt` (scipy, seaborn, pandas) are not used and were removed.

## Testing Status and Known Limitations

The full suite (90 tests) and a real `main.py` run with `--list`, `--compare` and `--plot` were last run on Windows 11 with Python 3.15 and on Ubuntu (WSL, Python 3.14), where all pass, charts included. Earlier versions of the project also passed on Windows with Python 3.11 to 3.14.

- **Run one `main.py` at a time.** A second one finds the ports busy and stops.
- **macOS:** untested. Port 5000 is often taken by AirPlay Receiver; if so, change it in `config/config.yaml`.
- Run from the project root: the config and results paths are relative to the current folder.
- The emulators produce independent random values, so the readings cannot show which ammeter is more accurate.
- macOS is the only system where charts have not been drawn.
