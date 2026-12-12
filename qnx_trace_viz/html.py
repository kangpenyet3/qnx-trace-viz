"""Self-contained HTML report renderer for qnx-trace-viz.

The only code file of the viewer. :func:`render_report` turns the JSON
schema produced by the parser into a single standalone HTML document:
all CSS and JavaScript are inline, there are no external resources, so
the file can be opened offline with a double-click.

Public API (used by ``parser.py``)::

    from .html import render_report
    html_text = render_report(data)
    html_text = render_report(data, title="QNX Trace Timeline")

``data`` follows the schema documented in the project README / task
contract.  Every access uses ``.get()`` with a safe default so missing
or empty sections never crash the render.
"""

from __future__ import annotations

import html as _html
import json
import math

__all__ = ["render_report"]


# ---------------------------------------------------------------------------
# Formatting helpers (server side, used for the header / stats panels)
# ---------------------------------------------------------------------------

def _safe_float(value, default=0.0):
    """Return ``value`` as a float, or ``default`` when it is not numeric."""
    try:
        if value is None:
            return default
        result = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(result) or math.isinf(result):
        return default
    return result


def _safe_int(value, default=0):
    """Return ``value`` as an int, or ``default`` when it is not numeric."""
    try:
        if value is None:
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _esc(value):
    """HTML-escape a value (``None`` becomes an empty string)."""
    if value is None:
        return ""
    return _html.escape(str(value), quote=True)


def _fmt_us(us):
    """Format a microsecond value with a human-friendly unit.

    850 -> ``"850.0 us"``, 1500 -> ``"1.50 ms"``, 2_500_000 -> ``"2.50 s"``.
    ``None`` / non-numeric values render as an em dash.
    """
    if us is None:
        return "\u2014"
    try:
        value = float(us)
    except (TypeError, ValueError):
        return "\u2014"
    if math.isnan(value) or math.isinf(value):
        return "\u2014"
    if abs(value) >= 1_000_000:
        return "%.2f s" % (value / 1_000_000.0)
    if abs(value) >= 1_000:
        return "%.2f ms" % (value / 1_000.0)
    return "%.1f \u00b5s" % value


def _fmt_duration_us(us):
    """Format the total trace duration for the header (ms-friendly)."""
    if us is None:
        return "\u2014"
    try:
        value = float(us)
    except (TypeError, ValueError):
        return "\u2014"
    if math.isnan(value) or math.isinf(value):
        return "\u2014"
    if value >= 1_000_000:
        return "%.2f s (%.2f ms)" % (value / 1_000_000.0, value / 1_000.0)
    if value >= 1_000:
        return "%.2f ms" % (value / 1_000.0)
    return "%.1f \u00b5s" % value


def _fmt_int(value):
    """Format an int with a thousands separator; ``None`` -> em dash."""
    if value is None:
        return "\u2014"
    try:
        return "%d" % int(value)
    except (TypeError, ValueError):
        return "\u2014"


def _fmt_latency(value):
    """Format a latency value in microseconds, or an em dash when absent."""
    if value is None:
        return "\u2014"
    return _fmt_us(value)


def _fmt_util(value):
    """Format a CPU utilisation value as a percentage.

    The schema stores utilisation as a float; values <= 1 are treated as
    a fraction (0.42 -> ``"42.0%"``), values > 1 as already a percentage.
    """
    if value is None:
        return "\u2014"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "\u2014"
    if math.isnan(number) or math.isinf(number):
        return "\u2014"
    if number <= 1.0:
        number *= 100.0
    return "%.1f%%" % number


def _json_for_script(data):
    """Serialise ``data`` to JSON that is safe inside a ``<script>`` block.

    ``json.dumps`` alone is not enough: a literal ``</script>`` inside a
    string value would close the script element.  Escaping ``</`` as
    ``<\\/`` keeps the JSON valid (``\\/`` is a legal JSON escape for
    ``/``) while making the HTML parser unable to see a closing tag.
    """
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    text = text.replace("</", "<\\/")
    text = text.replace("<!--", "<\\!--")
    text = text.replace("<script", "<\\script")
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return text


# ---------------------------------------------------------------------------
# Inline CSS (no external resources)
# ---------------------------------------------------------------------------

_CSS = r"""
* { box-sizing: border-box; }
:root {
  --bg: #f3f5f7;
  --card: #ffffff;
  --ink: #1c2530;
  --muted: #5b6b7c;
  --border: #d8dee6;
  --accent: #2563eb;
  --accent-soft: #e8effe;
  --warn-bg: #fff7e6;
  --warn-border: #f0b429;
  --warn-ink: #7a5200;
  --ok: #1f9d63;
  --mono: ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
}
html, body { margin: 0; padding: 0; }
body {
  background: var(--bg);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  font-size: 14px;
  line-height: 1.45;
  min-width: 960px;
}
a { color: var(--accent); }
.wrap { max-width: 1400px; margin: 0 auto; padding: 20px 24px 40px; }

/* ---- Header ---- */
header.report-head {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 20px 24px;
  margin-bottom: 16px;
}
header.report-head h1 { margin: 0 0 4px; font-size: 24px; line-height: 1.2; }
header.report-head .subtitle { color: var(--muted); font-size: 13px; }
header.report-head .subtitle code {
  font-family: var(--mono);
  font-size: 12px;
  background: #eef1f4;
  padding: 1px 5px;
  border-radius: 4px;
}
.meta-grid {
  display: flex; flex-wrap: wrap; gap: 8px 28px;
  margin-top: 14px; padding-top: 14px;
  border-top: 1px solid var(--border);
  font-size: 13px;
}
.meta-grid .meta-item b { display: block; font-size: 11px; text-transform: uppercase;
  letter-spacing: 0.05em; color: var(--muted); font-weight: 600; }
.meta-grid .meta-item span { font-family: var(--mono); font-size: 13px; }
.warning {
  margin-top: 14px; padding: 10px 14px;
  background: var(--warn-bg); border: 1px solid var(--warn-border);
  border-radius: 8px; color: var(--warn-ink); font-size: 13px;
}

/* ---- Summary cards ---- */
.cards { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; }
.card {
  background: var(--card); border: 1px solid var(--border); border-radius: 10px;
  padding: 12px 16px; min-width: 150px; flex: 1 1 150px;
}
.card .label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em;
  color: var(--muted); font-weight: 600; }
.card .value { font-size: 22px; font-weight: 700; margin-top: 2px; font-family: var(--mono); }
.card .sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
.card.cpu .value { color: var(--accent); }

/* ---- Toolbar ---- */
.toolbar {
  display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
  background: var(--card); border: 1px solid var(--border); border-radius: 10px;
  padding: 10px 12px; margin-bottom: 16px;
}
.toolbar .group-label { font-weight: 600; font-size: 13px; margin-right: 2px; }
.toolbar button {
  font: inherit; font-size: 13px; cursor: pointer;
  background: var(--accent-soft); color: #1d4ed8;
  border: 1px solid #b9cdf5; border-radius: 6px; padding: 6px 12px;
}
.toolbar button:hover { background: #dbe7fd; }
.toolbar .spacer { flex: 1; }
.toolbar .hint { font-size: 12px; color: var(--muted); }
.toolbar input[type="search"] {
  font: inherit; font-size: 13px; padding: 6px 10px;
  border: 1px solid var(--border); border-radius: 6px; min-width: 220px;
}

/* ---- Main layout: sidebar + timeline/stats ---- */
.layout { display: flex; gap: 16px; align-items: flex-start; }
.sidebar { width: 264px; flex: 0 0 264px; display: flex; flex-direction: column; gap: 16px; }
.main { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 16px; }
.panel {
  background: var(--card); border: 1px solid var(--border);
  border-radius: 10px; padding: 14px 16px;
}
.panel h2 { margin: 0 0 10px; font-size: 15px; }
.panel h3 { margin: 14px 0 8px; font-size: 13px; }
.panel .note { font-size: 12px; color: var(--muted); }

/* ---- Filters ---- */
.filter-list { max-height: 320px; overflow-y: auto; border: 1px solid var(--border);
  border-radius: 8px; padding: 6px 8px; }
.filter-list label {
  display: flex; align-items: center; gap: 7px;
  padding: 3px 2px; font-size: 13px; cursor: pointer;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.filter-list label input { flex: 0 0 auto; }
.filter-list label .swatch { width: 10px; height: 10px; border-radius: 2px; flex: 0 0 auto; }
.filter-list label.hidden-lane { opacity: 0.45; }
.filter-opt { display: flex; align-items: center; gap: 7px; font-size: 13px;
  margin: 8px 0; cursor: pointer; }
.filter-opt input { flex: 0 0 auto; }
#filter-search { width: 100%; font: inherit; font-size: 13px; padding: 6px 10px;
  border: 1px solid var(--border); border-radius: 6px; margin-bottom: 8px; }

/* ---- Segment detail (pinned) ---- */
#detail-panel dl { margin: 0; font-size: 13px; }
#detail-panel dt { color: var(--muted); font-size: 11px; text-transform: uppercase;
  letter-spacing: 0.05em; margin-top: 8px; }
#detail-panel dt:first-child { margin-top: 0; }
#detail-panel dd { margin: 1px 0 0; font-family: var(--mono); word-break: break-word; }
#detail-panel .empty { color: var(--muted); font-size: 13px; }
.state-chip { display: inline-block; padding: 1px 8px; border-radius: 999px;
  font-size: 12px; font-weight: 600; color: #fff; }
.state-RUNNING { background: #1f9d63; }
.state-READY { background: #d9930d; }
.state-BLOCKED { background: #64748b; }

/* ---- Timeline (dark) ---- */
.timeline-panel { padding: 14px 16px 10px; }
.timeline-scroll { overflow-x: auto; }
#timeline { display: block; background: #131a23; border-radius: 8px; cursor: grab; }
#timeline.dragging { cursor: grabbing; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 18px; margin-top: 10px; font-size: 12px; color: var(--muted); }
.legend .key { display: inline-flex; align-items: center; gap: 6px; }
.legend .box { width: 12px; height: 12px; border-radius: 3px; display: inline-block; }
#tooltip {
  position: fixed; z-index: 50; display: none; pointer-events: none;
  background: #0f1720; color: #e6edf3; border: 1px solid #334155;
  border-radius: 8px; padding: 8px 11px; font-size: 12px; line-height: 1.5;
  max-width: 340px; box-shadow: 0 6px 20px rgba(0, 0, 0, 0.35);
}
#tooltip .tt-title { font-weight: 700; font-size: 13px; margin-bottom: 2px; }
#tooltip .tt-row b { color: #9fb3c8; font-weight: 600; }
#tooltip code { font-family: var(--mono); }

/* ---- Stats tables ---- */
table.stats { width: 100%; border-collapse: collapse; font-size: 13px; }
table.stats th, table.stats td { padding: 7px 10px; border-bottom: 1px solid var(--border);
  text-align: right; white-space: nowrap; }
table.stats th:first-child, table.stats td:first-child { text-align: left; }
table.stats thead th {
  text-align: right; font-size: 12px; text-transform: uppercase; letter-spacing: 0.03em;
  color: var(--muted); cursor: pointer; user-select: none; background: #f8fafc;
}
table.stats thead th:first-child { text-align: left; }
table.stats thead th:hover { color: var(--ink); }
table.stats thead th .arrow { font-size: 10px; }
table.stats td.num, table.stats th.num { font-family: var(--mono); }
table.stats tbody tr:hover { background: #f6f9fc; }
.table-scroll { overflow-x: auto; }
.empty-msg { color: var(--muted); font-size: 13px; padding: 8px 0; }

/* ---- Histogram ---- */
#histogram { display: block; max-width: 100%; }
.hist-wrap { overflow-x: auto; }

footer.foot { margin-top: 20px; color: var(--muted); font-size: 12px; text-align: center; }

@media (max-width: 1100px) {
  .layout { flex-direction: column; }
  .sidebar { width: 100%; flex: 1 1 auto; }
}
"""


# ---------------------------------------------------------------------------
# Inline JavaScript (no external resources)
# ---------------------------------------------------------------------------

_JS = r"""
(function () {
  "use strict";

  var data = window.TRACE_DATA || {};
  var meta = data.meta || {};
  var lanes = Array.isArray(data.lanes) ? data.lanes : [];
  var interrupts = Array.isArray(data.interrupts) ? data.interrupts : [];
  var stats = data.stats || {};
  var perThread = Array.isArray(stats.per_thread) ? stats.per_thread : [];

  var durationUs = num(meta.duration_us, 0);
  if (!durationUs) {
    durationUs = num(meta.time_end_us, 0) - num(meta.time_start_us, 0);
  }
  if (!durationUs || durationUs <= 0) { durationUs = 1; }
  var startUs = num(meta.time_start_us, 0);

  function num(v, dflt) {
    var n = Number(v);
    return (v === null || v === undefined || isNaN(n) || !isFinite(n)) ? dflt : n;
  }
  function fmtUs(us) {
    if (us === null || us === undefined || isNaN(us)) { return "\u2014"; }
    var a = Math.abs(us);
    if (a >= 1000000) { return (us / 1000000).toFixed(2) + " s"; }
    if (a >= 1000) { return (us / 1000).toFixed(2) + " ms"; }
    return us.toFixed(1) + " \u00b5s";
  }
  function fmtClock(us) {
    if (us === null || us === undefined || isNaN(us)) { return "\u2014"; }
    var a = Math.abs(us);
    if (a >= 1000000) { return (us / 1000000).toFixed(3) + " s"; }
    if (a >= 1000) { return (us / 1000).toFixed(2) + " ms"; }
    return us.toFixed(1) + " \u00b5s";
  }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  /* ------------------------------------------------------------------ */
  /* Filters                                                             */
  /* ------------------------------------------------------------------ */
  var laneState = {};   // key -> visible (bool)
  lanes.forEach(function (lane) { laneState[lane.key] = true; });

  var filterList = document.getElementById("filter-list");
  var filterSearch = document.getElementById("filter-search");
  var runningOnlyBox = document.getElementById("filter-running-only");
  var filterCount = document.getElementById("filter-count");

  var STATE_COLORS = { RUNNING: "#2fbf71", READY: "#f5b301", BLOCKED: "#7d8aa5" };

  function laneHasRunning(lane) {
    return (lane.segments || []).some(function (s) { return s.state === "RUNNING"; });
  }
  function laneLabel(lane) {
    if (lane.label) { return lane.label; }
    return lane.pid + "/" + lane.tid;
  }

  function buildFilterList() {
    if (!filterList) { return; }
    filterList.innerHTML = "";
    if (!lanes.length) {
      var p = document.createElement("p");
      p.className = "note";
      p.textContent = "No threads in this trace.";
      filterList.appendChild(p);
      return;
    }
    lanes.forEach(function (lane) {
      var label = document.createElement("label");
      var box = document.createElement("input");
      box.type = "checkbox";
      box.checked = laneState[lane.key] !== false;
      box.addEventListener("change", function () {
        laneState[lane.key] = box.checked;
        label.classList.toggle("hidden-lane", !box.checked);
        drawTimeline();
      });
      var swatch = document.createElement("span");
      swatch.className = "swatch";
      swatch.style.background = laneHasRunning(lane) ? STATE_COLORS.RUNNING : "#94a3b8";
      var text = document.createElement("span");
      text.textContent = laneLabel(lane);
      text.title = laneLabel(lane);
      label.appendChild(box);
      label.appendChild(swatch);
      label.appendChild(text);
      label.classList.toggle("hidden-lane", !box.checked);
      filterList.appendChild(label);
    });
  }

  function visibleLanes() {
    var query = filterSearch ? filterSearch.value.trim().toLowerCase() : "";
    var runningOnly = runningOnlyBox ? runningOnlyBox.checked : false;
    return lanes.filter(function (lane) {
      if (laneState[lane.key] === false) { return false; }
      if (runningOnly && !laneHasRunning(lane)) { return false; }
      if (query && laneLabel(lane).toLowerCase().indexOf(query) === -1) { return false; }
      return true;
    });
  }

  function updateFilterCount() {
    if (filterCount) {
      var vis = visibleLanes().length;
      filterCount.textContent = vis + " of " + lanes.length + " lanes shown";
    }
  }

  /* ------------------------------------------------------------------ */
  /* Timeline canvas                                                     */
  /* ------------------------------------------------------------------ */
  var canvas = document.getElementById("timeline");
  var ctx = canvas ? canvas.getContext("2d") : null;
  var tooltip = document.getElementById("tooltip");
  var detailPanel = document.getElementById("detail-panel");

  var LABEL_W = 190;
  var LANE_H = 28;
  var IRQ_LANE_H = 20;
  var AXIS_H = 28;
  var TOP_PAD = 8;

  var view = { t0: startUs, t1: startUs + durationUs };
  var hitZones = [];   // {x, y, w, h, lane, seg} in CSS pixels
  var hoverZone = null;
  var isDragging = false;
  var dragMoved = 0;
  var dragStartX = 0;
  var dragStartT0 = 0;
  var dragStartT1 = 0;

  function irqCpus() {
    var seen = {};
    var out = [];
    interrupts.forEach(function (irq) {
      var c = irq.cpu;
      if (c === null || c === undefined) { return; }
      if (!seen[c]) { seen[c] = true; out.push(c); }
    });
    out.sort(function (a, b) { return a - b; });
    return out;
  }

  function canvasWidth() {
    var parent = canvas.parentElement;
    var w = parent ? parent.clientWidth : 800;
    return Math.max(w, 480);
  }

  function timeToX(t, width) {
    var plotW = width - LABEL_W;
    return LABEL_W + ((t - view.t0) / (view.t1 - view.t0)) * plotW;
  }
  function xToTime(x, width) {
    var plotW = width - LABEL_W;
    return view.t0 + ((x - LABEL_W) / plotW) * (view.t1 - view.t0);
  }

  function niceStep(range, targetTicks) {
    var raw = range / targetTicks;
    var mag = Math.pow(10, Math.floor(Math.log10(raw)));
    var norm = raw / mag;
    var step;
    if (norm < 1.5) { step = 1; }
    else if (norm < 3.5) { step = 2; }
    else if (norm < 7.5) { step = 5; }
    else { step = 10; }
    return step * mag;
  }

  function drawTimeline() {
    if (!canvas || !ctx) { return; }
    var shown = visibleLanes();
    var cpus = irqCpus();
    var irqH = cpus.length * IRQ_LANE_H;
    var lanesH = shown.length * LANE_H;
    var height = TOP_PAD + irqH + (cpus.length ? 6 : 0) + lanesH + AXIS_H + 6;
    if (!shown.length && !cpus.length) { height = 120; }

    var width = canvasWidth();
    var dpr = window.devicePixelRatio || 1;
    canvas.style.width = width + "px";
    canvas.style.height = height + "px";
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    // Background.
    ctx.fillStyle = "#131a23";
    ctx.fillRect(0, 0, width, height);

    hitZones = [];
    var y = TOP_PAD;

    // Interrupt lanes (one per CPU, on top).
    if (cpus.length) {
      ctx.fillStyle = "#8b98a9";
      ctx.font = "600 11px system-ui, -apple-system, sans-serif";
      ctx.textBaseline = "middle";
      ctx.fillText("INTERRUPTS", 10, y + IRQ_LANE_H / 2);
      cpus.forEach(function (cpu, idx) {
        var laneY = y + idx * IRQ_LANE_H;
        ctx.fillStyle = "#5b6b7c";
        ctx.font = "11px system-ui, -apple-system, sans-serif";
        ctx.fillText("CPU " + cpu, 78, laneY + IRQ_LANE_H / 2);
        interrupts.forEach(function (irq) {
          if (irq.cpu !== cpu) { return; }
          var x0 = timeToX(num(irq.t0, 0), width);
          var x1 = timeToX(num(irq.t1, num(irq.t0, 0)), width);
          if (x1 < LABEL_W || x0 > width) { return; }
          var rx = Math.max(x0, LABEL_W);
          var rw = Math.max(2, Math.min(x1, width) - rx);
          ctx.fillStyle = "#e5484d";
          ctx.fillRect(rx, laneY + 4, rw, IRQ_LANE_H - 8);
          hitZones.push({
            x: rx, y: laneY, w: rw, h: IRQ_LANE_H,
            kind: "irq", cpu: cpu, irq: irq.irq,
            t0: num(irq.t0, 0), t1: num(irq.t1, num(irq.t0, 0))
          });
        });
      });
      y += irqH + 6;
      ctx.strokeStyle = "#26313f";
      ctx.beginPath(); ctx.moveTo(0, y - 3); ctx.lineTo(width, y - 3); ctx.stroke();
    }

    // Thread lanes.
    if (!shown.length) {
      ctx.fillStyle = "#8b98a9";
      ctx.font = "13px system-ui, -apple-system, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("No lanes to display — adjust the filters.", width / 2, y + 40);
      ctx.textAlign = "left";
    }
    shown.forEach(function (lane, li) {
      var laneY = y + li * LANE_H;
      // Lane label.
      ctx.fillStyle = "#dbe4ee";
      ctx.font = "12px system-ui, -apple-system, sans-serif";
      ctx.textBaseline = "middle";
      var label = laneLabel(lane);
      if (label.length > 26) { label = label.slice(0, 24) + "\u2026"; }
      ctx.fillText(label, 10, laneY + LANE_H / 2);
      // Lane background + separator.
      ctx.fillStyle = li % 2 === 0 ? "rgba(255,255,255,0.02)" : "rgba(0,0,0,0.15)";
      ctx.fillRect(LABEL_W, laneY, width - LABEL_W, LANE_H);
      ctx.strokeStyle = "#1e2836";
      ctx.beginPath(); ctx.moveTo(0, laneY + LANE_H - 0.5); ctx.lineTo(width, laneY + LANE_H - 0.5); ctx.stroke();
      // Segments.
      (lane.segments || []).forEach(function (seg) {
        var t0 = num(seg.t0, 0);
        var t1 = num(seg.t1, t0);
        if (t1 < t0) { var tmp = t0; t0 = t1; t1 = tmp; }
        var x0 = timeToX(t0, width);
        var x1 = timeToX(t1, width);
        if (x1 < LABEL_W || x0 > width) { return; }
        var rx = Math.max(x0, LABEL_W);
        var rw = Math.max(1.5, Math.min(x1, width) - rx);
        ctx.fillStyle = STATE_COLORS[seg.state] || "#94a3b8";
        if (hoverZone && hoverZone.seg === seg) { ctx.fillStyle = "#ffffff"; }
        var segH = LANE_H - 10;
        ctx.beginPath();
        var r = 3;
        var sx = rx, sy = laneY + 5, sw = rw, sh = segH;
        ctx.moveTo(sx + r, sy);
        ctx.arcTo(sx + sw, sy, sx + sw, sy + sh, r);
        ctx.arcTo(sx + sw, sy + sh, sx, sy + sh, r);
        ctx.arcTo(sx, sy + sh, sx, sy, r);
        ctx.arcTo(sx, sy, sx + sw, sy, r);
        ctx.closePath();
        ctx.fill();
        hitZones.push({
          x: rx, y: laneY + 5, w: rw, h: segH,
          kind: "segment", lane: lane, seg: seg, t0: t0, t1: t1
        });
      });
    });
    var axisY = y + lanesH;

    // Time axis.
    ctx.strokeStyle = "#334155";
    ctx.beginPath(); ctx.moveTo(LABEL_W, axisY + 0.5); ctx.lineTo(width, axisY + 0.5); ctx.stroke();
    var range = view.t1 - view.t0;
    var step = niceStep(range, 8);
    ctx.fillStyle = "#8b98a9";
    ctx.font = "11px ui-monospace, Menlo, Consolas, monospace";
    ctx.textBaseline = "top";
    var firstTick = Math.ceil(view.t0 / step) * step;
    for (var t = firstTick; t <= view.t1; t += step) {
      var x = timeToX(t, width);
      if (x < LABEL_W - 4 || x > width - 4) { continue; }
      ctx.strokeStyle = "#334155";
      ctx.beginPath(); ctx.moveTo(x, axisY); ctx.lineTo(x, axisY + 6); ctx.stroke();
      ctx.fillText(fmtClock(t), x + 3, axisY + 8);
    }
    ctx.fillStyle = "#5b6b7c";
    ctx.fillText("time (relative to trace start)", LABEL_W + 2, axisY + AXIS_H - 12);

    updateFilterCount();
  }

  function zoneKey(zone) {
    if (!zone) { return ""; }
    if (zone.kind === "irq") { return "irq:" + zone.cpu + ":" + zone.t0 + ":" + zone.t1; }
    return "seg:" + zone.lane.key + ":" + zone.t0 + ":" + zone.t1 + ":" + (zone.seg.state || "");
  }

  function zoneAt(mx, my) {
    for (var i = hitZones.length - 1; i >= 0; i--) {
      var z = hitZones[i];
      if (mx >= z.x && mx <= z.x + z.w && my >= z.y && my <= z.y + z.h) { return z; }
    }
    return null;
  }

  function showTooltip(zone, clientX, clientY) {
    if (!tooltip) { return; }
    var html;
    if (zone.kind === "irq") {
      html = '<div class="tt-title">Interrupt — CPU ' + esc(zone.cpu) + "</div>" +
        '<div class="tt-row"><b>IRQ:</b> ' + esc(zone.irq === null || zone.irq === undefined ? "n/a" : zone.irq) + "</div>" +
        '<div class="tt-row"><b>Time:</b> <code>' + esc(fmtClock(zone.t0)) + " \u2013 " + esc(fmtClock(zone.t1)) + "</code></div>" +
        '<div class="tt-row"><b>Duration:</b> <code>' + esc(fmtUs(zone.t1 - zone.t0)) + "</code></div>";
    } else {
      var seg = zone.seg;
      var reason = seg.reason ? esc(seg.reason) : "\u2014";
      html = '<div class="tt-title">' + esc(laneLabel(zone.lane)) + "</div>" +
        '<div class="tt-row"><b>State:</b> ' + esc(seg.state || "unknown") + "</div>" +
        '<div class="tt-row"><b>Reason:</b> <code>' + reason + "</code></div>" +
        '<div class="tt-row"><b>Time:</b> <code>' + esc(fmtClock(zone.t0)) + " \u2013 " + esc(fmtClock(zone.t1)) + "</code></div>" +
        '<div class="tt-row"><b>Duration:</b> <code>' + esc(fmtUs(zone.t1 - zone.t0)) + "</code></div>";
    }
    tooltip.innerHTML = html;
    tooltip.style.display = "block";
    var pad = 14;
    var tw = tooltip.offsetWidth, th = tooltip.offsetHeight;
    var left = clientX + pad;
    var top = clientY + pad;
    if (left + tw > window.innerWidth - 8) { left = clientX - tw - pad; }
    if (top + th > window.innerHeight - 8) { top = clientY - th - pad; }
    tooltip.style.left = left + "px";
    tooltip.style.top = top + "px";
  }
  function hideTooltip() { if (tooltip) { tooltip.style.display = "none"; } }

  function pinDetail(zone) {
    if (!detailPanel) { return; }
    var html;
    if (zone.kind === "irq") {
      html = "<dl>" +
        "<dt>Type</dt><dd>Interrupt</dd>" +
        "<dt>CPU</dt><dd>" + esc(zone.cpu) + "</dd>" +
        "<dt>IRQ</dt><dd>" + esc(zone.irq === null || zone.irq === undefined ? "n/a" : zone.irq) + "</dd>" +
        "<dt>Start</dt><dd>" + esc(fmtClock(zone.t0)) + "</dd>" +
        "<dt>End</dt><dd>" + esc(fmtClock(zone.t1)) + "</dd>" +
        "<dt>Duration</dt><dd>" + esc(fmtUs(zone.t1 - zone.t0)) + "</dd>" +
        "</dl>";
    } else {
      var seg = zone.seg;
      html = "<dl>" +
        "<dt>Thread</dt><dd>" + esc(laneLabel(zone.lane)) + "</dd>" +
        "<dt>PID / TID</dt><dd>" + esc(zone.lane.pid) + " / " + esc(zone.lane.tid) + "</dd>" +
        '<dt>State</dt><dd><span class="state-chip state-' + esc(seg.state || "") + '">' + esc(seg.state || "unknown") + "</span></dd>" +
        "<dt>Reason</dt><dd>" + esc(seg.reason || "\u2014") + "</dd>" +
        "<dt>Start</dt><dd>" + esc(fmtClock(zone.t0)) + "</dd>" +
        "<dt>End</dt><dd>" + esc(fmtClock(zone.t1)) + "</dd>" +
        "<dt>Duration</dt><dd>" + esc(fmtUs(zone.t1 - zone.t0)) + "</dd>" +
        "</dl>";
    }
    detailPanel.innerHTML = html;
  }

  function zoomAt(factor, centerX) {
    var width = canvasWidth();
    var centerT = centerX === undefined ? (view.t0 + view.t1) / 2 : xToTime(centerX, width);
    var span = (view.t1 - view.t0) * factor;
    if (span < 1) { span = 1; }
    if (span > durationUs * 4) { span = durationUs * 4; }
    var frac = span === 0 ? 0.5 : (centerT - view.t0) / (view.t1 - view.t0);
    view.t0 = centerT - span * frac;
    view.t1 = centerT + span * (1 - frac);
    drawTimeline();
  }
  function resetView() {
    view.t0 = startUs;
    view.t1 = startUs + durationUs;
    drawTimeline();
  }

  if (canvas && ctx) {
    canvas.addEventListener("wheel", function (e) {
      e.preventDefault();
      var rect = canvas.getBoundingClientRect();
      var mx = e.clientX - rect.left;
      zoomAt(e.deltaY > 0 ? 1.25 : 0.8, mx);
    }, { passive: false });

    canvas.addEventListener("mousedown", function (e) {
      isDragging = true;
      dragMoved = 0;
      dragStartX = e.clientX;
      dragStartT0 = view.t0;
      dragStartT1 = view.t1;
      canvas.classList.add("dragging");
    });
    window.addEventListener("mousemove", function (e) {
      if (!isDragging) {
        if (!canvas) { return; }
        var rect = canvas.getBoundingClientRect();
        var mx = e.clientX - rect.left;
        var my = e.clientY - rect.top;
        if (mx < 0 || my < 0 || mx > rect.width || my > rect.height) {
          hoverZone = null; hideTooltip(); return;
        }
        var zone = zoneAt(mx, my);
        if (zoneKey(zone) !== zoneKey(hoverZone)) {
          hoverZone = zone;
          canvas.style.cursor = zone ? "pointer" : "grab";
          drawTimeline();
        }
        if (zone) { showTooltip(zone, e.clientX, e.clientY); }
        else { hideTooltip(); }
        return;
      }
      var dx = e.clientX - dragStartX;
      dragMoved = Math.max(dragMoved, Math.abs(dx));
      if (dragMoved > 2) { hideTooltip(); }
      var width = canvasWidth();
      var plotW = width - LABEL_W;
      var dt = (dx / plotW) * (dragStartT1 - dragStartT0);
      view.t0 = dragStartT0 - dt;
      view.t1 = dragStartT1 - dt;
      drawTimeline();
    });
    window.addEventListener("mouseup", function (e) {
      if (!isDragging) { return; }
      isDragging = false;
      canvas.classList.remove("dragging");
      if (dragMoved <= 3) {
        var rect = canvas.getBoundingClientRect();
        var zone = zoneAt(e.clientX - rect.left, e.clientY - rect.top);
        if (zone) { pinDetail(zone); }
      }
    });
    canvas.addEventListener("mouseleave", function () {
      hoverZone = null;
      hideTooltip();
    });
    window.addEventListener("resize", drawTimeline);
  }

  function bindBtn(id, fn) {
    var el = document.getElementById(id);
    if (el) { el.addEventListener("click", fn); }
  }
  bindBtn("zoom-in", function () { zoomAt(0.5); });
  bindBtn("zoom-out", function () { zoomAt(2); });
  bindBtn("zoom-reset", resetView);
  bindBtn("zoom-fit", resetView);

  if (filterSearch) {
    filterSearch.addEventListener("input", drawTimeline);
  }
  if (runningOnlyBox) {
    runningOnlyBox.addEventListener("change", drawTimeline);
  }

  /* ------------------------------------------------------------------ */
  /* Sortable per-thread table                                           */
  /* ------------------------------------------------------------------ */
  document.querySelectorAll("table.sortable").forEach(function (table) {
    var headers = table.querySelectorAll("thead th[data-sort]");
    headers.forEach(function (th) {
      th.addEventListener("click", function () {
        var key = th.getAttribute("data-sort");
        var type = th.getAttribute("data-type") || "text";
        var dir = th.getAttribute("data-dir") === "asc" ? "desc" : "asc";
        headers.forEach(function (h) {
          h.removeAttribute("data-dir");
          var arrow = h.querySelector(".arrow");
          if (arrow) { arrow.textContent = ""; }
        });
        th.setAttribute("data-dir", dir);
        var arrow = th.querySelector(".arrow");
        if (arrow) { arrow.textContent = dir === "asc" ? " \u25b2" : " \u25bc"; }
        var body = table.querySelector("tbody");
        if (!body) { return; }
        var rows = Array.prototype.slice.call(body.querySelectorAll("tr"));
        var idx = Array.prototype.indexOf.call(th.parentNode.children, th);
        rows.sort(function (a, b) {
          var av = a.children[idx].getAttribute("data-value");
          var bv = b.children[idx].getAttribute("data-value");
          if (av === null) { av = a.children[idx].textContent.trim(); }
          if (bv === null) { bv = b.children[idx].textContent.trim(); }
          var cmp;
          if (type === "num") {
            var an = parseFloat(av);
            var bn = parseFloat(bv);
            if (isNaN(an)) { an = -Infinity; }
            if (isNaN(bn)) { bn = -Infinity; }
            cmp = an - bn;
          } else {
            cmp = String(av).localeCompare(String(bv));
          }
          return dir === "asc" ? cmp : -cmp;
        });
        rows.forEach(function (r) { body.appendChild(r); });
      });
    });
  });

  /* ------------------------------------------------------------------ */
  /* Scheduling-latency histogram                                        */
  /* ------------------------------------------------------------------ */
  function drawHistogram() {
    var histCanvas = document.getElementById("histogram");
    var emptyMsg = document.getElementById("hist-empty");
    if (!histCanvas) { return; }
    var values = [];
    perThread.forEach(function (row) {
      var lat = row.sched_latency || {};
      if (lat && lat.count > 0 && lat.mean_us !== null && lat.mean_us !== undefined) {
        values.push(Number(lat.mean_us));
      }
    });
    if (!values.length) {
      histCanvas.style.display = "none";
      if (emptyMsg) { emptyMsg.style.display = "block"; }
      return;
    }
    if (emptyMsg) { emptyMsg.style.display = "none"; }
    histCanvas.style.display = "block";

    var bins = 8;
    var min = Math.min.apply(null, values);
    var max = Math.max.apply(null, values);
    var counts = new Array(bins).fill(0);
    var span = max - min;
    values.forEach(function (v) {
      var b = span === 0 ? 0 : Math.min(bins - 1, Math.floor(((v - min) / span) * bins));
      counts[b] += 1;
    });

    var w = Math.max(420, histCanvas.parentElement ? histCanvas.parentElement.clientWidth - 4 : 600);
    var h = 180;
    var dpr = window.devicePixelRatio || 1;
    histCanvas.style.width = w + "px";
    histCanvas.style.height = h + "px";
    histCanvas.width = Math.round(w * dpr);
    histCanvas.height = Math.round(h * dpr);
    var hctx = histCanvas.getContext("2d");
    hctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    hctx.clearRect(0, 0, w, h);

    var padL = 36, padB = 28, padT = 10, padR = 10;
    var plotW = w - padL - padR;
    var plotH = h - padT - padB;
    var maxCount = Math.max.apply(null, counts);
    if (maxCount === 0) { maxCount = 1; }

    hctx.strokeStyle = "#d8dee6";
    hctx.fillStyle = "#5b6b7c";
    hctx.font = "11px ui-monospace, Menlo, Consolas, monospace";
    hctx.textBaseline = "middle";
    for (var g = 0; g <= 4; g++) {
      var gy = padT + plotH - (plotH * g) / 4;
      hctx.beginPath(); hctx.moveTo(padL, gy); hctx.lineTo(w - padR, gy); hctx.stroke();
      hctx.textAlign = "right";
      hctx.fillText(String(Math.round((maxCount * g) / 4)), padL - 6, gy);
    }
    var barW = plotW / bins;
    counts.forEach(function (c, i) {
      var bh = (c / maxCount) * plotH;
      var bx = padL + i * barW + 2;
      hctx.fillStyle = "#2563eb";
      hctx.fillRect(bx, padT + plotH - bh, barW - 4, bh);
      hctx.fillStyle = "#1c2530";
      hctx.textAlign = "center";
      hctx.fillText(String(c), bx + (barW - 4) / 2, padT + plotH - bh - 8);
    });
    hctx.fillStyle = "#5b6b7c";
    hctx.textAlign = "left";
    hctx.fillText(fmtUs(min), padL, h + 4 - 14);
    hctx.textAlign = "right";
    hctx.fillText(fmtUs(max), w - padR, h + 4 - 14);
    hctx.textAlign = "center";
    hctx.fillText("mean scheduling latency per thread (\u00b5s / ms)", padL + plotW / 2, h - 2);
  }
  window.addEventListener("resize", drawHistogram);

  /* ------------------------------------------------------------------ */
  /* Init                                                                */
  /* ------------------------------------------------------------------ */
  buildFilterList();
  drawTimeline();
  drawHistogram();
})();
"""


# ---------------------------------------------------------------------------
# Server-side HTML fragments
# ---------------------------------------------------------------------------

def _render_header(data, title):
    meta = data.get("meta") or {}
    stats = data.get("stats") or {}
    glob = stats.get("global") or {}

    source = meta.get("source_file") or ""
    duration = _safe_float(meta.get("duration_us"), 0.0)
    if not duration:
        duration = _safe_float(meta.get("time_end_us"), 0.0) - _safe_float(
            meta.get("time_start_us"), 0.0
        )
    events = _safe_int(meta.get("event_count"), len(data.get("events") or []))
    if not events:
        events = _safe_int(glob.get("events"), 0)
    n_threads = len(data.get("threads") or []) or _safe_int(glob.get("threads"), 0)
    if not n_threads:
        n_threads = len(data.get("lanes") or [])
    n_procs = len(data.get("processes") or []) or _safe_int(glob.get("processes"), 0)
    n_cpus = _safe_int(meta.get("cpus"), 0)
    per_cpu = stats.get("per_cpu") or []
    if not n_cpus:
        n_cpus = len(per_cpu)
    if not n_cpus:
        cpus_seen = set()
        for ev in data.get("events") or []:
            if isinstance(ev, dict) and ev.get("cpu") is not None:
                cpus_seen.add(ev.get("cpu"))
        n_cpus = len(cpus_seen)
    cps = meta.get("cycles_per_sec")
    cps_text = _fmt_int(cps) + " Hz" if cps is not None else "\u2014"
    unparsed = _safe_int(meta.get("unparsed_lines"), 0)

    warning = ""
    if unparsed > 0:
        warning = (
            '<div class="warning" role="alert"><strong>Warning:</strong> '
            "%s line(s) could not be parsed and were skipped.</div>"
            % _fmt_int(unparsed)
        )

    return (
        '<header class="report-head">'
        "<h1>%s</h1>"
        '<div class="subtitle">Source file: <code>%s</code></div>'
        '<div class="meta-grid">'
        '<div class="meta-item"><b>Duration</b><span>%s</span></div>'
        '<div class="meta-item"><b>Events</b><span>%s</span></div>'
        '<div class="meta-item"><b>Threads</b><span>%s</span></div>'
        '<div class="meta-item"><b>Processes</b><span>%s</span></div>'
        '<div class="meta-item"><b>CPUs</b><span>%s</span></div>'
        '<div class="meta-item"><b>Cycles / sec</b><span>%s</span></div>'
        '<div class="meta-item"><b>Unparsed lines</b><span>%s</span></div>'
        "</div>%s</header>"
        % (
            _esc(title),
            _esc(source) if source else "\u2014",
            _esc(_fmt_duration_us(duration)),
            _fmt_int(events),
            _fmt_int(n_threads),
            _fmt_int(n_procs),
            _fmt_int(n_cpus),
            _esc(cps_text),
            _fmt_int(unparsed),
            warning,
        )
    )


def _render_summary_cards(data):
    meta = data.get("meta") or {}
    stats = data.get("stats") or {}
    glob = stats.get("global") or {}
    per_cpu = stats.get("per_cpu") or []

    duration = _safe_float(meta.get("duration_us"), 0.0)
    if not duration:
        duration = _safe_float(meta.get("time_end_us"), 0.0) - _safe_float(
            meta.get("time_start_us"), 0.0
        )
    events = _safe_int(meta.get("event_count"), len(data.get("events") or []))
    if not events:
        events = _safe_int(glob.get("events"), 0)
    dropped = _safe_int(glob.get("dropped_buffers"), 0)

    cards = [
        '<div class="card"><div class="label">Duration</div>'
        '<div class="value">%s</div>'
        '<div class="sub">trace wall time</div></div>' % _esc(_fmt_duration_us(duration)),
        '<div class="card"><div class="label">Events</div>'
        '<div class="value">%s</div>'
        '<div class="sub">parsed trace events</div></div>' % _fmt_int(events),
        '<div class="card"><div class="label">Threads</div>'
        '<div class="value">%s</div>'
        '<div class="sub">lanes in the timeline</div></div>'
        % _fmt_int(len(data.get("lanes") or []) or len(data.get("threads") or [])),
        '<div class="card"><div class="label">Dropped buffers</div>'
        '<div class="value">%s</div>'
        '<div class="sub">lost trace buffers</div></div>' % _fmt_int(dropped),
    ]
    for row in per_cpu:
        if not isinstance(row, dict):
            continue
        cpu = row.get("cpu")
        cards.append(
            '<div class="card cpu"><div class="label">CPU %s utilisation</div>'
            '<div class="value">%s</div>'
            '<div class="sub">busy %s &middot; idle %s</div></div>'
            % (
                _esc(cpu if cpu is not None else "?"),
                _esc(_fmt_util(row.get("utilization"))),
                _esc(_fmt_us(row.get("busy_us"))),
                _esc(_fmt_us(row.get("idle_us"))),
            )
        )
    if not per_cpu:
        cards.append(
            '<div class="card cpu"><div class="label">CPU utilisation</div>'
            '<div class="value">\u2014</div>'
            '<div class="sub">no per-CPU statistics</div></div>'
        )
    return '<section class="cards" aria-label="Summary">' + "".join(cards) + "</section>"


def _render_thread_table(data):
    stats = data.get("stats") or {}
    rows = stats.get("per_thread") or []
    headers = [
        ("Thread", "thread", "text"),
        ("Run", "run_us", "num"),
        ("Ready", "ready_us", "num"),
        ("Blocked", "blocked_us", "num"),
        ("Slices", "run_slices", "num"),
        ("Max slice", "max_slice_us", "num"),
        ("Switches", "switches", "num"),
        ("Mean latency", "mean_lat", "num"),
        ("p95 latency", "p95_lat", "num"),
        ("Max latency", "max_lat", "num"),
    ]
    head_html = "".join(
        '<th data-sort="%s" data-type="%s">%s<span class="arrow"></span></th>'
        % (key, typ, label)
        for label, key, typ in headers
    )
    if not rows:
        body = (
            '<tr><td colspan="10" style="text-align:left">'
            "No thread statistics available.</td></tr>"
        )
        return (
            '<div class="panel"><h2>Per-thread statistics</h2>'
            '<div class="table-scroll"><table class="stats sortable">'
            "<thead><tr>%s</tr></thead><tbody>%s</tbody></table></div></div>"
            % (head_html, body)
        )

    body_parts = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        lat = row.get("sched_latency") or {}
        if not isinstance(lat, dict):
            lat = {}
        label = row.get("label")
        if not label:
            label = "%s/%s" % (row.get("pid"), row.get("tid"))
        cells = [
            (_esc(label), label),
            (_esc(_fmt_us(row.get("run_us"))), _safe_float(row.get("run_us"))),
            (_esc(_fmt_us(row.get("ready_us"))), _safe_float(row.get("ready_us"))),
            (_esc(_fmt_us(row.get("blocked_us"))), _safe_float(row.get("blocked_us"))),
            (_fmt_int(row.get("run_slices")), _safe_int(row.get("run_slices"))),
            (_esc(_fmt_latency(row.get("max_slice_us"))),
             _safe_float(row.get("max_slice_us"), -1.0)),
            (_fmt_int(row.get("switches")), _safe_int(row.get("switches"))),
            (_esc(_fmt_latency(lat.get("mean_us"))),
             _safe_float(lat.get("mean_us"), -1.0)),
            (_esc(_fmt_latency(lat.get("p95_us"))),
             _safe_float(lat.get("p95_us"), -1.0)),
            (_esc(_fmt_latency(lat.get("max_us"))),
             _safe_float(lat.get("max_us"), -1.0)),
        ]
        tds = "".join(
            '<td class="num" data-value="%s">%s</td>' % (_esc(value), text)
            for text, value in cells
        )
        # First column is a label, not numeric.
        tds = tds.replace('<td class="num" data-value=', '<td data-value=', 1)
        body_parts.append("<tr>%s</tr>" % tds)
    return (
        '<div class="panel"><h2>Per-thread statistics</h2>'
        '<p class="note">Click a column header to sort. Times are shown in '
        "&micro;s / ms / s as appropriate.</p>"
        '<div class="table-scroll"><table class="stats sortable">'
        "<thead><tr>%s</tr></thead><tbody>%s</tbody></table></div></div>"
        % (head_html, "".join(body_parts))
    )


def _render_interrupt_table(data):
    stats = data.get("stats") or {}
    rows = stats.get("interrupts") or []
    head = (
        "<tr>"
        '<th data-sort="irq" data-type="num">IRQ<span class="arrow"></span></th>'
        '<th data-sort="count" data-type="num">Count<span class="arrow"></span></th>'
        '<th data-sort="total" data-type="num">Total<span class="arrow"></span></th>'
        '<th data-sort="mean" data-type="num">Mean<span class="arrow"></span></th>'
        '<th data-sort="max" data-type="num">Max<span class="arrow"></span></th>'
        "</tr>"
    )
    if not rows:
        body = (
            '<tr><td colspan="5" style="text-align:left">'
            "No interrupts recorded.</td></tr>"
        )
    else:
        parts = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            irq = row.get("irq")
            irq_text = "n/a" if irq is None else _esc(irq)
            irq_val = -1 if irq is None else _safe_int(irq)
            parts.append(
                "<tr>"
                '<td data-value="%s">%s</td>'
                '<td class="num" data-value="%s">%s</td>'
                '<td class="num" data-value="%s">%s</td>'
                '<td class="num" data-value="%s">%s</td>'
                '<td class="num" data-value="%s">%s</td>'
                "</tr>"
                % (
                    irq_val,
                    irq_text,
                    _safe_int(row.get("count")),
                    _fmt_int(row.get("count")),
                    _safe_float(row.get("total_us")),
                    _esc(_fmt_us(row.get("total_us"))),
                    _safe_float(row.get("mean_us"), -1.0),
                    _esc(_fmt_latency(row.get("mean_us"))),
                    _safe_float(row.get("max_us"), -1.0),
                    _esc(_fmt_latency(row.get("max_us"))),
                )
            )
        body = "".join(parts) if parts else (
            '<tr><td colspan="5" style="text-align:left">'
            "No interrupts recorded.</td></tr>"
        )
    return (
        '<div class="panel"><h2>Interrupts by IRQ</h2>'
        '<div class="table-scroll"><table class="stats sortable">'
        "<thead>%s</thead><tbody>%s</tbody></table></div></div>" % (head, body)
    )


def _render_histogram_panel():
    return (
        '<div class="panel"><h2>Scheduling latency histogram</h2>'
        '<p class="note">Distribution of per-thread mean scheduling '
        "latency (one bar per bin, 8 bins).</p>"
        '<div class="hist-wrap"><canvas id="histogram" width="600" height="180">'
        "</canvas></div>"
        '<p class="empty-msg" id="hist-empty" style="display:none">'
        "No latency data available.</p></div>"
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def render_report(data, title="QNX Trace Timeline"):
    """Render ``data`` (parser JSON schema) as a standalone HTML document.

    Args:
        data: dict following the qnx-trace-viz JSON schema. Missing
            sections are tolerated and render as empty states.
        title: page / report title shown in the header and ``<title>``.

    Returns:
        A single self-contained HTML string (inline CSS + JS, no
        external resources).
    """
    if not isinstance(data, dict):
        data = {}
    if not title:
        title = "QNX Trace Timeline"

    embedded_json = _json_for_script(data)
    header = _render_header(data, title)
    cards = _render_summary_cards(data)
    thread_table = _render_thread_table(data)
    irq_table = _render_interrupt_table(data)
    histogram = _render_histogram_panel()

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>%s</title>\n"
        "<style>\n%s\n</style>\n"
        "</head>\n"
        "<body>\n"
        '<div class="wrap">\n'
        "%s\n"
        "%s\n"
        '<div class="toolbar" role="toolbar" aria-label="Timeline controls">'
        '<span class="group-label">Timeline</span>'
        '<button type="button" id="zoom-in">Zoom In</button>'
        '<button type="button" id="zoom-out">Zoom Out</button>'
        '<button type="button" id="zoom-reset">Reset View</button>'
        '<button type="button" id="zoom-fit">Fit</button>'
        '<span class="spacer"></span>'
        '<span class="hint">Scroll to zoom &middot; drag to pan &middot; '
        "hover for details &middot; click a segment to pin it</span>"
        "</div>\n"
        '<div class="layout">\n'
        '<aside class="sidebar">\n'
        '<div class="panel"><h2>Filters</h2>'
        '<input type="search" id="filter-search" placeholder="Filter lanes by label&hellip;" aria-label="Filter lanes by label">'
        '<label class="filter-opt"><input type="checkbox" id="filter-running-only"> '
        "Only show threads that ran</label>"
        '<h3>Threads</h3>'
        '<div class="filter-list" id="filter-list"></div>'
        '<p class="note" id="filter-count"></p>'
        "</div>\n"
        '<div class="panel" id="detail-panel"><h2>Segment detail</h2>'
        '<p class="empty">Click a segment in the timeline to pin its details here.</p>'
        "</div>\n"
        "</aside>\n"
        '<main class="main">\n'
        '<div class="panel timeline-panel"><h2>Timeline</h2>'
        '<div class="timeline-scroll"><canvas id="timeline"></canvas></div>'
        '<div class="legend">'
        '<span class="key"><span class="box" style="background:#2fbf71"></span>Running</span>'
        '<span class="key"><span class="box" style="background:#f5b301"></span>Ready</span>'
        '<span class="key"><span class="box" style="background:#7d8aa5"></span>Blocked</span>'
        '<span class="key"><span class="box" style="background:#e5484d"></span>Interrupt</span>'
        "</div></div>\n"
        "%s\n"
        "%s\n"
        "%s\n"
        "</main>\n"
        "</div>\n"
        '<footer class="foot">Generated by qnx-trace-viz &middot; '
        "standalone offline report &middot; no external resources</footer>\n"
        "</div>\n"
        '<div id="tooltip" role="tooltip"></div>\n'
        "<script>\n"
        "window.TRACE_DATA = %s;\n"
        "%s\n"
        "</script>\n"
        "</body>\n"
        "</html>\n"
        % (
            _esc(title),
            _CSS,
            header,
            cards,
            thread_table,
            irq_table,
            histogram,
            embedded_json,
            _JS,
        )
    )
