"""Tests for qnx_trace_viz.html (stdlib unittest only).

Covers the render contract: a minimal data dict following the parser
schema renders to a single self-contained HTML document with the JSON
embedded inline, no external resources, and no crash on empty sections.
"""

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qnx_trace_viz.html import render_report  # noqa: E402


def minimal_data():
    """Minimal data dict following the parser schema (2 lanes)."""
    return {
        "meta": {
            "tool": "qnx-trace-viz",
            "version": "0.1.0",
            "source_file": "sample.tracelog",
            "cycles_per_sec": 1000000,
            "cpus": 2,
            "event_count": 6,
            "parsed_events": 6,
            "unparsed_lines": 0,
            "time_start_us": 0.0,
            "time_end_us": 5000.0,
            "duration_us": 5000.0,
        },
        "processes": [
            {"pid": 1, "ppid": None, "name": "procnto"},
            {"pid": 2, "ppid": 1, "name": "test-proc"},
        ],
        "threads": [
            {"pid": 2, "tid": 1, "name": "main"},
            {"pid": 2, "tid": 2, "name": "worker"},
        ],
        "events": [
            {"t_us": 0.0, "cpu": 0, "cls": "THREAD", "event": "RUNNING",
             "pid": 2, "tid": 1, "detail": ""},
            {"t_us": 1000.0, "cpu": 0, "cls": "THREAD", "event": "BLOCKED",
             "pid": 2, "tid": 1, "detail": "THRECEIVE"},
        ],
        "lanes": [
            {"key": "2/1", "pid": 2, "tid": 1, "label": "test-proc/1",
             "segments": [
                 {"t0": 0.0, "t1": 1000.0, "state": "RUNNING", "reason": None},
                 {"t0": 1000.0, "t1": 3000.0, "state": "BLOCKED",
                  "reason": "THRECEIVE"},
                 {"t0": 3000.0, "t1": 5000.0, "state": "READY", "reason": None},
             ]},
            {"key": "2/2", "pid": 2, "tid": 2, "label": "test-proc/2",
             "segments": [
                 {"t0": 0.0, "t1": 2000.0, "state": "RUNNING", "reason": None},
                 {"t0": 2000.0, "t1": 5000.0, "state": "BLOCKED",
                  "reason": "THRECEIVE"},
             ]},
        ],
        "interrupts": [
            {"cpu": 0, "irq": 5, "t0": 500.0, "t1": 520.0, "duration_us": 20.0},
        ],
        "stats": {
            "per_thread": [
                {"pid": 2, "tid": 1, "label": "test-proc/1",
                 "run_us": 3000.0, "ready_us": 2000.0, "blocked_us": 0.0,
                 "run_slices": 2, "max_slice_us": 2000.0,
                 "mean_slice_us": 1500.0, "switches": 3,
                 "sched_latency": {"count": 2, "mean_us": 120.0,
                                   "p50_us": 110.0, "p95_us": 130.0,
                                   "max_us": 130.0, "stdev_us": 14.1}},
                {"pid": 2, "tid": 2, "label": "test-proc/2",
                 "run_us": 2000.0, "ready_us": 0.0, "blocked_us": 3000.0,
                 "run_slices": 1, "max_slice_us": 2000.0,
                 "mean_slice_us": 2000.0, "switches": 1,
                 "sched_latency": {"count": 1, "mean_us": 80.0,
                                   "p50_us": 80.0, "p95_us": 80.0,
                                   "max_us": 80.0, "stdev_us": 0.0}},
            ],
            "per_cpu": [
                {"cpu": 0, "busy_us": 4000.0, "idle_us": 1000.0,
                 "utilization": 0.8},
                {"cpu": 1, "busy_us": 500.0, "idle_us": 4500.0,
                 "utilization": 0.1},
            ],
            "interrupts": [
                {"irq": 5, "count": 1, "total_us": 20.0, "mean_us": 20.0,
                 "max_us": 20.0},
            ],
            "global": {"events": 6, "threads": 2, "processes": 2,
                       "duration_us": 5000.0, "dropped_buffers": 0},
        },
    }


def empty_sections_data():
    """Same schema, but with every optional section empty."""
    data = minimal_data()
    data["lanes"] = []
    data["interrupts"] = []
    data["events"] = []
    data["threads"] = []
    data["processes"] = []
    data["stats"] = {
        "per_thread": [],
        "per_cpu": [],
        "interrupts": [],
        "global": {"events": 0, "threads": 0, "processes": 0,
                   "duration_us": 0.0, "dropped_buffers": 0},
    }
    data["meta"] = dict(data["meta"])
    data["meta"].update({"event_count": 0, "duration_us": 0.0,
                         "time_end_us": 0.0, "cpus": 0,
                         "cycles_per_sec": None, "unparsed_lines": 0})
    return data


class TestRenderReport(unittest.TestCase):
    def test_doctype_and_structure(self):
        html = render_report(minimal_data())
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn("<html", html)
        self.assertIn("</html>", html)
        self.assertIn("<title>QNX Trace Timeline</title>", html)

    def test_custom_title(self):
        html = render_report(minimal_data(), title="My Custom Trace")
        self.assertIn("<title>My Custom Trace</title>", html)
        self.assertIn("<h1>My Custom Trace</h1>", html)

    def test_embedded_json_contains_thread_labels(self):
        html = render_report(minimal_data())
        self.assertIn("window.TRACE_DATA =", html)
        match = re.search(r"window.TRACE_DATA = (\{.*?\});\s*\n", html, re.S)
        self.assertIsNotNone(match, "TRACE_DATA assignment not found")
        embedded = json.loads(match.group(1))
        self.assertEqual(embedded["meta"]["source_file"], "sample.tracelog")
        labels = [lane["label"] for lane in embedded["lanes"]]
        self.assertIn("test-proc/1", labels)
        self.assertIn("test-proc/2", labels)
        # The labels must also be visible somewhere in the raw output.
        self.assertIn("test-proc/1", html)
        self.assertIn("test-proc/2", html)

    def test_embedded_json_escapes_closing_script_tag(self):
        data = minimal_data()
        data["lanes"][0]["segments"][0]["reason"] = "</script><script>alert(1)"
        html = render_report(data)
        # Only the one legitimate script block may exist.
        self.assertEqual(html.count("<script"), 1)
        self.assertEqual(html.count("</script>"), 1)
        self.assertNotIn("</script><script>alert(1)", html)

    def test_header_shows_source_duration_and_counts(self):
        html = render_report(minimal_data())
        self.assertIn("sample.tracelog", html)
        self.assertIn("5.00 ms", html)  # 5000 us formatted for humans
        self.assertIn("1000000 Hz", html)

    def test_unparsed_lines_warning(self):
        data = minimal_data()
        data["meta"] = dict(data["meta"], unparsed_lines=3)
        html = render_report(data)
        self.assertIn("Warning", html)
        self.assertIn("3 line(s) could not be parsed", html)
        # No warning when everything parsed.
        self.assertNotIn("could not be parsed", render_report(minimal_data()))

    def test_no_external_resources(self):
        html = render_report(minimal_data())
        self.assertNotRegex(html, r"<script[^>]+src\s*=")
        self.assertNotRegex(html, r"<link\b")
        self.assertNotRegex(html, r"<img[^>]+src\s*=")
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    def test_timeline_controls_and_panels_present(self):
        html = render_report(minimal_data())
        for element_id in ("zoom-in", "zoom-out", "zoom-reset", "zoom-fit",
                           "timeline", "histogram", "filter-list",
                           "filter-search", "filter-running-only",
                           "detail-panel", "tooltip"):
            self.assertIn('id="%s"' % element_id, html)
        for word in ("Running", "Ready", "Blocked", "Interrupt",
                     "Per-thread statistics", "Interrupts by IRQ",
                     "Scheduling latency histogram"):
            self.assertIn(word, html)

    def test_stats_tables_rendered(self):
        html = render_report(minimal_data())
        # Per-thread rows and per-CPU utilisation cards.
        self.assertIn("test-proc/1", html)
        self.assertIn("80.0%", html)  # CPU 0 utilisation 0.8
        self.assertIn("10.0%", html)  # CPU 1 utilisation 0.1
        self.assertIn("IRQ", html)

    def test_empty_stats_lanes_interrupts_do_not_crash(self):
        html = render_report(empty_sections_data())
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn("window.TRACE_DATA =", html)
        self.assertIn("No thread statistics available.", html)
        self.assertIn("No interrupts recorded.", html)
        self.assertIn("No latency data available.", html)

    def test_empty_dict_does_not_crash(self):
        html = render_report({})
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn("window.TRACE_DATA = {};", html)

    def test_missing_optional_fields_do_not_crash(self):
        data = minimal_data()
        del data["meta"]["cycles_per_sec"]
        del data["meta"]["source_file"]
        data["lanes"][0]["segments"][0]["reason"] = None
        data["stats"]["per_thread"][0]["sched_latency"]["mean_us"] = None
        data["stats"]["per_thread"][0]["sched_latency"]["p95_us"] = None
        data["stats"]["per_thread"][0]["sched_latency"]["max_us"] = None
        data["stats"]["per_thread"][0]["max_slice_us"] = None
        data["interrupts"][0]["irq"] = None
        html = render_report(data)
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn("window.TRACE_DATA =", html)


if __name__ == "__main__":
    unittest.main()
