"""Tests for qnx_trace_viz.stats (stdlib unittest).

Stats are checked against small synthetic ``parsed`` dicts built
directly in each test (no parser involved).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qnx_trace_viz.stats import compute_stats


def _ev(t_us, cpu, cls, event, pid=None, tid=None, detail=""):
    return {
        "t_us": float(t_us),
        "cpu": cpu,
        "cls": cls,
        "event": event,
        "pid": pid,
        "tid": tid,
        "detail": detail,
    }


def _parsed(events, lanes, interrupts, duration_us, cpus=1):
    threads = sorted(
        {(e["pid"], e["tid"]) for e in events if e["cls"] == "THREAD"
         and e["pid"] is not None and e["tid"] is not None}
    )
    return {
        "meta": {
            "tool": "qnx-trace-viz",
            "version": "0.1.0",
            "source_file": "synthetic",
            "cycles_per_sec": 1_000_000_000,
            "cpus": cpus,
            "event_count": len(events),
            "parsed_events": len(events),
            "unparsed_lines": 0,
            "time_start_us": 0.0,
            "time_end_us": float(duration_us),
            "duration_us": float(duration_us),
        },
        "processes": [],
        "threads": [{"pid": pid, "tid": tid, "name": None} for pid, tid in threads],
        "events": events,
        "lanes": lanes,
        "interrupts": interrupts,
        "stats": {},
    }


def _lane(pid, tid, segments):
    return {
        "key": f"{pid}/{tid}",
        "pid": pid,
        "tid": tid,
        "label": f"{pid}/{tid}",
        "segments": segments,
    }


class TestSchedulingLatency(unittest.TestCase):
    def test_ready_to_running_pairs(self):
        # THREADY 100 -> THRUNNING 150 (50 us), THREADY 200 -> THRUNNING 260 (60 us)
        events = [
            _ev(100, 0, "THREAD", "THREADY", 7, 1),
            _ev(150, 0, "THREAD", "THRUNNING", 7, 1),
            _ev(200, 0, "THREAD", "THREADY", 7, 1),
            _ev(260, 0, "THREAD", "THRUNNING", 7, 1),
            _ev(300, 0, "THREAD", "THRECEIVE", 7, 1),
        ]
        lanes = [_lane(7, 1, [
            {"t0": 100.0, "t1": 150.0, "state": "READY", "reason": None},
            {"t0": 150.0, "t1": 200.0, "state": "RUNNING", "reason": None},
            {"t0": 200.0, "t1": 260.0, "state": "READY", "reason": None},
            {"t0": 260.0, "t1": 300.0, "state": "RUNNING", "reason": None},
        ])]
        parsed = _parsed(events, lanes, [], 300)
        stats = compute_stats(parsed)
        self.assertIs(parsed["stats"], stats)
        th = stats["per_thread"][0]
        lat = th["sched_latency"]
        self.assertEqual(lat["count"], 2)
        self.assertAlmostEqual(lat["mean_us"], 55.0)
        self.assertAlmostEqual(lat["p50_us"], 55.0)
        self.assertAlmostEqual(lat["max_us"], 60.0)
        self.assertAlmostEqual(lat["stdev_us"], 7.0710678118654755)
        # Per-thread run accounting from the same segments.
        self.assertAlmostEqual(th["run_us"], 90.0)
        self.assertAlmostEqual(th["ready_us"], 110.0)
        self.assertEqual(th["run_slices"], 2)
        self.assertAlmostEqual(th["max_slice_us"], 50.0)
        self.assertAlmostEqual(th["mean_slice_us"], 45.0)
        self.assertEqual(th["switches"], 2)

    def test_no_pairs_gives_none_latency(self):
        events = [_ev(0, 0, "THREAD", "THRUNNING", 7, 1),
                  _ev(100, 0, "THREAD", "THRECEIVE", 7, 1)]
        lanes = [_lane(7, 1, [
            {"t0": 0.0, "t1": 100.0, "state": "RUNNING", "reason": None},
        ])]
        stats = compute_stats(_parsed(events, lanes, [], 100))
        lat = stats["per_thread"][0]["sched_latency"]
        self.assertEqual(lat["count"], 0)
        self.assertIsNone(lat["mean_us"])
        self.assertIsNone(lat["p50_us"])
        self.assertIsNone(lat["p95_us"])
        self.assertIsNone(lat["max_us"])
        self.assertIsNone(lat["stdev_us"])

    def test_ready_without_later_running_is_ignored(self):
        events = [
            _ev(100, 0, "THREAD", "THREADY", 7, 1),
            _ev(150, 0, "THREAD", "THRUNNING", 7, 1),
            _ev(200, 0, "THREAD", "THREADY", 7, 1),  # never runs again
        ]
        lanes = [_lane(7, 1, [
            {"t0": 100.0, "t1": 150.0, "state": "READY", "reason": None},
            {"t0": 150.0, "t1": 200.0, "state": "RUNNING", "reason": None},
        ])]
        stats = compute_stats(_parsed(events, lanes, [], 200))
        self.assertEqual(stats["per_thread"][0]["sched_latency"]["count"], 1)


class TestCpuUtilization(unittest.TestCase):
    def test_busy_excludes_idle_thread(self):
        # Duration 1000 us. Thread (7,1) runs 100-300 and 500-700 on CPU 0.
        # Idle thread (1,1) runs 0-1000 on CPU 0 and must not count as busy.
        events = [
            _ev(0, 0, "THREAD", "THRUNNING", 1, 1),
            _ev(90, 0, "THREAD", "THREADY", 7, 1),
            _ev(100, 0, "THREAD", "THRUNNING", 7, 1),
            _ev(300, 0, "THREAD", "THREADY", 7, 1),
            _ev(490, 0, "THREAD", "THREADY", 7, 1),
            _ev(500, 0, "THREAD", "THRUNNING", 7, 1),
            _ev(700, 0, "THREAD", "THRECEIVE", 7, 1),
            _ev(1000, 0, "THREAD", "THREADY", 1, 1),
        ]
        lanes = [
            _lane(1, 1, [{"t0": 0.0, "t1": 1000.0, "state": "RUNNING", "reason": None}]),
            _lane(7, 1, [
                {"t0": 100.0, "t1": 300.0, "state": "RUNNING", "reason": None},
                {"t0": 500.0, "t1": 700.0, "state": "RUNNING", "reason": None},
            ]),
        ]
        stats = compute_stats(_parsed(events, lanes, [], 1000))
        self.assertEqual(len(stats["per_cpu"]), 1)
        cpu = stats["per_cpu"][0]
        self.assertAlmostEqual(cpu["busy_us"], 400.0)
        self.assertAlmostEqual(cpu["idle_us"], 600.0)
        self.assertAlmostEqual(cpu["utilization"], 0.4)

    def test_zero_duration_is_zero_utilization(self):
        stats = compute_stats(_parsed([], [], [], 0))
        # One CPU from meta, all zeros.
        self.assertEqual(
            stats["per_cpu"],
            [{"cpu": 0, "busy_us": 0.0, "idle_us": 0.0, "utilization": 0.0}],
        )
        self.assertEqual(stats["global"]["duration_us"], 0.0)

    def test_overlapping_running_intervals_are_not_double_counted(self):
        # Two threads supposedly RUNNING on CPU 0 at overlapping times:
        # union is 0-300, not 200 + 200.
        events = [
            _ev(0, 0, "THREAD", "THRUNNING", 7, 1),
            _ev(100, 0, "THREAD", "THRUNNING", 8, 1),
            _ev(200, 0, "THREAD", "THREADY", 7, 1),
            _ev(300, 0, "THREAD", "THREADY", 8, 1),
        ]
        lanes = [
            _lane(7, 1, [{"t0": 0.0, "t1": 200.0, "state": "RUNNING", "reason": None}]),
            _lane(8, 1, [{"t0": 100.0, "t1": 300.0, "state": "RUNNING", "reason": None}]),
        ]
        stats = compute_stats(_parsed(events, lanes, [], 300))
        self.assertAlmostEqual(stats["per_cpu"][0]["busy_us"], 300.0)


class TestInterruptStats(unittest.TestCase):
    def test_grouped_by_irq(self):
        spans = [
            {"cpu": 0, "irq": 0, "t0": 0.0, "t1": 10.0, "duration_us": 10.0},
            {"cpu": 0, "irq": 0, "t0": 100.0, "t1": 120.0, "duration_us": 20.0},
            {"cpu": 1, "irq": 11, "t0": 50.0, "t1": 55.0, "duration_us": 5.0},
            {"cpu": 0, "irq": None, "t0": 200.0, "t1": 207.0, "duration_us": 7.0},
        ]
        stats = compute_stats(_parsed([], [], spans, 300))
        by_irq = {row["irq"]: row for row in stats["interrupts"]}
        self.assertEqual(by_irq[0]["count"], 2)
        self.assertAlmostEqual(by_irq[0]["total_us"], 30.0)
        self.assertAlmostEqual(by_irq[0]["mean_us"], 15.0)
        self.assertAlmostEqual(by_irq[0]["max_us"], 20.0)
        self.assertEqual(by_irq[11]["count"], 1)
        self.assertAlmostEqual(by_irq[11]["total_us"], 5.0)
        self.assertEqual(by_irq["unknown"]["count"], 1)
        self.assertAlmostEqual(by_irq["unknown"]["total_us"], 7.0)


class TestGlobalStats(unittest.TestCase):
    def test_dropped_buffers_from_sequence_gaps(self):
        events = [
            _ev(0, 0, "CONTROL", "BUFFER", detail="sequence = 1, num_events = 10"),
            _ev(10, 0, "CONTROL", "BUFFER", detail="sequence = 2, num_events = 10"),
            _ev(20, 0, "CONTROL", "BUFFER", detail="sequence = 5, num_events = 10"),
        ]
        stats = compute_stats(_parsed(events, [], [], 20))
        self.assertEqual(stats["global"]["dropped_buffers"], 2)  # seq 3, 4 missing
        self.assertEqual(stats["global"]["events"], 3)
        self.assertEqual(stats["global"]["threads"], 0)
        self.assertEqual(stats["global"]["processes"], 0)
        self.assertAlmostEqual(stats["global"]["duration_us"], 20.0)

    def test_no_buffer_info_is_zero(self):
        stats = compute_stats(_parsed([], [], [], 0))
        self.assertEqual(stats["global"]["dropped_buffers"], 0)
        self.assertEqual(stats["per_thread"], [])
        self.assertEqual(stats["interrupts"], [])


if __name__ == "__main__":
    unittest.main()
