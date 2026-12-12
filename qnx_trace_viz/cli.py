"""Command-line interface for qnx-trace-viz.

Usage::

    python -m qnx_trace_viz TRACE_FILE [-o REPORT.html] [--json OUT.json]
        [--stats-only] [--title TITLE] [--cycles-per-sec N]

Without ``-o`` a stats summary is printed to stdout.  With ``-o`` an
HTML report is written via ``qnx_trace_viz.html.render_report`` (that
module is owned by a parallel workstream, so it is imported lazily
inside the function that needs it).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .parser import parse_file

__all__ = ["main"]


def _fmt_us(value: float) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.3f} s"
    if value >= 1_000:
        return f"{value / 1_000:.3f} ms"
    return f"{value:.1f} us"


def _print_summary(data: dict) -> None:
    meta = data["meta"]
    stats = data["stats"]
    glob = stats["global"]
    print(f"Source:      {meta['source_file']}")
    print(f"Duration:    {_fmt_us(meta['duration_us'])} ({meta['duration_us']:.1f} us)")
    print(
        f"Events:      {meta['parsed_events']} parsed, "
        f"{meta['unparsed_lines']} unparsed lines"
    )
    print(f"Processes:   {glob['processes']}   Threads: {glob['threads']}")
    if meta["cycles_per_sec"]:
        print(f"Cycles/sec:  {meta['cycles_per_sec']}")
    print(f"CPUs:        {meta['cpus']}")
    if glob["dropped_buffers"]:
        print(f"Dropped buffers (CONTROL sequence gaps): {glob['dropped_buffers']}")

    print("\nCPU utilisation:")
    for cpu in stats["per_cpu"]:
        print(
            f"  CPU {cpu['cpu']:>2}: busy {_fmt_us(cpu['busy_us']):>10}  "
            f"idle {_fmt_us(cpu['idle_us']):>10}  "
            f"util {cpu['utilization'] * 100:5.1f}%"
        )

    print("\nTop threads by runtime:")
    ranked = sorted(stats["per_thread"], key=lambda t: t["run_us"], reverse=True)
    for th in ranked[:5]:
        print(
            f"  {th['label']:<40} run {_fmt_us(th['run_us']):>10}  "
            f"slices {th['run_slices']:>3}  switches {th['switches']:>3}"
        )
    if not ranked:
        print("  (none)")

    print("\nInterrupts:")
    if stats["interrupts"]:
        for intr in stats["interrupts"]:
            irq = intr["irq"] if intr["irq"] != "unknown" else "unknown"
            print(
                f"  IRQ {irq}: count {intr['count']:>4}  "
                f"total {_fmt_us(intr['total_us']):>10}  "
                f"mean {_fmt_us(intr['mean_us']):>10}  "
                f"max {_fmt_us(intr['max_us']):>10}"
            )
    else:
        print("  (none)")

    print("\nScheduling latency (THREADY -> THRUNNING):")
    total_count = sum(t["sched_latency"]["count"] for t in stats["per_thread"])
    if total_count:
        weighted = sum(
            t["sched_latency"]["mean_us"] * t["sched_latency"]["count"]
            for t in stats["per_thread"]
            if t["sched_latency"]["count"]
        )
        max_lat = max(
            t["sched_latency"]["max_us"]
            for t in stats["per_thread"]
            if t["sched_latency"]["count"]
        )
        print(
            f"  samples {total_count}  mean {_fmt_us(weighted / total_count)}  "
            f"max {_fmt_us(max_lat)}"
        )
        for th in sorted(
            stats["per_thread"],
            key=lambda t: t["sched_latency"]["count"],
            reverse=True,
        )[:3]:
            lat = th["sched_latency"]
            if lat["count"]:
                print(
                    f"  {th['label']:<40} n={lat['count']:>3}  "
                    f"mean {_fmt_us(lat['mean_us']):>10}  "
                    f"p95 {_fmt_us(lat['p95_us']):>10}  "
                    f"max {_fmt_us(lat['max_us']):>10}"
                )
    else:
        print("  (no THREADY -> THRUNNING pairs)")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qnx-trace-viz",
        description="Parse a QNX traceprinter text file and report statistics.",
    )
    parser.add_argument("trace_file", help="traceprinter text file to parse")
    parser.add_argument("-o", "--output", metavar="REPORT.html",
                        help="write an HTML report to this file")
    parser.add_argument("--json", metavar="OUT.json",
                        help="write the parsed JSON dict to this file")
    parser.add_argument("--stats-only", action="store_true",
                        help="only print stats, do not generate HTML")
    parser.add_argument("--title", default=None,
                        help="title for the HTML report")
    parser.add_argument("--cycles-per-sec", type=int, default=None,
                        help="override TRACE_CYCLES_PER_SEC from the header")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    try:
        data = parse_file(args.trace_file, cycles_per_sec=args.cycles_per_sec)
    except FileNotFoundError:
        print(f"error: file not found: {args.trace_file}", file=sys.stderr)
        return 1
    except IsADirectoryError:
        print(f"error: not a file: {args.trace_file}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: cannot read {args.trace_file}: {exc}", file=sys.stderr)
        return 1

    unparsed = data["meta"]["unparsed_lines"]
    if unparsed:
        print(f"warning: {unparsed} unparsed line(s)", file=sys.stderr)

    if args.json:
        try:
            Path(args.json).write_text(
                json.dumps(data, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            print(f"error: cannot write {args.json}: {exc}", file=sys.stderr)
            return 1

    if args.output and not args.stats_only:
        # Lazy import: html.py is written by a parallel workstream.
        try:
            from .html import render_report
        except ImportError as exc:
            print(f"error: HTML renderer unavailable: {exc}", file=sys.stderr)
            return 1
        title = args.title or f"QNX Trace Report — {data['meta']['source_file']}"
        html = render_report(data, title)
        try:
            Path(args.output).write_text(html, encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write {args.output}: {exc}", file=sys.stderr)
            return 1
        print(f"HTML report written to {args.output}")

    _print_summary(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
