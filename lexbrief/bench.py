"""Phase 0 benchmark: how much context DeepSeek-R1 can take on the target laptop.

The benchmark intentionally talks to Ollama's HTTP API directly instead of importing
the future agent client: it must work before the AI layer exists and must measure the
model, not the wrapper. One case = one prompt at one ``num_ctx``; the model is unloaded
after the case unless ``--keep-loaded`` is given, so every case starts from a cold load.

Run the full benchmark on the 8 GB Latitude, not on a development machine. ``--check``
and ``--dry-run`` are safe on any machine and contact nothing / load nothing.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from lexbrief.config import PROJECT_ROOT, Settings
from lexbrief.power.keep_awake import KeepAwake
from lexbrief.sysinfo import platform_info, system_memory, utc_now

DEFAULT_PROMPT_FILE = Path(__file__).with_name("bench_prompt.txt")
DEFAULT_CONTEXTS = "2048,4096,8192"
DEFAULT_NUM_PREDICT = 256


class MemoryMonitor:
    """Samples system-wide available memory while a model call is in flight."""

    def __init__(self, interval_seconds: float = 0.25) -> None:
        self.interval_seconds = interval_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._samples: list[dict[str, Any]] = []

    def __enter__(self) -> "MemoryMonitor":
        self._sample()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._sample()
        return False

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            self._sample()

    def _sample(self) -> None:
        try:
            memory = system_memory()
        except OSError:
            return
        if memory.get("available_mb") is None:
            return
        with self._lock:
            self._samples.append(memory)

    @property
    def summary(self) -> dict[str, Any]:
        with self._lock:
            samples = list(self._samples)
        if not samples:
            return {
                "samples": 0,
                "start_available_mb": None,
                "min_available_mb": None,
                "max_used_percent": None,
                "end_available_mb": None,
            }
        return {
            "samples": len(samples),
            "start_available_mb": samples[0]["available_mb"],
            "min_available_mb": min(sample["available_mb"] for sample in samples),
            "max_used_percent": max(sample["used_percent"] for sample in samples),
            "end_available_mb": samples[-1]["available_mb"],
        }


def parse_contexts(raw: str) -> list[int]:
    values: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            value = int(part)
        except ValueError as exc:
            raise ValueError(f"context sizes must be integers, got {part!r}") from exc
        if value < 512:
            raise ValueError(f"context size {value} is below the 512-token minimum")
        values.append(value)
    if not values:
        raise ValueError("at least one context size is required")
    return sorted(set(values))


def server_status(base_url: str, model: str, timeout: float = 10.0) -> dict[str, Any]:
    status: dict[str, Any] = {
        "base_url": base_url,
        "model": model,
        "reachable": False,
        "version": None,
        "installed_models": [],
        "model_installed": False,
        "error": None,
    }
    try:
        version_response = requests.get(f"{base_url}/api/version", timeout=timeout)
        if version_response.status_code == 200:
            try:
                status["version"] = version_response.json().get("version")
            except ValueError:
                pass
    except requests.RequestException as exc:
        status["error"] = f"version check failed: {exc}"
        return status

    try:
        tags_response = requests.get(f"{base_url}/api/tags", timeout=timeout)
        tags_response.raise_for_status()
        payload = tags_response.json()
        models = payload.get("models") if isinstance(payload, dict) else None
        installed = []
        for entry in models or []:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("model")
                if isinstance(name, str) and name:
                    installed.append(name)
        status["installed_models"] = installed
        status["model_installed"] = model in installed
        status["reachable"] = True
    except (requests.RequestException, ValueError) as exc:
        status["error"] = f"model list failed: {exc}"
    return status


def unload_model(base_url: str, model: str, timeout: float = 30.0) -> bool:
    """Ask Ollama to release the model. Best effort: the next case must not be blocked."""
    try:
        response = requests.post(
            f"{base_url}/api/generate",
            json={"model": model, "keep_alive": 0},
            timeout=timeout,
        )
        return response.status_code < 400
    except requests.RequestException:
        return False


def _stream_generate(
    *,
    base_url: str,
    model: str,
    prompt: str,
    num_ctx: int,
    num_predict: int,
    temperature: float,
    timeout: float,
    keep_alive: str | int,
) -> dict[str, Any]:
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": True,
        "format": "json",
        "options": {
            "num_ctx": num_ctx,
            "num_predict": num_predict,
            "temperature": temperature,
        },
        "keep_alive": keep_alive,
    }
    started = time.perf_counter()
    content: list[str] = []
    thinking: list[str] = []
    final: dict[str, Any] = {}

    try:
        response = requests.post(
            f"{base_url}/api/generate",
            json=payload,
            stream=True,
            timeout=(10.0, timeout),
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"Ollama request failed: {exc}") from exc

    with response:
        if response.status_code != 200:
            body = response.text[:1000]
            raise RuntimeError(f"Ollama HTTP {response.status_code}: {body}")
        for line in response.iter_lines():
            if not line:
                continue
            try:
                chunk = json.loads(line)
            except ValueError as exc:
                raise RuntimeError(f"Ollama stream returned non-JSON: {exc}") from exc
            if chunk.get("error"):
                raise RuntimeError(str(chunk["error"]))
            delta = chunk.get("response")
            if isinstance(delta, str):
                content.append(delta)
            delta = chunk.get("thinking")
            if isinstance(delta, str):
                thinking.append(delta)
            if chunk.get("done"):
                final = chunk

    if not final:
        raise RuntimeError("Ollama stream ended without a final metrics chunk")

    wall_seconds = time.perf_counter() - started
    eval_count = int(final.get("eval_count") or 0)
    eval_duration_ns = int(final.get("eval_duration") or 0)
    tokens_per_second = (
        eval_count / (eval_duration_ns / 1_000_000_000)
        if eval_count and eval_duration_ns
        else None
    )
    return {
        "load_seconds": round(int(final.get("load_duration") or 0) / 1e9, 3),
        "prompt_eval_seconds": round(
            int(final.get("prompt_eval_duration") or 0) / 1e9, 3
        ),
        "eval_seconds": round(eval_duration_ns / 1e9, 3),
        "total_seconds": round(int(final.get("total_duration") or 0) / 1e9, 3),
        "wall_seconds": round(wall_seconds, 3),
        "prompt_tokens": int(final.get("prompt_eval_count") or 0),
        "generated_tokens": eval_count,
        "tokens_per_second": (
            round(tokens_per_second, 3) if tokens_per_second is not None else None
        ),
        "content_chars": len("".join(content)),
        "thinking_chars": len("".join(thinking)),
        "done_reason": final.get("done_reason"),
    }


def run_case(
    *,
    settings: Settings,
    base_url: str,
    context: int,
    prompt: str,
    num_predict: int,
    temperature: float,
    timeout: float,
    keep_loaded: bool,
    force: bool,
    min_free_ram_mb: int,
) -> dict[str, Any]:
    keep_alive: str | int = settings.ollama_keep_alive if keep_loaded else 0

    if not keep_loaded:
        unload_model(base_url, settings.model)
        time.sleep(0.5)

    memory_before = system_memory()
    available = memory_before.get("available_mb")
    if (
        not force
        and available is not None
        and available < min_free_ram_mb
    ):
        return {
            "num_ctx": context,
            "status": "skipped_low_ram",
            "error": (
                f"only {available} MB free, below the "
                f"{min_free_ram_mb} MB floor; use --force to run anyway"
            ),
            "memory_before": memory_before,
        }

    monitor = MemoryMonitor()
    try:
        with monitor:
            metrics = _stream_generate(
                base_url=base_url,
                model=settings.model,
                prompt=prompt,
                num_ctx=context,
                num_predict=num_predict,
                temperature=temperature,
                timeout=timeout,
                keep_alive=keep_alive,
            )
        return {
            "num_ctx": context,
            "status": "ok",
            "memory_before": memory_before,
            "memory_monitor": monitor.summary,
            "memory_after": system_memory(),
            **metrics,
        }
    except Exception as exc:
        return {
            "num_ctx": context,
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "memory_before": memory_before,
            "memory_monitor": monitor.summary,
            "memory_after": system_memory(),
        }
    finally:
        if not keep_loaded:
            unload_model(base_url, settings.model)


def recommend(cases: list[dict[str, Any]], min_free_ram_mb: int) -> dict[str, Any]:
    successful = [case for case in cases if case.get("status") == "ok"]
    if not successful:
        return {
            "num_ctx": None,
            "safe": False,
            "observed_num_ctx": None,
            "reason": "no benchmark case completed successfully",
        }

    eligible = []
    for case in successful:
        min_available = (case.get("memory_monitor") or {}).get("min_available_mb")
        if min_available is None or min_available >= min_free_ram_mb:
            eligible.append(case)

    pool = eligible or successful
    chosen = max(pool, key=lambda case: case["num_ctx"])
    return {
        "num_ctx": chosen["num_ctx"] if eligible else None,
        "safe": bool(eligible),
        "observed_num_ctx": chosen["num_ctx"],
        "observed_tokens_per_second": chosen.get("tokens_per_second"),
        "observed_min_available_mb": (chosen.get("memory_monitor") or {}).get(
            "min_available_mb"
        ),
        "ram_floor_mb": min_free_ram_mb,
        "reason": (
            "largest context that kept free RAM at or above the floor"
            if eligible
            else (
                "no context kept free RAM above the floor; do not schedule AI "
                "until memory is freed or the target is upgraded"
            )
        ),
    }


def _default_output_path(hostname: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_host = "".join(
        char if char.isalnum() or char in "-_" else "_" for char in hostname
    )
    return PROJECT_ROOT / "docs" / "benchmarks" / f"bench_{safe_host}_{stamp}.json"


def _print_status(status: dict[str, Any]) -> None:
    print(f"Ollama: {status['base_url']}")
    print(f"  reachable:       {status['reachable']}")
    print(f"  version:         {status['version']}")
    print(f"  model:           {status['model']}")
    print(f"  model installed: {status['model_installed']}")
    if status["installed_models"]:
        print(f"  installed:       {', '.join(status['installed_models'])}")
    if status["error"]:
        print(f"  error:           {status['error']}")


def _print_summary(cases: list[dict[str, Any]]) -> None:
    print(
        f"\n{'ctx':>6}  {'status':<16} {'load_s':>7} {'tok/s':>7} "
        f"{'wall_s':>7} {'min_free_MB':>12}"
    )
    for case in cases:
        monitor = case.get("memory_monitor") or {}
        print(
            f"{case['num_ctx']:>6}  {case['status']:<16} "
            f"{case.get('load_seconds', '-'):>7} "
            f"{case.get('tokens_per_second') or '-':>7} "
            f"{case.get('wall_seconds', '-'):>7} "
            f"{monitor.get('min_available_mb', '-'):>12}"
        )
        if case.get("error"):
            print(f"        {case['error']}")


def build_parser() -> argparse.ArgumentParser:
    settings = Settings.from_env()
    parser = argparse.ArgumentParser(
        description="Measure DeepSeek-R1 context, RAM, and latency on this machine.",
    )
    parser.add_argument("--base-url", default=settings.ollama_base_url)
    parser.add_argument("--contexts", default=DEFAULT_CONTEXTS)
    parser.add_argument("--num-predict", type=int, default=DEFAULT_NUM_PREDICT)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--timeout", type=float, default=settings.ollama_timeout_seconds)
    parser.add_argument(
        "--min-free-ram-mb", type=int, default=settings.min_free_ram_mb
    )
    parser.add_argument("--prompt-file", type=Path, default=DEFAULT_PROMPT_FILE)
    parser.add_argument(
        "--out",
        default=None,
        help="Report path, or '-' for stdout. Default: docs/benchmarks/bench_<host>_<time>.json",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Only verify that Ollama is reachable and the model is installed.",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Print the plan without calling the model."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run even when free RAM is below the configured floor.",
    )
    parser.add_argument(
        "--keep-loaded",
        action="store_true",
        help="Do not unload the model between cases (faster, but keeps RAM reserved).",
    )
    parser.add_argument(
        "--no-keep-awake",
        action="store_true",
        help="Do not request that Windows keep the system awake during the run.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()

    if args.num_predict < 1:
        print("--num-predict must be at least 1", file=sys.stderr)
        return 2
    if args.timeout < 10:
        print("--timeout must be at least 10 seconds", file=sys.stderr)
        return 2
    try:
        contexts = parse_contexts(args.contexts)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.check:
        status = server_status(args.base_url, settings.model)
        _print_status(status)
        if not status["reachable"]:
            return 2
        return 0 if status["model_installed"] else 1

    prompt_path = args.prompt_file
    try:
        prompt = prompt_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"cannot read prompt file {prompt_path}: {exc}", file=sys.stderr)
        return 2
    if not prompt.strip():
        print(f"prompt file {prompt_path} is empty", file=sys.stderr)
        return 2

    if args.dry_run:
        print(f"Ollama:       {args.base_url}")
        print(f"model:        {settings.model}")
        print(f"prompt:       {prompt_path} ({len(prompt)} chars, ~{len(prompt) // 4} tokens)")
        print(f"num_predict:  {args.num_predict}")
        print(f"temperature:  {args.temperature}")
        print(f"free RAM:     {system_memory().get('available_mb')} MB")
        for context in contexts:
            print(
                f"  would request num_ctx={context}, "
                f"keep_alive={0 if not args.keep_loaded else settings.ollama_keep_alive}"
            )
        print("No request was sent.")
        return 0

    status = server_status(args.base_url, settings.model)
    _print_status(status)
    if not status["reachable"]:
        return 2
    if not status["model_installed"]:
        print(
            f"\n{settings.model} is not installed. On the target run: "
            f"ollama pull {settings.model}",
            file=sys.stderr,
        )
        return 1

    host = platform_info()
    cases: list[dict[str, Any]] = []
    started_at = utc_now()
    print(
        f"\nRunning {len(contexts)} case(s) on {host['hostname']} "
        f"with {system_memory().get('available_mb')} MB free. "
        "This can take a long time on CPU."
    )

    with contextlib.ExitStack() as stack:
        if not args.no_keep_awake:
            try:
                stack.enter_context(KeepAwake())
                print("Keep-awake: requested (SetThreadExecutionState).")
            except OSError as exc:
                print(f"Keep-awake: unavailable ({exc}); continuing.", file=sys.stderr)

        for context in contexts:
            print(f"\n--- num_ctx={context} ---")
            case = run_case(
                settings=settings,
                base_url=args.base_url,
                context=context,
                prompt=prompt,
                num_predict=args.num_predict,
                temperature=args.temperature,
                timeout=args.timeout,
                keep_loaded=args.keep_loaded,
                force=args.force,
                min_free_ram_mb=args.min_free_ram_mb,
            )
            cases.append(case)
            print(f"  {case['status']}")
            if case.get("error"):
                print(f"  {case['error']}", file=sys.stderr)

    report = {
        "generated_at": utc_now(),
        "started_at": started_at,
        "host": host,
        "ollama": status,
        "settings": {
            "model": settings.model,
            "base_url": args.base_url,
            "num_predict": args.num_predict,
            "temperature": args.temperature,
            "timeout_seconds": args.timeout,
            "min_free_ram_mb": args.min_free_ram_mb,
            "keep_loaded": args.keep_loaded,
            "ram_floor_mb": args.min_free_ram_mb,
        },
        "prompt": {
            "path": str(prompt_path),
            "chars": len(prompt),
            "estimated_tokens": len(prompt) // 4,
        },
        "memory_before_run": system_memory(),
        "cases": cases,
        "recommendation": recommend(cases, args.min_free_ram_mb),
    }

    _print_summary(cases)
    print(f"\nRecommendation: {report['recommendation']}")

    if args.out == "-":
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        output = Path(args.out).expanduser().resolve() if args.out else _default_output_path(
            host["hostname"]
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Report: {output}")

    return 0 if any(case["status"] == "ok" for case in cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
