# Hardware audit — Mohith's Brief (Phase 0)

Detected on **2026-12-11 17:03 UTC** directly from the machine that runs LexBrief.
Nothing here is assumed; every number came from a read-only query. Items that still
need a real test are marked **UNVERIFIED**.

## 1. Machine

| Item | Detected value |
| --- | --- |
| Model | Dell Inc. **Latitude 5280** |
| OS | Windows 11 Pro, build 22631 |
| CPU | Intel Core **i5-7300U** @ 2.60 GHz |
| Cores / threads | **2 physical cores, 4 logical processors** |
| RAM installed | 8,465,231,872 bytes = **7.88 GiB** |
| RAM free at audit | 3,578,028 KB = **3.41 GiB** |
| GPU | Intel **HD Graphics 620** (driver 31.0.101.2130), 1 GB reported AdapterRAM |
| Dedicated VRAM | **None.** The 1 GB figure is the shared aperture, not video memory |
| CUDA / NVIDIA | **Not present** |
| Disk C: | 237.5 GiB total, **167.3 GiB free** |
| Time zone | India Standard Time, UTC+05:30 |

> The README and the original TODO say *Latitude 5520*. The actual machine is a
> **Latitude 5280**. Same 8 GB budget, weaker CPU generation, so every timing
> figure measured on this box is the only one worth trusting.

### What this means for the brief's requirements

- **iGPU only, 2 cores.** Anything that assumes a discrete GPU is out. Local
  diffusion image generation and local video generation are effectively off the
  table — the platform brief already says this, and the hardware agrees.
- **Intel Quick Sync** is present on the HD 620 (Kaby Lake) and can make FFmpeg
  H.264 assembly much cheaper than x264 on 2 cores. **UNVERIFIED** — needs one
  real `ffmpeg -encoders | grep qsv` plus a test render after FFmpeg is installed.
- **167 GB free** is ample: model weights, generated media, project folders and
  backups all fit locally without cloud storage.
- **3.4 GiB free with the browser and this session running** is the real budget.
  `deepseek-r1:latest` is 5.2 GB on disk and needs roughly 5.6 GB resident, so it
  only loads after everything else is unloaded — which is exactly why the existing
  RAM gate exists.

## 2. Software environment

| Component | State |
| --- | --- |
| Python | 3.11 at `%LOCALAPPDATA%\Programs\Python\Python311`, plus `C:\LexBrief\.venv` |
| Ollama | **0.40.18** installed; API on `127.0.0.1:11434` |
| Downloaded models | **`deepseek-r1:latest` only** (6995872bfe4c, 5.2 GB, ~4.9 GB on disk) |
| LexBrief deps | `requests`, `pydantic`, `beautifulsoup4`, `lxml`, `feedparser`, `Flask`, `playwright` + `pytest` (pinned) |
| FFmpeg / ffprobe | **NOT INSTALLED** — blocks all local video rendering until added |
| whisper.cpp | Not installed |
| Piper TTS | Not installed |
| Shotcut | Not installed |
| Node.js | Not installed (not needed) |
| Git | Available (`C:\LexBrief` is **not** a git repository) |
| Playwright Chromium | Installed for the Instagram image workflow |

## 3. Reliability problems found while auditing

These are live defects on this machine, not hypothetical risks. Each one needs a
decision in the implementation plan, and the first three affect the system you
already run.

**3.1 The clock is not being synchronised.** `w32tm /query /status` returns
*The service has not been started (0x80070426)* — the Windows Time service is
stopped. Historical run rows are stamped up to **30 days behind** real time
(early rows at 2026-11-11 and 2026-11-24 while the OS now reads 2026-12-11).
Consequences: **TOTP login codes cannot validate while the clock is off** (RFC
6238 accepts ±1 step of 30 seconds, so a clock skewed by days rejects every
code), run history and retention windows are misleading, and scheduled-task timing
is unreliable. Fix: start and configure the `W32Time` service (owner approval —
it changes a system service).

**3.2 Most scheduled runs die before finishing.** `runs` holds 103
`run-journalist` rows, of which **78 are permanently `running`** with an empty
`finished_at`, no stats and **no report file on disk** (only 26 reports exist,
and `journalist.log` has exactly 26 completion lines). The last completed run in
the log is 2026-11-21. `Get-ScheduledTaskInfo` reports **LastTaskResult
3221225786 = 0xC000013A (STATUS_CONTROL_C_EXIT)** — the process is being killed,
not failing on its own. The task is configured correctly (`ExecutionTimeLimit=PT0S`,
`MultipleInstances=IgnoreNew`, `StopIfGoingOnBatteries=False`,
`DisallowStartIfOnBatteries=False`, 2-hour repetition) but **`WakeToRun=False`**,
and the action is `cmd.exe /c scripts\run_journalist.cmd`, i.e. a console process
that dies on sleep, logoff or shutdown. A run takes 19–52 minutes, so it is very
likely to be caught by sleep or a session change.

**3.3 Orphaned locks survive because PID liveness is the only test.**
`data/logs/journalist/journalist.lock` claims PID **19328** — which is alive, but
it is *this Qoder session*, not a LexBrief process. `data/logs/ai/generate.lock`
claims PID 16172, which is gone. The stale-lock reclaim checks only whether the
recorded PID still exists, so PID reuse can make an abandoned lock look held
**indefinitely** and silently stop the pipeline. Fix: bind the lock to the process
identity (start time and executable path, or a Windows process handle), not the
PID alone, and reconcile abandoned `running` rows on the next start.

**3.4 Disk churn from raw backups.** `data/raw_backups` is **312 MB** against a
30 MB database and 14 MB of live raw corpus — the pre-merge copies are the largest
thing in the tree. Retention should be capped in count and age.

**3.5 Backups are on the same disk.** `data/backups` is 29 MB of SQLite copies in
the same folder tree as the live database, so they do not survive disk loss.

**3.6 Re-measured on 2026-12-12, and two of §4's planning lines are now out of date.** The benchmark in
[`MODEL_BENCHMARK_PLAN.md` §1](MODEL_BENCHMARK_PLAN.md) ran here —
`docs/benchmarks/bench_Latitude_20261212T171811Z.json` and `…T172638Z.json` — with the box idle, and WMI
re-confirmed §1's machine (`Latitude 5280`, i5-7300U, 2 cores / 4 threads, 8,465,231,872 bytes).

- **§4's model-ceiling line is wrong in the pessimistic direction.** A 5.64 GB `deepseek-r1:latest` does load and
  does complete calls on this machine: its `llama-server.exe` working set is **4.35 GB** (4,557,548 K) and it leaves
  **0.2–0.5 MB** available at the
  worst sample, in all three contexts. So "~2.5–3.0 GB resident" was never the ceiling — the ceiling is that
  *anything* fits only by using the whole box, which is why `OLLAMA_KEEP_ALIVE` expiring is the moment the machine
  breathes again (4,851 MB free at 17:06:30Z, from 353 MB four and a half minutes earlier). A candidate model's RAM column in
  `MODEL_BENCHMARK_PLAN.md` §2 should be read as "does it leave margin", not "does it fit under 3 GB".
- **Usable free RAM at rest is ~4.85 GB**, not 3.4 GB: the 3.41 GiB in §1 was measured with the browser and this
  session running, and the 4,851 MB figure is with the model unloaded and nothing else open.
- **`powercfg /a` answers S3, not Modern Standby** — Standby (S3), Hibernate, Hybrid Sleep and Fast Startup are
  available; S0 Low Power Idle is refused by the firmware. Better for a long run (no throttled half-awake state),
  harsher for the lid (S3 suspends a pass mid-token rather than slowing it). See RUNBOOK §4.
- Still unverified: Quick Sync (`ffmpeg -encoders`, then a test render — FFmpeg is not installed), and every model
  in §2 except `deepseek-r1:latest`, because no weights have been downloaded and this project does not download
  them without the owner.

## 4. Capacity budget used for planning

Derived from section 1 as a plan, and re-measured against the benchmark in
[`MODEL_BENCHMARK_PLAN.md`](MODEL_BENCHMARK_PLAN.md) on 2026-12-12 — see 3.6 above for what moved:

| Budget | Value |
| --- | --- |
| Usable free RAM for one model, cold load | **≈ 3.4 GiB with the browser open**, ~4.85 GiB idle — superseded by 3.6 |
| Practical quantised model ceiling | ~2.5–3.0 GB resident (roughly a 3–4 B Q4 model) — **falsified: 4.5 GB runs, see 3.6** |
| `deepseek-r1:latest` | 5.2 GB — already exceeds today's free RAM, runs only when the box is otherwise idle |
| CPU parallelism for one job | 4 threads, and `OLLAMA_NUM_PARALLEL` must stay at 1 |
| Local render capacity | FFmpeg + Quick Sync once installed; x264 on 2 cores is slow, so previews must be low-res |
| Storage for generated media | Comfortable: 167 GB free |

**Conclusion.** The brief's "local LLM + free cloud image/video + local rendering"
architecture is the right shape for this hardware. The two things it currently
cannot do are (a) run any diffusion model locally and (b) render video without
installing FFmpeg. Everything else in section 3 is fixable on this machine, and
3.1–3.3 should be fixed *before* adding new capability, because they silently break
login, the schedule and the pipeline today.
