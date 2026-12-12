"""Deterministic sample-trace generator for qnx-trace-viz.

Writes ``samples/sensor-demo.txt`` in genuine traceprinter format
(header + ``-- KERNEL EVENTS --`` + event lines + continuation lines).

Scenario (~500 ms simulated time, 2 CPUs, 1 GHz cycle counter):

* procnto-smp-instr (pid 1): idle thread tid 1 + system threads
* pci-server (pid 2), slogger2 (pid 3), io-pkt (pid 4)
* sensor-app (pid 4099): sensor tid 1 (SCHED_FIFO, 1 ms period:
  THNANOSLEEP -> THREADY -> THRUNNING ~80 us), worker tid 2
  (MsgSend/MsgReceive, sometimes THMUTEX), logger tid 3 (10 ms period)
* Timer interrupt IRQ 0 every 1 ms (INT_ENTR/INT_EXIT),
  network interrupt IRQ 11 every ~37 ms.

Run again any time; output is deterministic (fixed seed)::

    python samples/generate_sample.py
"""

from __future__ import annotations

import random
from pathlib import Path

CYCLES_PER_SEC = 1_000_000_000
BASE_CYCLES = 0x4F81E320  # arbitrary starting cycle count
DURATION_MS = 500
PERIOD_US = 1_000
SEED = 20261127

PROCESSES = [
    # (pid, ppid, name)
    (1, 0, "proc/boot/procnto-smp-instr"),
    (2, 1, "proc/boot/pci-server"),
    (3, 1, "proc/boot/slogger2"),
    (4, 1, "proc/boot/io-pkt"),
    (4099, 1, "sensor-app"),
]

THREADS = [
    # (pid, tid)
    (1, 1),
    (1, 2),
    (1, 3),
    (1, 4),
    (2, 1),
    (3, 1),
    (4, 1),
    (4, 2),
    (4099, 1),
    (4099, 2),
    (4099, 3),
]


def _fmt_event(t_us: int, cpu: int, cls: str, event: str, params: str = "") -> str:
    cycles = BASE_CYCLES + t_us * (CYCLES_PER_SEC // 1_000_000)
    line = f"t:0x{cycles:08x} CPU:{cpu:02d} {cls:<16}:{event:<18}"
    if params:
        line += f" {params}"
    return line.rstrip()


def generate() -> list[str]:
    rng = random.Random(SEED)
    lines: list[str] = []
    events: list[tuple[int, int, str]] = []  # (t_us, seq, line)
    seq = 0

    def add(t_us: int, cpu: int, cls: str, event: str, params: str = "") -> None:
        nonlocal seq
        events.append((t_us, seq, _fmt_event(t_us, cpu, cls, event, params)))
        seq += 1

    # --- Header -----------------------------------------------------------
    lines.append("TRACEPRINTER version 1.02")
    lines.append("-- HEADER FILE INFORMATION --")
    lines.append(f"TRACE_CYCLES_PER_SEC:: {CYCLES_PER_SEC}")
    lines.append("TRACE_CPU_NUM:: 2")
    lines.append("TRACE_SYSNAME:: QNX")
    lines.append("TRACE_SYS_RELEASE:: 6.4.1")
    lines.append("-- KERNEL EVENTS --")

    # --- Bring-up: CONTROL, processes, threads ----------------------------
    add(0, 0, "CONTROL", "BUFFER", "sequence = 1, num_events = 714")
    add(1, 0, "CONTROL", "TIME", "msb:0x000037b0 lsb(offset):0x4f81e014")
    t = 2
    for pid, ppid, name in PROCESSES:
        add(t, 0, "PROCESS", "PROCCREATE_NAME")
        # Continuation lines belong to the event just added.
        events[-1] = (
            t,
            events[-1][1],
            events[-1][2]
            + "\n"
            + f"{' ' * 23}ppid:{ppid}\n"
            + f"{' ' * 24}pid:{pid}\n"
            + f"{' ' * 23}name:{name}",
        )
        t += 1
    for pid, tid in THREADS:
        add(t, 0, "THREAD", "THCREATE", f"pid:{pid} tid:{tid}")
        t += 1
    add(t, 0, "THREAD", "THRUNNING", "pid:1 tid:1")  # idle starts running
    t += 1
    add(t, 0, "THREAD", "THNANOSLEEP", "pid:4099 tid:1")  # sensor asleep
    t += 1
    first_period_start = t  # 20 us

    # --- Main loop: one 1 ms period per iteration --------------------------
    n_periods = DURATION_MS  # 500 periods of 1 ms
    for p in range(n_periods):
        t0 = first_period_start + p * PERIOD_US

        # Timer interrupt IRQ 0 on CPU 0.
        add(t0 + 0, 0, "INT", "INT_ENTR", "0x00")
        add(t0 + 3, 0, "INT", "INT_EXIT", "0x00")

        # Sensor thread: nanosleep -> ready -> running ~80 us.
        add(t0 + 5, 0, "THREAD", "THREADY", "pid:4099 tid:1")
        add(t0 + 8, 0, "THREAD", "THRUNNING", "pid:4099 tid:1")

        # Every 5th period the sensor sends a message to the worker.
        if p % 5 == 0:
            add(t0 + 12, 0, "KER_CALL", "MSGSEND", "pid:4099 tid:1")
            add(t0 + 15, 0, "KER_EXIT", "MSGSEND", "ret_val:0x00000000 empty:0x00000000")

        # Worker thread on CPU 1 wakes, runs, then blocks on receive.
        add(t0 + 18, 1, "THREAD", "THREADY", "pid:4099 tid:2")
        add(t0 + 20, 1, "THREAD", "THRUNNING", "pid:4099 tid:2")
        if p % 7 == 3:
            # Occasionally the worker contends on a mutex.
            add(t0 + 40, 1, "THREAD", "THMUTEX", "pid:4099 tid:2")
            add(t0 + 45, 1, "THREAD", "THREADY", "pid:4099 tid:2")
            add(t0 + 47, 1, "THREAD", "THRUNNING", "pid:4099 tid:2")
        add(t0 + 62, 1, "THREAD", "THRECEIVE", "pid:4099 tid:2")

        # Sensor goes back to sleep; idle thread takes CPU 0.
        add(t0 + 88, 0, "THREAD", "THNANOSLEEP", "pid:4099 tid:1")
        add(t0 + 90, 0, "THREAD", "THRUNNING", "pid:1 tid:1")

        # Logger thread, every 10 ms, on CPU 1.
        if p % 10 == 0:
            add(t0 + 200, 1, "THREAD", "THREADY", "pid:4099 tid:3")
            add(t0 + 205, 1, "THREAD", "THRUNNING", "pid:4099 tid:3")
            add(t0 + 230 + rng.randint(0, 5), 1, "THREAD", "THNANOSLEEP",
                "pid:4099 tid:3")

        # Network interrupt IRQ 11, roughly every 37 ms.
        if p % 37 == 13:
            add(t0 + 300, 1, "INT", "INT_ENTR", "0x0b")
            add(t0 + 305, 1, "INT", "INT_EXIT", "0x0b")
            add(t0 + 308, 1, "THREAD", "THREADY", "pid:4 tid:1")
            add(t0 + 310, 1, "THREAD", "THRUNNING", "pid:4 tid:1")
            add(t0 + 330, 1, "THREAD", "THRECEIVE", "pid:4 tid:1")

        # pci-server, every 25 ms, on CPU 0.
        if p % 25 == 0:
            add(t0 + 400, 0, "THREAD", "THREADY", "pid:2 tid:1")
            add(t0 + 405, 0, "THREAD", "THRUNNING", "pid:2 tid:1")
            add(t0 + 430, 0, "THREAD", "THRECEIVE", "pid:2 tid:1")

        # slogger2, every 25 ms (offset), on CPU 1.
        if p % 25 == 12:
            add(t0 + 400, 1, "THREAD", "THREADY", "pid:3 tid:1")
            add(t0 + 405, 1, "THREAD", "THRUNNING", "pid:3 tid:1")
            add(t0 + 425, 1, "THREAD", "THRECEIVE", "pid:3 tid:1")

        # Occasional pulse from the sensor (deterministic via fixed seed).
        if rng.random() < 0.10:
            add(t0 + 55, 0, "COMM", "SND_PULSE_EXE",
                "scoid:0x40000002 pid:4099")

        # CONTROL BUFFER marker every 100 ms (sequence stays consecutive).
        if p % 100 == 0:
            add(t0 + 500, 0, "CONTROL", "BUFFER",
                f"sequence = {2 + p // 100}, num_events = 714")

    # --- Wind-down ----------------------------------------------------------
    t_end = first_period_start + n_periods * PERIOD_US
    add(t_end, 1, "THREAD", "THDEAD", "pid:3 tid:1")
    add(t_end + 1, 1, "SYSTEM", "", "")

    events.sort(key=lambda item: (item[0], item[1]))
    lines.extend(ev[2] for ev in events)
    return lines


def main() -> None:
    out = Path(__file__).resolve().parent / "sensor-demo.txt"
    lines = generate()
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    n_events = sum(1 for line in lines if line.startswith(("t:", "e:")))
    print(f"Wrote {out} ({n_events} events, ~{DURATION_MS} ms simulated)")


if __name__ == "__main__":
    main()
