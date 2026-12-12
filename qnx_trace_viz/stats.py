"""Statistics over a parsed QNX trace (see ``parser.parse_text``).

``compute_stats(parsed)`` fills ``parsed["stats"]`` in place and also
returns the stats dict.  It is defensive: hand-built ``parsed`` dicts
missing optional keys still work.
"""

from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict

__all__ = ["compute_stats"]

# The idle thread: pid 1 / tid 1 (procnto). Its RUNNING time is not busy.
IDLE_PID = 1
IDLE_TID = 1

_SEQUENCE_RE = re.compile(r"sequence\s*=\s*(\d+)")


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Linear-interpolation percentile (``pct`` in 0..100)."""
    n = len(sorted_values)
    if n == 1:
        return float(sorted_values[0])
    rank = pct / 100.0 * (n - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return float(sorted_values[int(rank)])
    frac = rank - lo
    return float(sorted_values[lo] * (1 - frac) + sorted_values[hi] * frac)


def _latency_stats(latencies: list[float]) -> dict:
    if not latencies:
        return {
            "count": 0,
            "mean_us": None,
            "p50_us": None,
            "p95_us": None,
            "max_us": None,
            "stdev_us": None,
        }
    ordered = sorted(latencies)
    return {
        "count": len(ordered),
        "mean_us": statistics.fmean(ordered),
        "p50_us": _percentile(ordered, 50),
        "p95_us": _percentile(ordered, 95),
        "max_us": float(ordered[-1]),
        "stdev_us": statistics.stdev(ordered) if len(ordered) >= 2 else 0.0,
    }


def _merge_intervals(intervals: list[tuple[float, float]]) -> float:
    """Total length of the union of [t0, t1) intervals."""
    if not intervals:
        return 0.0
    total = 0.0
    cur_start, cur_end = sorted(intervals)[0]
    for start, end in sorted(intervals)[1:]:
        if start <= cur_end:
            cur_end = max(cur_end, end)
        else:
            total += cur_end - cur_start
            cur_start, cur_end = start, end
    total += cur_end - cur_start
    return total


def compute_stats(parsed: dict) -> dict:
    events = parsed.get("events") or []
    lanes = parsed.get("lanes") or []
    interrupts = parsed.get("interrupts") or []
    threads = parsed.get("threads") or []
    processes = parsed.get("processes") or []
    meta = parsed.get("meta") or {}
    duration_us = float(meta.get("duration_us") or 0.0)
    time_end_us = float(meta.get("time_end_us") or duration_us)

    lane_by_key = {(lane["pid"], lane["tid"]): lane for lane in lanes}

    # --- Scheduling latency + switches, per thread -------------------------
    latencies: dict[tuple[int, int], list[float]] = defaultdict(list)
    switches: dict[tuple[int, int], int] = defaultdict(int)
    pending_ready: dict[tuple[int, int], float] = {}
    for ev in events:
        if ev.get("cls") != "THREAD" or ev.get("event") is None:
            continue
        pid, tid = ev.get("pid"), ev.get("tid")
        if pid is None or tid is None:
            continue
        key = (pid, tid)
        name = ev["event"]
        if name == "THRUNNING":
            switches[key] += 1
            if key in pending_ready:
                latencies[key].append(ev["t_us"] - pending_ready.pop(key))
        elif name == "THREADY":
            # First READY wins if several arrive before the next RUNNING.
            pending_ready.setdefault(key, ev["t_us"])

    # --- Per-thread --------------------------------------------------------
    per_thread = []
    for th in threads:
        pid, tid = th["pid"], th["tid"]
        key = (pid, tid)
        lane = lane_by_key.get(key, {})
        label = lane.get("label", f"{pid}/{tid}")
        run_us = ready_us = blocked_us = 0.0
        run_durations: list[float] = []
        for seg in lane.get("segments", []):
            dur = seg["t1"] - seg["t0"]
            if seg["state"] == "RUNNING":
                run_us += dur
                run_durations.append(dur)
            elif seg["state"] == "READY":
                ready_us += dur
            elif seg["state"] == "BLOCKED":
                blocked_us += dur
        per_thread.append(
            {
                "pid": pid,
                "tid": tid,
                "label": label,
                "run_us": run_us,
                "ready_us": ready_us,
                "blocked_us": blocked_us,
                "run_slices": len(run_durations),
                "max_slice_us": max(run_durations) if run_durations else 0.0,
                "mean_slice_us": (
                    statistics.fmean(run_durations) if run_durations else 0.0
                ),
                "switches": switches.get(key, 0),
                "sched_latency": _latency_stats(latencies.get(key, [])),
            }
        )
    per_thread.sort(key=lambda t: (t["pid"], t["tid"]))

    # --- Per-CPU utilisation ----------------------------------------------
    # Reconstruct RUNNING intervals from events (lanes carry no CPU).
    running_start: dict[tuple[int, int], tuple[float, int]] = {}
    intervals_by_cpu: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for ev in events:
        if ev.get("cls") != "THREAD" or ev.get("event") is None:
            continue
        pid, tid = ev.get("pid"), ev.get("tid")
        if pid is None or tid is None:
            continue
        key = (pid, tid)
        name = ev["event"]
        if name == "THRUNNING":
            running_start.setdefault(key, (ev["t_us"], ev["cpu"]))
        elif name == "THCREATE":
            continue
        elif name.startswith("TH"):
            # Any other TH* event ends the running interval.
            if key in running_start:
                t0, cpu0 = running_start.pop(key)
                if key != (IDLE_PID, IDLE_TID) and ev["t_us"] > t0:
                    intervals_by_cpu[cpu0].append((t0, ev["t_us"]))
    for key, (t0, cpu0) in running_start.items():
        if key != (IDLE_PID, IDLE_TID) and time_end_us > t0:
            intervals_by_cpu[cpu0].append((t0, time_end_us))

    cpus_seen = {ev["cpu"] for ev in events if ev.get("cpu") is not None}
    header_cpus = meta.get("cpus") or 0
    all_cpus = sorted(set(range(header_cpus)) | cpus_seen) if header_cpus else sorted(cpus_seen)
    per_cpu = []
    for cpu in all_cpus:
        busy_us = _merge_intervals(intervals_by_cpu.get(cpu, []))
        busy_us = min(busy_us, duration_us) if duration_us > 0 else busy_us
        idle_us = max(duration_us - busy_us, 0.0)
        utilization = busy_us / duration_us if duration_us > 0 else 0.0
        per_cpu.append(
            {
                "cpu": cpu,
                "busy_us": busy_us,
                "idle_us": idle_us,
                "utilization": max(0.0, min(1.0, utilization)),
            }
        )

    # --- Interrupt stats ----------------------------------------------------
    grouped: dict[object, list[float]] = defaultdict(list)
    for span in interrupts:
        irq = span.get("irq")
        grouped[irq if irq is not None else "unknown"].append(
            float(span.get("duration_us", 0.0))
        )
    interrupt_stats = []
    for irq in sorted(grouped, key=lambda k: (k == "unknown", k if k != "unknown" else 0)):
        durations = grouped[irq]
        interrupt_stats.append(
            {
                "irq": irq,
                "count": len(durations),
                "total_us": sum(durations),
                "mean_us": statistics.fmean(durations),
                "max_us": max(durations),
            }
        )

    # --- Global -------------------------------------------------------------
    sequences: list[int] = []
    for ev in events:
        if ev.get("cls") == "CONTROL" and ev.get("event") == "BUFFER":
            m = _SEQUENCE_RE.search(ev.get("detail") or "")
            if m:
                sequences.append(int(m.group(1)))
    dropped_buffers = 0
    for prev, cur in zip(sequences, sequences[1:]):
        if cur > prev + 1:
            dropped_buffers += cur - prev - 1

    stats = {
        "per_thread": per_thread,
        "per_cpu": per_cpu,
        "interrupts": interrupt_stats,
        "global": {
            "events": len(events),
            "threads": len(threads),
            "processes": len(processes),
            "duration_us": duration_us,
            "dropped_buffers": dropped_buffers,
        },
    }
    parsed["stats"] = stats
    return stats
