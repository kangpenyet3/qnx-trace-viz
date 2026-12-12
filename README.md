# qnx-trace-viz

Turn a QNX 8.0 kernel trace into an interactive, self-contained HTML timeline — no server, no dependencies, no QNX host required to read it.

> **Screenshot:** open `samples/sensor-demo.html` in a browser — a pre-generated example report (500 ms synthetic sensor trace, 11 threads, 2 CPUs).

## Features

- **Per-thread timeline** — every thread's RUNNING / READY / BLOCKED segments on a zoomable, scrollable timeline, grouped by process and CPU.
- **Scheduling latency** — time from a thread becoming READY (`THREADY`) to actually running (`THRUNNING`), with p50 / p95 / max / standard deviation per thread.
- **Interrupt spans** — `INT_ENTR` → `INT_EXIT` spans overlaid on the timeline, with per-interrupt statistics.
- **CPU utilization** — per-CPU busy/idle breakdown (the idle thread is `procnto`, pid 1, tid 1).
- **Terminal summary** — a compact statistics table printed to stdout, or saved as JSON with `--json`.
- **Self-contained HTML report** — a single `.html` file with everything inlined; open it offline in any modern browser, no server needed.
- **Zero dependencies** — Python 3.10+ standard library only.

## Quick start

```bash
git clone https://github.com/kangpenyet3/qnx-trace-viz.git
cd qnx-trace-viz
python -m qnx_trace_viz samples/sensor-demo.txt -o report.html
```

Then open `report.html` in a browser. No build step, no virtualenv, no `pip install`.

Requirements: Python 3.10 or newer. Nothing else.

## Usage

```
python -m qnx_trace_viz TRACE_FILE [-o REPORT.html] [--json OUT.json]
                                   [--stats-only] [--title TITLE]
                                   [--cycles-per-sec N]
```

| Flag | Description |
| --- | --- |
| `TRACE_FILE` | Path to a `traceprinter` text output file (positional, required). |
| `-o REPORT.html`, `--output REPORT.html` | Write a self-contained interactive HTML report to this path. Without `-o`, only the statistics summary is printed to stdout. |
| `--json OUT.json` | Also write the statistics summary as JSON to `OUT.json`. Can be combined with `-o` or used on its own. |
| `--stats-only` | Print only the statistics summary to stdout; do not write an HTML report even if `-o` is given. |
| `--title TITLE` | Title shown in the HTML report (and used as the report heading). Defaults to the trace file name. |
| `--cycles-per-sec N` | Timestamp cycles per second, used to convert cycle counts to microseconds. Overrides the `TRACE_CYCLES_PER_SEC` value found in the trace header, if any. |

Examples:

```bash
# Statistics summary only, printed to the terminal
python -m qnx_trace_viz trace.txt

# Interactive HTML report
python -m qnx_trace_viz trace.txt -o report.html

# HTML report + machine-readable statistics
python -m qnx_trace_viz trace.txt -o report.html --json stats.json --title "Sensor demo — SCHED_FIFO"

# Statistics only, as JSON (no HTML)
python -m qnx_trace_viz trace.txt --json stats.json --stats-only

# Override the cycles-per-second rate from the trace header
python -m qnx_trace_viz trace.txt -o report.html --cycles-per-sec 2500000000
```

## Input format

The input is the plain-text output of QNX `traceprinter`, as produced by:

```bash
tracelogger -f /tmp/trace.kev
traceprinter -f /tmp/trace.kev -o trace.txt
```

(`traceprinter` with no `-f` reads `/dev/shmem/tracebuffer.kev` by default.)

### Example lines

```
TRACE_CYCLES_PER_SEC:: 2500000000
t:0x0000000123abcd CPU:00 THREAD  :THRUNNING     pid:1 tid:1
t:0x0000000123abce CPU:00 THREAD  :THREADY       pid:42 tid:3
t:0x0000000123abcf CPU:01 INTERRUPT:INT_ENTR      id:16
t:0x0000000123abd0 CPU:01 INTERRUPT:INT_EXIT      id:16
```

The tool also accepts the `traceprinter -p "%t"` format as a fallback (same event fields, different timestamp rendering).

### Cycles to microseconds

Timestamps in the trace are cycle counts. They are converted to microseconds using the cycles-per-second rate, taken in this order:

1. `--cycles-per-sec N` on the command line, if given;
2. the `TRACE_CYCLES_PER_SEC:: <value>` header line in the trace file, if present;
3. otherwise the tool cannot convert to wall time and reports an error — pass `--cycles-per-sec` explicitly.

### Thread states

Thread state is derived from the `THREAD` event class:

| Event | Derived state |
| --- | --- |
| `THRUNNING` | RUNNING — the thread is executing on a CPU. |
| `THREADY` | READY — the thread is runnable and waiting for a CPU. |
| Other `TH*` events (e.g. `THRECEIVE`, `THREPLY`, `THSEND`, `THWAIT`, `THSTOPPED`) | BLOCKED — the thread is waiting on a kernel object, a message, or a timer. |

A thread's state at any instant is the state implied by its most recent `THREAD` event. Segments are cut whenever a new event for that thread arrives, and at the end of the trace.

### Interrupts

`INT_ENTR` opens an interrupt span and the matching `INT_EXIT` (same interrupt id, same CPU) closes it. Spans are shown on the timeline over the thread that was interrupted, and are aggregated per interrupt id in the statistics.

## Statistics explained

The terminal summary, the JSON output, and the statistics panel of the HTML report all show the same metrics.

| Metric | Definition |
| --- | --- |
| **Run time** | Total time a thread spent in the RUNNING state. |
| **Ready time** | Total time a thread spent in the READY state (runnable, waiting for a CPU). |
| **Blocked time** | Total time a thread spent in the BLOCKED state (waiting on a message, mutex, timer, etc.). |
| **Run slices** | Number of separate RUNNING segments for a thread — i.e. how many times it was scheduled onto a CPU. |
| **Scheduling latency** | For each `THREADY` → `THRUNNING` transition of a thread, the time between the two events: how long the thread waited to be scheduled after becoming runnable. Reported per thread as **p50** (median), **p95**, **max**, and **standard deviation**. A high p95 or max next to a low p50 points at occasional scheduling delays rather than steady load. |
| **CPU utilization** | Per CPU, the fraction of the traced interval spent non-idle. The idle thread is `procnto` (pid 1, tid 1); time it spends RUNNING counts as idle. Utilization = 1 − (idle time / traced interval). |
| **Interrupt stats** | Per interrupt id: count of spans, total time spent in the handler, and average / maximum span duration. |
| **Dropped buffers** | Buffers the kernel dropped because the trace buffer filled faster than `tracelogger` drained it (reported by `tracelogger`/`traceprinter` in the trace). A non-zero count means the trace has gaps — events between the dropped buffers are missing, so latencies and totals for that window are lower bounds, not exact values. |

## How it uses QNX 8.0

- **Capture:** `tracelogger` (QNX 8.0, part of the QNX Software Development Platform) records kernel events into a `.kev` file; `traceprinter` converts that binary log to the text this tool reads.
- **Instrumented kernel:** the trace comes from the instrumented kernel (`procnto-instr`). No application changes are needed — the kernel itself emits the events.
- **Event classes used:** `THREAD` (thread state transitions: `THRUNNING`, `THREADY`, and the other `TH*` blocking events), `INTERRUPT` (`INT_ENTR` / `INT_EXIT`), plus the `TRACE_CYCLES_PER_SEC` header for time conversion.

The tool itself is a host tool: it runs on Linux/macOS/Windows with Python 3.10+ and never needs to run on the QNX target.

## Capturing a real trace

See [docs/codelab-qnx-trace-qemu.md](docs/codelab-qnx-trace-qemu.md) — *"Capturing and Reading Your First Kernel Trace on QNX 8.0 (QEMU)"*. It walks through getting the free QNX 8.0 SDP via QNX Everywhere, booting the Quick Start Target Image in QEMU, capturing a trace with `tracelogger`, and reading the resulting report with this tool. No prior QNX experience assumed.

## Project structure

```
qnx-trace-viz/
├── qnx_trace_viz/        # The tool (Python 3.10+, stdlib only)
│   ├── __main__.py       # CLI entry point: `python -m qnx_trace_viz`
│   ├── __init__.py
│   ├── __main__.py       # `python -m qnx_trace_viz` entry point
│   ├── cli.py            # command-line interface
│   ├── parser.py         # traceprinter text parsing
│   ├── stats.py          # thread states, interrupt spans, statistics
│   └── html.py           # self-contained HTML report generation
├── samples/
│   ├── generate_sample.py  # deterministic synthetic trace generator
│   ├── sensor-demo.txt   # Example traceprinter output
│   └── sensor-demo.html  # Example generated report
├── tests/                # Unit tests (unittest, stdlib only)
├── docs/
│   └── codelab-qnx-trace-qemu.md
├── README.md
├── LICENSE
└── .gitignore
```

## Development

Run the test suite (stdlib `unittest`, no extra dependencies):

```bash
python -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).

## Hackathon note

Built for the **QNX Global Hackathon 2026**, category **Developer Tooling & Host Tools**. Submission page: <https://qnx.devpost.com/> (rules: <https://qnx.devpost.com/rules>). The project is free to use and will remain publicly available for judging through the end of the judging period (January 2027).
