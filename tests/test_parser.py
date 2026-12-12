"""Tests for qnx_trace_viz.parser (stdlib unittest)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qnx_trace_viz.parser import parse_file, parse_text

HEADER = """TRACEPRINTER version 1.02
-- HEADER FILE INFORMATION --
TRACE_CYCLES_PER_SEC:: 1000000000
TRACE_CPU_NUM:: 2
TRACE_SYSNAME:: QNX
TRACE_SYS_RELEASE:: 6.4.1
-- KERNEL EVENTS --
"""

# 1 us == 1000 cycles at 1 GHz, so t_us == cycles / 1000 here.
SMALL_TRACE = HEADER + """\
t:0x00000000 CPU:00 CONTROL         :BUFFER             sequence = 1, num_events = 10
t:0x00002710 CPU:00 PROCESS         :PROCCREATE_NAME
                       ppid:0
                        pid:1
                       name:proc/boot/procnto-smp-instr
t:0x00004e20 CPU:00 THREAD          :THCREATE           pid:1 tid:1
t:0x00007530 CPU:00 THREAD          :THCREATE           pid:10 tid:1
t:0x0000c350 CPU:00 INT             :INT_ENTR           0x00
t:0x0000ea60 CPU:00 INT             :INT_EXIT           0x00
"""


def _lane_trace() -> str:
    """THREADY -> THRUNNING -> THRECEIVE -> THREADY -> THRUNNING -> THDEAD.

    Times (us): 0, 10, 20, 50, 60, 80, 100.  Cycles = us * 1000.
    """
    rows = [
        (0, "THREAD", "THCREATE", "pid:10 tid:1"),
        (10, "THREAD", "THREADY", "pid:10 tid:1"),
        (20, "THREAD", "THRUNNING", "pid:10 tid:1"),
        (50, "THREAD", "THRECEIVE", "pid:10 tid:1"),
        (60, "THREAD", "THREADY", "pid:10 tid:1"),
        (80, "THREAD", "THRUNNING", "pid:10 tid:1"),
        (100, "THREAD", "THDEAD", "pid:10 tid:1"),
    ]
    lines = [HEADER]
    for t_us, cls, event, params in rows:
        cycles = t_us * 1000
        lines.append(
            f"t:0x{cycles:08x} CPU:00 {cls:<16}:{event:<18} {params}"
        )
    return "\n".join(lines) + "\n"


class TestHeaderParsing(unittest.TestCase):
    def test_header_fields(self):
        parsed = parse_text(SMALL_TRACE, source_name="small.txt")
        meta = parsed["meta"]
        self.assertEqual(meta["tool"], "qnx-trace-viz")
        self.assertEqual(meta["version"], "0.1.0")
        self.assertEqual(meta["source_file"], "small.txt")
        self.assertEqual(meta["cycles_per_sec"], 1_000_000_000)
        self.assertEqual(meta["cpus"], 2)
        self.assertEqual(meta["event_count"], 6)
        self.assertEqual(meta["parsed_events"], 6)
        self.assertEqual(meta["unparsed_lines"], 0)

    def test_missing_header_defaults(self):
        parsed = parse_text(
            "t:0x000f4240 CPU:00 THREAD          :THRUNNING         pid:1 tid:1\n"
        )
        # No header: cycles_per_sec is None in meta, conversion uses 1 GHz.
        self.assertIsNone(parsed["meta"]["cycles_per_sec"])
        self.assertEqual(parsed["meta"]["cpus"], 1)
        self.assertAlmostEqual(parsed["events"][0]["t_us"], 0.0)


class TestEventParsing(unittest.TestCase):
    def test_event_fields(self):
        parsed = parse_text(SMALL_TRACE)
        ev = parsed["events"][0]
        self.assertEqual(ev["t_us"], 0.0)
        self.assertEqual(ev["cpu"], 0)
        self.assertEqual(ev["cls"], "CONTROL")
        self.assertEqual(ev["event"], "BUFFER")
        self.assertEqual(ev["detail"], "sequence = 1, num_events = 10")
        self.assertIsNone(ev["pid"])
        self.assertIsNone(ev["tid"])

    def test_continuation_lines_proccreate(self):
        parsed = parse_text(SMALL_TRACE)
        self.assertEqual(
            parsed["processes"],
            [{"pid": 1, "ppid": 0, "name": "proc/boot/procnto-smp-instr"}],
        )
        ev = parsed["events"][1]
        self.assertEqual(ev["cls"], "PROCESS")
        self.assertEqual(ev["event"], "PROCCREATE_NAME")
        self.assertEqual(ev["pid"], 1)
        self.assertEqual(ev["detail"], "name:proc/boot/procnto-smp-instr")

    def test_threads_from_thcreate(self):
        parsed = parse_text(SMALL_TRACE)
        self.assertEqual(
            parsed["threads"],
            [
                {"pid": 1, "tid": 1, "name": None},
                {"pid": 10, "tid": 1, "name": None},
            ],
        )

    def test_class_without_event(self):
        parsed = parse_text(
            HEADER + "t:0x00000000 CPU:01 SYSTEM          :\n"
        )
        ev = parsed["events"][0]
        self.assertEqual(ev["cls"], "SYSTEM")
        self.assertIsNone(ev["event"])
        self.assertEqual(ev["cpu"], 1)
        self.assertEqual(ev["detail"], "")

    def test_p_format_fallback(self):
        text = (
            "e:0000000010 t:0.000.016us c:0x004be9a514 CPU:01 SYSTEM          :\n"
            "e:0000000011 t:0.001.016us c:0x004be9a514 CPU:01 THREAD          :THRUNNING         pid:2 tid:1\n"
        )
        parsed = parse_text(text)
        self.assertEqual(len(parsed["events"]), 2)
        self.assertAlmostEqual(parsed["events"][0]["t_us"], 0.0)
        self.assertIsNone(parsed["events"][0]["event"])
        # 0.001.016us == 1016 us absolute, 1000 us after the first event.
        self.assertAlmostEqual(parsed["events"][1]["t_us"], 1000.0)
        self.assertEqual(parsed["events"][1]["event"], "THRUNNING")
        self.assertAlmostEqual(parsed["meta"]["duration_us"], 1000.0)

    def test_unparsed_lines_do_not_crash(self):
        text = SMALL_TRACE + "this is not a trace line\n??? random garbage\n"
        parsed = parse_text(text)
        self.assertEqual(parsed["meta"]["unparsed_lines"], 2)
        self.assertEqual(parsed["meta"]["parsed_events"], 6)

    def test_interrupt_span_with_irq(self):
        parsed = parse_text(SMALL_TRACE)
        self.assertEqual(len(parsed["interrupts"]), 1)
        span = parsed["interrupts"][0]
        self.assertEqual(span["irq"], 0)
        self.assertEqual(span["cpu"], 0)
        self.assertAlmostEqual(span["t0"], 50.0)
        self.assertAlmostEqual(span["t1"], 60.0)
        self.assertAlmostEqual(span["duration_us"], 10.0)

    def test_interrupt_without_irq_number(self):
        text = HEADER + (
            "t:0x00000000 CPU:00 INT             :INT_ENTR\n"
            "t:0x00002710 CPU:00 INT             :INT_EXIT\n"
        )
        parsed = parse_text(text)
        self.assertEqual(len(parsed["interrupts"]), 1)
        self.assertIsNone(parsed["interrupts"][0]["irq"])
        self.assertAlmostEqual(parsed["interrupts"][0]["duration_us"], 10.0)

    def test_parse_file(self):
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write(SMALL_TRACE)
            path = fh.name
        try:
            parsed = parse_file(path)
            self.assertEqual(parsed["meta"]["source_file"], path)
            self.assertEqual(parsed["meta"]["parsed_events"], 6)
        finally:
            os.unlink(path)


class TestCyclesConversion(unittest.TestCase):
    def test_cycles_to_microseconds(self):
        # 1_000_000 cycles at 1 GHz == 1000 us; origin is the first event.
        text = HEADER + (
            "t:0x00000000 CPU:00 THREAD          :THRUNNING         pid:1 tid:1\n"
            "t:0x000f4240 CPU:00 THREAD          :THREADY           pid:1 tid:1\n"
        )
        parsed = parse_text(text)
        self.assertAlmostEqual(parsed["events"][0]["t_us"], 0.0)
        self.assertAlmostEqual(parsed["events"][1]["t_us"], 1000.0)
        self.assertAlmostEqual(parsed["meta"]["duration_us"], 1000.0)

    def test_custom_cycles_per_sec(self):
        # 736629000 cycles/sec: 736629 cycles == 1000 us.
        text = HEADER.replace(
            "TRACE_CYCLES_PER_SEC:: 1000000000",
            "TRACE_CYCLES_PER_SEC:: 736629000",
        ) + (
            "t:0x00000000 CPU:00 THREAD          :THRUNNING         pid:1 tid:1\n"
            f"t:0x{736629:08x} CPU:00 THREAD          :THREADY           pid:1 tid:1\n"
        )
        parsed = parse_text(text)
        self.assertAlmostEqual(parsed["events"][1]["t_us"], 1000.0, places=3)

    def test_cycles_per_sec_override(self):
        text = HEADER + (
            "t:0x00000000 CPU:00 THREAD          :THRUNNING         pid:1 tid:1\n"
            "t:0x000f4240 CPU:00 THREAD          :THREADY           pid:1 tid:1\n"
        )
        parsed = parse_text(text, cycles_per_sec=500_000_000)
        # 1_000_000 cycles at 500 MHz == 2000 us.
        self.assertAlmostEqual(parsed["events"][1]["t_us"], 2000.0)


class TestLaneDerivation(unittest.TestCase):
    def test_ready_running_blocked_sequence(self):
        parsed = parse_text(_lane_trace())
        self.assertEqual(len(parsed["lanes"]), 1)
        lane = parsed["lanes"][0]
        self.assertEqual(lane["key"], "10/1")
        self.assertEqual(lane["pid"], 10)
        self.assertEqual(lane["tid"], 1)
        self.assertEqual(lane["label"], "10/1")
        self.assertEqual(
            lane["segments"],
            [
                {"t0": 10.0, "t1": 20.0, "state": "READY", "reason": None},
                {"t0": 20.0, "t1": 50.0, "state": "RUNNING", "reason": None},
                {"t0": 50.0, "t1": 60.0, "state": "BLOCKED", "reason": "THRECEIVE"},
                {"t0": 60.0, "t1": 80.0, "state": "READY", "reason": None},
                {"t0": 80.0, "t1": 100.0, "state": "RUNNING", "reason": None},
            ],
        )

    def test_thread_without_state_events_gets_empty_lane(self):
        text = HEADER + (
            "t:0x00000000 CPU:00 THREAD          :THCREATE           pid:5 tid:2\n"
        )
        parsed = parse_text(text)
        self.assertEqual(len(parsed["lanes"]), 1)
        self.assertEqual(parsed["lanes"][0]["segments"], [])
        self.assertEqual(parsed["lanes"][0]["label"], "5/2")

    def test_lane_label_uses_process_name(self):
        text = HEADER + (
            "t:0x00000000 CPU:00 PROCESS         :PROCCREATE_NAME\n"
            "                       ppid:0\n"
            "                        pid:7\n"
            "                       name:sensor-app\n"
            "t:0x00002710 CPU:00 THREAD          :THCREATE           pid:7 tid:1\n"
            "t:0x00004e20 CPU:00 THREAD          :THRUNNING         pid:7 tid:1\n"
        )
        parsed = parse_text(text)
        self.assertEqual(parsed["lanes"][0]["label"], "sensor-app/1")


if __name__ == "__main__":
    unittest.main()
