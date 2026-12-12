# Capturing and Reading Your First Kernel Trace on QNX 8.0 (QEMU)

A hands-on tutorial for developers who have never touched QNX. By the end you will have booted QNX 8.0 in QEMU, captured a real kernel trace with `tracelogger`, and turned it into an interactive timeline with **qnx-trace-viz**.

**You need:** a Linux host (Ubuntu 22.04/24.04 x86_64, or WSL2 + Ubuntu 24.04), ~10 GB free disk, and a myQNX account (free, created in step 1). No QNX hardware required — everything runs in QEMU.

**Time:** roughly 1–2 hours, most of it downloading and installing the SDP.

---

## 1. Get a free QNX 8.0 license (QNX Everywhere)

1. Go to <https://qnx.com/getqnx> and create a **myQNX account** (or sign in if you already have one).
2. Request the free **QNX Everywhere** license — the non-commercial license for the QNX 8.0 SDP. Follow the prompts to accept the license terms.
3. Deploy/activate the license in your myQNX dashboard, as instructed on the page. You need an active license before the QNX Software Center will let you download the SDP.

Background: <https://qnx.software/en/developers/get-started/qnx-everywhere>

> If the portal says your license is not active yet, wait a few minutes and refresh — see Troubleshooting below.

## 2. Install QNX SDP 8.0 and the QEMU target image

1. Download the **QNX Software Center** from your myQNX account and install it on your host.
2. In the Software Center, sign in with your myQNX account and install **QNX SDP 8.0** (about 6.4 GB download).
3. In the same Software Center, install the **Quick Start Target Image (QSTI) for QEMU** package, which contains a ready-to-boot QNX Developer Desktop image for QEMU.

> Package name from the QNX documentation: `com.qnx.qnx800.quickstart.qemu` — verify in Software Center; the exact listing name may differ slightly between Software Center versions.

4. Note the install directory (by default under `~/qnx800/` on Linux) and where the QSTI image files landed — you will need the image path in step 3.

## 3. Boot QNX 8.0 in QEMU

1. Start QEMU with the QSTI image. The exact command depends on the image layout the installer created; the Software Center / QSTI documentation ships a launch script or a sample `qemu-system-x86_64` command line — use that, pointing it at the QEMU image file from step 2.

   Illustrative example (adapt paths and options to the launch script you received):

   ```bash
   qemu-system-x86_64 -m 2048 -smp 2 -drive file=$HOME/qnx800/qsti-qemu.qcow2,format=qcow2 -net user -net nic
   ```

   *(Illustrative — use the launch command provided with your QSTI package.)*

2. Wait for the QNX Developer Desktop to come up and log in (default credentials are given in the QSTI documentation).
3. Verify the system is alive:

   ```bash
   # uname -a
   ```

   Expected output (illustrative):

   ```
   QNX localhost 8.0.0 2025/xx/xx-10:00:00EDT x86_64
   ```

   ```bash
   # pidin
   ```

   Expected output (illustrative — a process list headed by `procnto`):

   ```
        pid tid name               prio STATE       Blocked
          1   1 procnto             0f READY
          1   2 procnto            10r RUNNING
          2   1 slogger2           10r RECEIVE     1
   ```

   If you see `procnto` at pid 1 and a process list, QNX is running.

## 4. Run your first program (optional)

Compile and run a C "hello world" with `qcc`, the QNX compiler driver, from a terminal on the target:

```bash
# cat > hello.c <<'EOF'
#include <stdio.h>
int main(void) { printf("Hello from QNX 8.0!\n"); return 0; }
EOF
# qcc -o hello hello.c
# ./hello
```

Expected output:

```
Hello from QNX 8.0!
```

This step is optional, but it proves the toolchain works — and the program gives you a real process to spot in the trace later.

## 5. Capture a kernel trace

The instrumented kernel (`procnto-instr`) already emits the events; you only need to record them.

1. Start `tracelogger` to record into a file. Important flags:

   | Flag | Meaning |
   | --- | --- |
   | `-f <file>` | Write the binary trace to `<file>` instead of the default buffer. |
   | `-n <count>` | Number of trace buffers to use (more buffers = longer capture before overwrite). |
   | `-d <seconds>` | Stop automatically after `<seconds>` (capture a fixed duration). |

   ```bash
   # tracelogger -f /tmp/trace.kev -d 10
   ```

   This records 10 seconds of kernel events. While it runs, exercise the system — run `./hello` a few times, move windows, start a program — so the trace has something in it.

2. Convert the binary log to text with `traceprinter`:

   ```bash
   # traceprinter -f /tmp/trace.kev -o trace.txt
   ```

   (`traceprinter` with no `-f` reads `/dev/shmem/tracebuffer.kev` by default.)

3. Check the output is non-empty and looks like trace events:

   ```bash
   # head -5 trace.txt
   ```

   Expected output (illustrative):

   ```
   TRACE_CYCLES_PER_SEC:: 2500000000
   t:0x0000000123abcd CPU:00 THREAD  :THRUNNING     pid:1 tid:1
   t:0x0000000123abce CPU:00 THREAD  :THREADY       pid:42 tid:3
   ```

## 6. Copy the trace to your host

Pick one of these; either works:

- **scp** (if the QEMU guest has networking and an SSH server running):

  ```bash
  scp root@<guest-ip>:/tmp/trace.txt ./trace.txt
  ```

- **Shared folder** — configure a QEMU shared folder / virtfs mount (or the file-sharing method documented with your QSTI image), copy `trace.txt` into it from the guest, and read it from the host path.

Verify on the host:

```bash
wc -l trace.txt && head -3 trace.txt
```

## 7. Visualize the trace with qnx-trace-viz

On the host, from the `qnx-trace-viz` directory:

```bash
python -m qnx_trace_viz trace.txt -o report.html
```

Expected output (illustrative — a statistics summary printed to the terminal):

```
Threads: 12   CPUs: 2   Trace duration: 10.000 s
CPU 0 utilization: 23.4%   CPU 1 utilization: 8.1%
Worst scheduling latency (p95): pid 42 tid 3 — 412 µs
```

Then open `report.html` in a browser. It is a single self-contained file — no server needed.

### How to read the result

- **RUNNING / READY / BLOCKED segments:** each horizontal bar is one thread. Green-ish RUNNING means it was executing; READY means it was runnable but waiting for a CPU (a long READY stretch is a scheduling delay); BLOCKED means it was waiting on a message, mutex, or timer (normal for most threads most of the time).
- **Finding bad scheduling latency:** sort the statistics table by p95 or max scheduling latency. A thread with a low p50 but a high p95/max is usually fine on average but occasionally starved — look at *when* those long READY segments happen and what else was RUNNING on that CPU at the same moment.
- **Interrupt spans:** thin markers over the thread that was interrupted, from `INT_ENTR` to `INT_EXIT`. A handler that appears constantly, or one span that is far longer than the rest, is worth investigating; the per-interrupt table gives count, total, and max duration.

## 8. Troubleshooting

| Symptom | Likely cause / fix |
| --- | --- |
| License not active in Software Center | The QNX Everywhere license was requested but not deployed/accepted yet. Re-check the myQNX dashboard, complete the accept + deploy steps from step 1, then restart the Software Center. |
| QEMU does not boot / black screen | Wrong image path or missing QEMU options — use the launch script/command supplied with the QSTI package rather than hand-writing one. Also check host virtualization is enabled (`kvm-ok` on Ubuntu; enable VT-x/AMD-V in BIOS if needed). |
| Trace file is empty / `trace.txt` has only a header | `tracelogger` captured nothing — usually it was stopped before any events, or the buffer was drained before you converted. Re-run with an explicit duration (`-d 10`) while doing something on the target, and convert promptly. |
| `traceprinter` errors / cannot open the `.kev` file | Wrong path, or the file is still being written. Stop `tracelogger` first (or wait for `-d` to expire), then run `traceprinter -f /tmp/trace.kev -o trace.txt` with the exact path. |
| Timestamps look wrong / times don't add up | The host and guest clocks disagree, or the cycles-per-second rate is missing. Check that the trace has a `TRACE_CYCLES_PER_SEC` header line; if not, pass the rate explicitly: `python -m qnx_trace_viz trace.txt -o report.html --cycles-per-sec 2500000000`. |
| `qnx-trace-viz` reports "unknown event" warnings | Your trace contains event classes this version doesn't use. The known events are still visualized; note the warning and report it as an issue if it affects your trace. |

## What to try next

- **Trace your own application** — run it under `tracelogger` and look at its threads: where does it block, and what wakes it?
- **Compare `SCHED_FIFO` vs `SCHED_RR`** — run the same workload under each policy, capture a trace of each, and compare p95 scheduling latency in the two reports.
- **Measure jitter** — for a periodic thread, look at the spread (standard deviation and max) of its scheduling latency across many periods; that spread is your jitter.

---

*qnx-trace-viz was built for the QNX Global Hackathon 2026 (Developer Tooling & Host Tools): <https://qnx.devpost.com/> — rules: <https://qnx.devpost.com/rules>.*
