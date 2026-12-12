"""Parser for QNX ``traceprinter`` text output.

Supported input formats
------------------------
1. Default traceprinter format (verified against the QNX 8.0 docs)::

      TRACEPRINTER version 1.02
      -- HEADER FILE INFORMATION --
      TRACE_CYCLES_PER_SEC:: 736629000
      TRACE_CPU_NUM:: 1
      ...
      -- KERNEL EVENTS --
      t:0x4f81e320 CPU:00 CONTROL: BUFFER sequence = 33, num_events = 714
      t:0x4f820f9a CPU:00 THREAD  :THCREATE      pid:1 tid:1

   The class field is left-aligned (16 chars) and the event field is
   18 chars in the canonical output, but the parser tolerates any
   amount of whitespace around the ``:`` separator, and a class with
   no event at all (``SYSTEM          :``).

2. Custom ``-p`` format, as a fallback::

      e:0000000010 t:0.000.016us c:0x004be9a514 CPU:01 SYSTEM          :

   Here ``t:`` is seconds.milliseconds.microseconds + ``us`` and is
   already an absolute microsecond timestamp.

Continuation lines (indented ``key:value`` lines belonging to the
previous event, e.g. the ``ppid``/``pid``/``name`` lines of a
``PROCCREATE_NAME`` event) are merged into the previous event.

Lines that match no known pattern are counted as unparsed; they never
raise.
"""

from __future__ import annotations

import re
from collections import defaultdict

from .stats import compute_stats

__all__ = ["parse_text", "parse_file"]

VERSION = "0.1.0"
DEFAULT_CYCLES_PER_SEC = 1_000_000_000

# ---------------------------------------------------------------------------
# Line patterns
# ---------------------------------------------------------------------------

# t:0x<hex cycles> CPU:<nn> <CLASS> :<EVENT> <params...>
_EVENT_RE = re.compile(
    r"^t:0x([0-9a-fA-F]+)\s+CPU:(\d+)\s+(\S+)\s*:(\S*)\s*(.*)$"
)
# e:<n> t:<sec>.<ms>.<us>us c:0x<hex> CPU:<nn> <CLASS> :<EVENT> <params...>
_P_FORMAT_RE = re.compile(
    r"^e:\d+\s+t:(\d+)\.(\d+)\.(\d+)us\s+c:0x[0-9a-fA-F]+\s+CPU:(\d+)\s+"
    r"(\S+)\s*:(\S*)\s*(.*)$"
)
_HEADER_KV_RE = re.compile(r"^([A-Z0-9_]+)::\s*(.*)$")
_CONT_RE = re.compile(r"^\s+([^:\s][^:]*):(.*)$")
_PID_RE = re.compile(r"\bpid\s*:\s*(\d+)")
_TID_RE = re.compile(r"\btid\s*:\s*(\d+)")
_IRQ_LABEL_RE = re.compile(
    r"\b(?:irq|int(?:errupt)?)\s*[:=]?\s*(0[xX][0-9a-fA-F]+|\d+)", re.IGNORECASE
)
_IRQ_TOKEN_RE = re.compile(r"\(?\s*(0[xX][0-9a-fA-F]+|\d+)\s*\)?")

# Thread state derivation (see module docstring / task spec).
_NON_STATE_EVENTS = {"THCREATE", "THDESTROY", "THDEAD"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_irq(detail: str) -> int | None:
    """Parse the IRQ number out of an INT_* event's params.

    Tolerant by design: the number may be ``0x..``, bare hex (no ``0x``),
    or decimal in parentheses.  The first numeric token wins; if there
    is none, return None (the span is still recorded).
    """
    if not detail:
        return None
    m = _IRQ_LABEL_RE.search(detail)
    if m:
        tok = m.group(1)
        return int(tok, 16) if tok.lower().startswith("0x") else int(tok, 16)
    for m in _IRQ_TOKEN_RE.finditer(detail):
        tok = m.group(1)
        if tok.lower().startswith("0x"):
            return int(tok, 16)
        if m.group(0).strip().startswith("("):
            return int(tok, 10)
        # Bare token: hex without 0x, per the traceprinter convention.
        return int(tok, 16)
    return None


def _parse_pid_tid(detail: str) -> tuple[int | None, int | None]:
    pid_m = _PID_RE.search(detail)
    tid_m = _TID_RE.search(detail)
    pid = int(pid_m.group(1)) if pid_m else None
    tid = int(tid_m.group(1)) if tid_m else None
    return pid, tid


def _build_lanes(events, threads, processes, time_end_us: float) -> list:
    """Derive per-thread state segments from THREAD events."""
    proc_name = {p["pid"]: p["name"] for p in processes}
    by_thread: dict[tuple[int, int], list] = defaultdict(list)
    for ev in events:
        if (
            ev["cls"] == "THREAD"
            and ev["event"]
            and ev["pid"] is not None
            and ev["tid"] is not None
        ):
            by_thread[(ev["pid"], ev["tid"])].append(ev)

    lanes = []
    for pid, tid in threads:
        label = proc_name.get(pid) or str(pid)
        label = f"{label}/{tid}"
        segments: list[dict] = []
        current: dict | None = None
        for ev in by_thread.get((pid, tid), []):
            name = ev["event"]
            if name in _NON_STATE_EVENTS:
                if name in ("THDEAD", "THDESTROY") and current is not None:
                    current["t1"] = ev["t_us"]
                    segments.append(current)
                    current = None
                continue
            if name == "THRUNNING":
                state, reason = "RUNNING", None
            elif name == "THREADY":
                state, reason = "READY", None
            elif name.startswith("TH"):
                state, reason = "BLOCKED", name
            else:
                continue
            if current is not None:
                current["t1"] = ev["t_us"]
                segments.append(current)
            current = {
                "t0": ev["t_us"],
                "t1": time_end_us,
                "state": state,
                "reason": reason,
            }
        if current is not None:
            current["t1"] = time_end_us
            segments.append(current)
        lanes.append(
            {
                "key": f"{pid}/{tid}",
                "pid": pid,
                "tid": tid,
                "label": label,
                "segments": segments,
            }
        )
    return lanes


def _build_interrupts(events, time_end_us: float) -> list:
    """INT_ENTR/INT_EXIT (+ handler variants) spans, matched per CPU."""
    spans: list[dict] = []
    open_stacks: dict[tuple[int, str], list] = defaultdict(list)
    for ev in events:
        name = ev["event"]
        if name in ("INT_ENTR", "INT_HANDLER_ENTR"):
            kind = "handler" if "HANDLER" in name else "int"
            open_stacks[(ev["cpu"], kind)].append(
                {
                    "cpu": ev["cpu"],
                    "irq": _parse_irq(ev["detail"]),
                    "t0": ev["t_us"],
                }
            )
        elif name in ("INT_EXIT", "INT_HANDLER_EXIT"):
            kind = "handler" if "HANDLER" in name else "int"
            stack = open_stacks.get((ev["cpu"], kind))
            if stack:
                opened = stack.pop()
                spans.append(
                    {
                        "cpu": opened["cpu"],
                        "irq": opened["irq"],
                        "t0": opened["t0"],
                        "t1": ev["t_us"],
                        "duration_us": ev["t_us"] - opened["t0"],
                    }
                )
            # EXIT without ENTR: ignored, per spec.
    for stack in open_stacks.values():
        for opened in stack:
            spans.append(
                {
                    "cpu": opened["cpu"],
                    "irq": opened["irq"],
                    "t0": opened["t0"],
                    "t1": time_end_us,
                    "duration_us": time_end_us - opened["t0"],
                }
            )
    spans.sort(key=lambda s: (s["t0"], s["cpu"]))
    return spans


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_text(
    text: str,
    source_name: str = "<stdin>",
    cycles_per_sec: int | None = None,
) -> dict:
    """Parse traceprinter text into the viewer JSON schema dict.

    ``cycles_per_sec`` overrides the header value when given (CLI flag).
    """
    header_cps: int | None = None
    header_cpus: int | None = None
    in_events = False
    unparsed_lines = 0

    # Raw events in file order; each keeps its absolute time and any
    # continuation key/values until the final pass.
    raw: list[dict] = []
    current: dict | None = None

    for line in text.splitlines():
        if not line.strip():
            continue

        m = _P_FORMAT_RE.match(line)
        if m:
            sec, ms, us = int(m.group(1)), int(m.group(2)), int(m.group(3))
            abs_us = sec * 1_000_000.0 + ms * 1_000.0 + us
            current = {
                "abs_us": abs_us,
                "cpu": int(m.group(4)),
                "cls": m.group(5),
                "event": m.group(6) or None,
                "detail": m.group(7).strip(),
                "extra": {},
                "order": len(raw),
            }
            raw.append(current)
            in_events = True
            continue

        m = _EVENT_RE.match(line)
        if m:
            cycles = int(m.group(1), 16)
            # Cycles -> us needs the header value, which may appear
            # before the events; store cycles and convert later.
            current = {
                "cycles": cycles,
                "abs_us": None,
                "cpu": int(m.group(2)),
                "cls": m.group(3),
                "event": m.group(4) or None,
                "detail": m.group(5).strip(),
                "extra": {},
                "order": len(raw),
            }
            raw.append(current)
            in_events = True
            continue

        # Continuation line: indented key:value, belongs to last event.
        if line[0] in (" ", "\t") and current is not None:
            cm = _CONT_RE.match(line)
            if cm:
                key = cm.group(1).strip()
                value = cm.group(2).strip()
                current["extra"][key] = value
                if current["detail"]:
                    current["detail"] += f" {key}:{value}"
                else:
                    current["detail"] = f"{key}:{value}"
                continue
            # Indented line without key:value: append verbatim.
            current["detail"] += " " + line.strip()
            continue

        if line.startswith("--"):
            if "KERNEL EVENTS" in line:
                in_events = True
            continue
        if line.startswith("TRACEPRINTER"):
            continue

        if not in_events:
            hm = _HEADER_KV_RE.match(line)
            if hm:
                key, value = hm.group(1), hm.group(2).strip()
                if key == "TRACE_CYCLES_PER_SEC":
                    try:
                        header_cps = int(value)
                    except ValueError:
                        pass
                elif key == "TRACE_CPU_NUM":
                    try:
                        header_cpus = int(value)
                    except ValueError:
                        pass
                continue
            # Unknown header line: header junk, not an event failure.
            continue

        unparsed_lines += 1

    cps = cycles_per_sec if cycles_per_sec is not None else header_cps
    effective_cps = cps if cps else DEFAULT_CYCLES_PER_SEC

    for r in raw:
        if r["abs_us"] is None:
            r["abs_us"] = r["cycles"] / effective_cps * 1_000_000.0

    if raw:
        origin = min(r["abs_us"] for r in raw)
    else:
        origin = 0.0

    events: list[dict] = []
    # Keep extras alongside, for PROCCREATE_NAME extraction.
    extras: list[dict] = []
    for r in sorted(raw, key=lambda x: (x["abs_us"], x["order"])):
        pid, tid = _parse_pid_tid(r["detail"])
        detail = r["detail"]
        if r["cls"] == "PROCESS" and r["event"] == "PROCCREATE_NAME":
            name = r["extra"].get("name")
            if name:
                detail = f"name:{name}"
        events.append(
            {
                "t_us": r["abs_us"] - origin,
                "cpu": r["cpu"],
                "cls": r["cls"],
                "event": r["event"],
                "pid": pid,
                "tid": tid,
                "detail": detail,
            }
        )
        extras.append(r["extra"])

    time_end_us = max((e["t_us"] for e in events), default=0.0)
    duration_us = time_end_us  # time_start_us is always 0.0 (relative)

    # Processes from PROCCREATE_NAME.
    processes: list[dict] = []
    seen_pids: set[int] = set()
    for ev, extra in zip(events, extras):
        if ev["cls"] == "PROCESS" and ev["event"] == "PROCCREATE_NAME":
            pid = ev["pid"]
            if pid is None:
                try:
                    pid = int(extra["pid"])
                except (KeyError, TypeError, ValueError):
                    continue
            if pid in seen_pids:
                continue
            seen_pids.add(pid)
            ppid = None
            if "ppid" in extra:
                try:
                    ppid = int(extra["ppid"])
                except ValueError:
                    ppid = None
            name = extra.get("name", "")
            if not name and ev["detail"].startswith("name:"):
                name = ev["detail"][len("name:"):]
            processes.append({"pid": pid, "ppid": ppid, "name": name})
    processes.sort(key=lambda p: p["pid"])

    # Threads from THCREATE + every (pid, tid) in THREAD events.
    thread_keys: set[tuple[int, int]] = set()
    for ev in events:
        if ev["cls"] == "THREAD" and ev["pid"] is not None and ev["tid"] is not None:
            thread_keys.add((ev["pid"], ev["tid"]))
    threads = [
        {"pid": pid, "tid": tid, "name": None}
        for pid, tid in sorted(thread_keys)
    ]

    cpus_seen = {e["cpu"] for e in events}
    if header_cpus is not None:
        cpus = header_cpus
    elif cpus_seen:
        cpus = max(cpus_seen) + 1
    else:
        cpus = 1

    lanes = _build_lanes(events, sorted(thread_keys), processes, time_end_us)
    interrupts = _build_interrupts(events, time_end_us)

    parsed = {
        "meta": {
            "tool": "qnx-trace-viz",
            "version": VERSION,
            "source_file": source_name,
            "cycles_per_sec": cps,
            "cpus": cpus,
            "event_count": len(events),
            "parsed_events": len(events),
            "unparsed_lines": unparsed_lines,
            "time_start_us": 0.0,
            "time_end_us": time_end_us,
            "duration_us": duration_us,
        },
        "processes": processes,
        "threads": threads,
        "events": events,
        "lanes": lanes,
        "interrupts": interrupts,
        "stats": {},
    }
    compute_stats(parsed)
    return parsed


def parse_file(path, cycles_per_sec: int | None = None) -> dict:
    """Parse a traceprinter text file. Raises OSError if unreadable."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    return parse_text(text, source_name=str(path), cycles_per_sec=cycles_per_sec)
