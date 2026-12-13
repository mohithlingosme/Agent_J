# Model benchmark plan — choosing local models for Mohith's Brief (Phase 0)

All ordinary language-model inference stays local through Ollama on
`127.0.0.1:11434`. This plan says how a model earns a place in the pipeline, using
the harness that already exists rather than a new one.

## 1. Measured baseline on this exact machine

Taken from a real completed run (`data/reports/pipeline/20261108T053024532769Z-briefs.json`),
`deepseek-r1:latest`, Dell Latitude 5280, 4 threads:

| Stage | Prompt tokens | Generated | tok/s | Load | Total | Wall |
| --- | --- | --- | --- | --- | --- | --- |
| `extract-v3` | 1,300 | 684 | **1.77** | 43.6 s | 558.7 s | 560.8 s |
| `brief-v3` | 1,189 | 690 | **1.67** | 0.04 s (resident) | 425.7 s | 428.0 s |

RAM during that run: available **3,081 MB → 225 MB** (`used_percent` 61 → 97). One
brief = 2 calls ≈ **24 minutes of wall time**, and it used essentially all the memory
on the box.

### Measured on this machine, which is the machine §1 was measured on (2026-12-12)

For months these two tables were read as coming from different laptops. They do not.
`Get-CimInstance Win32_ComputerSystem` answers **Dell Inc. Latitude 5280**, `Win32_Processor` an
**i5-7300U @ 2.60 GHz, 2 cores / 4 logical**, and `TotalPhysicalMemory` 8,465,231,872 bytes — the exact box
§1's November run was taken on, and the exact box [HARDWARE_AUDIT.md §1](HARDWARE_AUDIT.md) corrected the
README about on 2026-12-11 ("*The README and the original TODO say Latitude 5520. The actual machine is a
Latitude 5280*"). `platform.processor()` prints `Intel64 Family 6 Model 142 Stepping 9`, which is Kaby Lake-U,
so the bench artifact's own host block agrees with WMI. The *5520* was the platform brief's assumption about
the production target, and it had leaked into this file as though it were an observation.

Ollama 0.40.18, one model installed. Its three completed calls are `agent_runs` / `provider_calls` 45, 46 and
47, and note that `record_call` writes the row when the outcome exists — `requested_at` is a completion stamp,
so the whole call (load, prefill, generation, all of it) is inside `duration_seconds`:

| Stage | Prompt tokens | Generated | Seconds | tok/s, whole call | Load |
| --- | --- | --- | --- | --- | --- |
| `extract-v3` | 998 | 752 | 682.87 | **1.10** | not separable |
| `brief-v3` | 1,111 | 470 | 493.41 | **0.95** | resident — started 1 s after the extraction finished |
| `extract-v3` | 998 | 721 | 707.229 | **1.02** | not separable |

Then the harness ran, on this laptop, idle, between two scheduled passes:
`scripts\bench_deepseek.cmd --contexts 2048,4096` →
[`bench_Latitude_20261212T171811Z.json`](benchmarks/bench_Latitude_20261212T171811Z.json), and
`--contexts 8192` → [`bench_Latitude_20261212T172638Z.json`](benchmarks/bench_Latitude_20261212T172638Z.json)
four minutes later, both timed inside the window between the 16:34:56Z pass that died and the 17:52:52Z one.
Phases come from Ollama's own timing fields rather than inferred:

| `num_ctx` | Load | Prefill (365 tok) | Generation (256 tok) | tok/s | Wall | Worst free RAM |
| --- | --- | --- | --- | --- | --- | --- |
| 2048 | 47.471 s | 44.261 s | 154.225 s | **1.66** | 248.78 s | **0.5 MB** (99% used) |
| 4096 | 42.911 s | 42.970 s | 136.674 s | **1.873** | 225.042 s | **0.2 MB** (100% used) |
| 8192 | 37.544 s | 41.666 s | 140.244 s | **1.825** | 222.764 s | **0.4 MB** (99% used) |

**§1's numbers transfer exactly, and the ledger's transfer when read the same way.** November's 43.6 s cold load
is now 47.5, 42.9 and 37.5 s, and its 1.77 tok/s is 1.66, 1.873 and 1.825 — on the *same laptop*, four threads,
same model, one month apart, which is about as clean a reproduction as a 2-core machine allows. The 0.95–1.10
above is not a slower machine: it is the same machine measured across a whole
call, where the benchmark column is generation only. Applying this file's own measured phases to the
ledger rows — a 47 s load, prefill at ~8.3 tok/s — leaves 1.31, 1.46 and 1.34 tok/s of generation for
calls 46, 45 and 47. Production is not slower than the benchmark; it is the same, with ~180 s of load and
prefill inside every number that gets quoted as a rate.

Three consequences, all of which change how this plan is used:

1. **Prefill is half the cost of a real call and it scales with the prompt.** 365 tokens cost 44 s at
   8.3 tok/s — five times slower per token than generation. A 1,111-token brief prompt is ~135 s of
   prefill before any prose exists. Nothing in this plan has treated prompt size as a *time* budget
   before; at 2 calls per story it is worth ~4 minutes of the ~20.
2. **There is no memory headroom, and this file's own harness says so.** All three cases bottomed out at
   0.2–0.5 MB available, and every report's recommendation is `safe: false`: *"no context kept free RAM
   above the floor; do not schedule AI until memory is freed or the target is upgraded."* The floor is
   `LEXBRIEF_MIN_FREE_RAM_MB = 1500`, checked at the start of a call; the model needs ~4.5–5.6 GB and the
   box never rests above ~4.85 GB free. So the gate cannot predict the trough, and `skipped_low_ram` is
   this box behaving normally rather than a fault to tune away.
3. **`num_ctx` is not the lever this plan assumed it was.** 8192 loaded in 37.5 s against 4096's 42.9 and
   generated at 1.825 against 1.873 — indistinguishable, with the same zero RAM margin. At a 365-token
   prompt the cache is allocated, not filled, so a larger ceiling costs nothing while the prompt stays
   short. Nothing in §3's "must fit in RAM" test should be read as "turn `num_ctx` down to make it fit":
   only fewer prompt tokens and a smaller model change what this box can hold.

What that means for the ceiling in the table below: **≤ 1 brief/day stays the honest reading**, now for a
measured reason (19.6 minutes of model per brief at the whole-call rates, on a box that runs out of RAM
while doing it) rather than because the inherited figures could not be trusted. All three of
`bench.DEFAULT_CONTEXTS` (`2048,4096,8192`) have been run here; what remains unmeasured is every *other*
model, because only `deepseek-r1:latest` is installed and this plan does not download weights without
the owner.

### What that number dictates

| Cost of one model call at ~600–700 tokens | Value |
| --- | --- |
| Typical call duration | **7–10 minutes** |
| Existing pipeline per story (extract + brief) | ~24 min |
| 6-stage agent pipeline (research, verify, write, SEO, creative, script) | **45–90 min per story** |
| Realistic daily ceiling on this laptop | **2 briefs/day** today, which matches the 34 briefs in 6 weeks |

This is the single most important constraint in the whole project. §7 of the platform
brief is already right that 79 agents must not be 79 processes; the arithmetic adds
that they must not be 79 *calls* either. Two consequences drive the plan:

1. **Deterministic code must do as much as possible.** Clustering, dedup, slugs,
   meta tags, word budgets, broken links, alt-text presence, chart rendering, licence
   checks — none of these need a model, and `evaluation.py` already proves the
   deterministic-check approach works.
2. **A faster model is worth more than a cleverer one for routine stages.** At 1.7
   tok/s, model choice is the only lever that multiplies throughput.

## 2. Candidates

Weights below are the sizes Ollama reports for the default quantisation; they are
**not yet verified on this machine** because no model has been downloaded (§3 of the
brief: do not download large models automatically). Treat the RAM column as
"must be confirmed by `ollama list` plus a live `/api/ps` read".

| Candidate | Approx. download | Approx. resident | Licence | Role to test |
| --- | --- | --- | --- | --- |
| `qwen3:0.6b` | ~0.5 GB | ~0.9 GB | Apache-2.0 | classification, tagging, JSON shaping, drafts |
| `qwen3:1.7b` | ~1.4 GB | ~2.0 GB | Apache-2.0 | summarisation, headlines, SEO metadata |
| `qwen3:4b` | ~2.6 GB | ~3.4 GB | Apache-2.0 | long-form writing — **only if the RAM gate allows** |
| `deepseek-r1:1.5b` | ~1.8 GB | ~2.6 GB | Apache-2.0 | reasoning-lite alternative to the 8B line |
| `deepseek-r1:latest` (installed) | 5.2 GB | ~5.6 GB | MIT | current brief writer; keep only if it wins |
| `gemma3:4b`, `phi4-mini:3.8b`, `llama3.2:3b` | 2.2–3.1 GB | 3–4 GB | Gemma / MIT / llama3.2 | cross-checks if Qwen underperforms |

With **3.4 GB free right now**, `qwen3:4b` and `gemma3:4b` are marginal and
`deepseek-r1` only fits when the laptop is otherwise idle. That is a fact about this
session's memory pressure, not a permanent ceiling — the benchmark must be run twice:
once as-is, once with the browser and this Qoder session closed.

**Both of those instructions have now been carried out, and the table needs reading again in light of
[HARDWARE_AUDIT.md 3.6](HARDWARE_AUDIT.md).** The box idles at ~4.85 GB free with the model unloaded, and
`deepseek-r1:latest` takes a **4.35 GB working set** (`llama-server.exe`, 4,557,548 K), not 5.6 — 5.64 GB is what
Ollama reports as the model's size, and the two figures measure different things. Why they differ (weights mapped
rather than committed, so the OS can evict them) is an inference and has not been tested here; what is measured is
that it runs and leaves 0.2–0.5 MB free while doing it. So the
resident column above predicts nothing on its own, and the pass/fail question for `qwen3:4b` or `phi4-mini` is not
"does it fit under 3.4 GB" but "**does it leave enough RAM that a token can be written without the box stalling**".
The benchmark's own `safe: false` verdict on all three `deepseek-r1` contexts is the standard a candidate has to
beat, and it is beatable: 0.9 GB and 2.0 GB candidates should clear the 1,500 MB floor with room, which is the whole
argument for routing routine stages away from the 8B model.

## 3. Benchmark protocol

Extends `lexbrief/bench.py` (`run_case`, `MemoryMonitor`, `recommend`,
`unload_model`) and `scripts\bench_deepseek.cmd`, which already do contexts, RAM
flooring, and unloading between cases. Changes needed: `--model` instead of a hard-coded
model, and `--task-suite` to select which prompts to run.

Execution rules, non-negotiable:

1. One model, one call, at a time; `unload_model()` between models so weights do not
   stack.
2. Take `data/logs/ai/generate.lock` for the whole benchmark — it can never overlap a
   scheduled journalist run or an evaluation.
3. `MemoryMonitor` samples before and during; any case that dips below
   `LEXBRIEF_MIN_FREE_RAM_MB` (1,500 MB cold / 256 MB resident) marks that
   configuration unsafe, exactly as `recommend()` already does.
4. `OLLAMA_MAX_CTX=2048` first; only raise it for a model that passes at 2048.
5. Runs unattended overnight with the keep-awake guard
   (`lexbrief/power/keep_awake.py`), because on this CPU the full matrix is many
   hours.
6. **No download without an explicit owner command.** The plan lists the pulls; the
   owner runs them.

## 4. The ten task suites from §4 of the brief

Each suite reuses material already frozen in the repo — `evaluation/golden_set.json`
(10 events, six expected facts each, word budgets, style notes, forbidden claims) and
`evaluation/articles/` — so no new scraping or model-authored ground truth is needed.

| Suite | Input | Output contract | How it is scored |
| --- | --- | --- | --- |
| Research extraction | event articles | existing `extract-v3` JSON | expected-fact coverage + no invented numbers (existing scorer) |
| Article classification | article text | `{"domain": one of 5}` | accuracy over the 2,491 stored articles, rule-tagged sample |
| News summarisation | event material | 2–4 factual sentences | fact coverage, length, hallucinated-entity count |
| Headline generation | brief body | 3 alternatives, 4–16 words | budget compliance + clickbait/style rules |
| Short-form writing | brief | Instagram caption + 5 hashtags | word budget, no emoji, platform fit |
| Long-form writing | dossier | 700–1,200 word article | structure, section presence, grounding ratio |
| SEO metadata | article | slug, title ≤60, description ≤155 | byte budgets, no stuffing, uniqueness vs existing slugs |
| JSON generation | any stage | schema for all 6 stages | **strict-validity rate** and repair-prompt rate |
| Editorial rewriting | draft + feedback | revised draft | preservation of facts, feedback actually applied |
| Content evaluation | brief | score + verdict | agreement with the deterministic scorer and with owner verdicts |

Metrics captured per case, per model: memory, load seconds, prompt/eval tokens,
tok/s, wall time, failure count, and quality score — the set §4 of the brief asks for.

## 5. Selection rule

A model is admitted for a suite only if all of these hold:

- **JSON validity ≥ 95%** without a repair prompt. A model that needs repair costs a
  second 7-minute call, which erases the speed gain.
- **Quality within 5 points** of the current best on the deterministic scorer, and
  **zero forbidden claims** (invented citation, invented number).
- **Cold load + call finishes inside the suite's time budget** at the measured tok/s.
- **RAM floor respected** on a machine running the browser, not an idle one.
- Grounding: every number and quote traceable to the input, or explicitly marked
  `unverified:` — the rule `pipeline.md` already documents.

Expected outcome, to be confirmed rather than assumed: **small Qwen models for the
seven routine suites** (classification, metadata, headlines, captions, JSON shaping,
summaries), and the current large reasoning model only where synthesis genuinely
needs it — possibly nowhere, if a 4B model scores within 5 points at 5× the speed.
A per-suite routing table then lives in the model registry, still behind the same
single lock.

## 6. Deliverables

- `docs/benchmarks/model_matrix_<host>_<stamp>.json` — raw per-case metrics.
- `docs/benchmarks/MODEL_MATRIX.md` — the decision table and the routing map.
- `lexbrief/ai/registry.py` — model name, licence, resident size, per-suite role,
  measured tok/s, and the date each figure was measured.
- `docs/MODEL_GUIDE.md` for §27 of the brief.

**Phase 1 acceptance for this plan:** the harness runs all ten suites against at
least three models unattended, produces the matrix, and the pipeline is switched to
the winning per-suite routing with the full 268-test suite still green.

**Where that stands on 2026-12-12:** the single-model half has now been produced on the machine that
runs this — `docs/benchmarks/bench_Latitude_20261212T171811Z.json`, plus two boot-path reports from
`scripts\startup.cmd bench --json`. The matrix has not, and it cannot be until the owner pulls candidate
weights: §2's RAM column is still "not yet verified on this machine", and the brief forbids downloading
models automatically. One measured fact already bears on it — at 0.2 MB free with `deepseek-r1:latest`
resident, a candidate model earns its place here by *fitting*, not by being cleverer.
