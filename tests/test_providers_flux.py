"""The one remote image adapter, tested against a fake Space and never against the internet.

Four promises are worth a file of their own, because each one is a rule the platform brief makes
absolute:

* the wire shape comes from what the Space *says* today, and drift is reported rather than absorbed;
* nothing reaches the network unless the zero-cost policy allowed the URL first, and an empty prompt,
  an out-of-range size, an unobserved provider or a missing token costs no request at all;
* a failure ends as a state with a reason — never a placeholder, never a paid fallback, and no second
  attempt today against a quota the Space already said is spent;
* ``HF_TOKEN`` appears in exactly one place, the header of a request to the Space's own host, and in
  no row, no file, no report and no returned structure.

The transport is injected, so every byte the adapter "receives" is written in this file.
``Transport.on`` matches by substring in registration order, so a specific route has to be
registered before the shorter one that contains it — ``/call/infer/ev1`` before ``/call/infer``.
"""

from __future__ import annotations

import base64
import io
import json
import sqlite3
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

from lexbrief import policy
from lexbrief.creative import library
from lexbrief.providers import flux
from lexbrief.providers.catalogue import (
    FREE_AND_AVAILABLE,
    FREE_BUT_QUEUED,
    FREE_QUOTA_EXHAUSTED,
    MANUAL_BROWSER_REQUIRED,
    TEMPORARILY_UNAVAILABLE,
    UNCHECKED,
    UNSUPPORTED_OR_PAID,
    spec_for,
)
from lexbrief.providers.registry import OK, RATE_LIMITED, ProviderRegistry
from lexbrief.storage.repo import connect

PROVIDER = flux.PROVIDER_ID
BASE = str(spec_for(PROVIDER).endpoint).rstrip("/")
SPACE_HOST = BASE.split("://", 1)[1]
TOKEN = "hf_SecretValueThatMustNeverBeStored7712"
PROMPT = "A line drawing of a gavel resting on a bench, ink on paper"
IMAGE_URL = f"{BASE}/gradio_api/file=/tmp/p/flux.png"
ITEM = "itm_f"
NOW = "2026-12-12T09:00:00+00:00"
# 256 is the Space's own published floor, so these are legal sizes that stay cheap to synthesise.
WIDTH, HEIGHT = 256, 256


def png_bytes(width: int = WIDTH, height: int = HEIGHT) -> bytes:
    """A real PNG, so the library's header sniffing measures the size it claims."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\x20\x40\x60" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )


def data_url(payload: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(payload).decode("ascii")


def http_error(code: int, body: str) -> HTTPError:
    """The shape ``urlopen`` actually raises: the words are in the *body*, not the reason."""
    return HTTPError(f"{BASE}/gradio_api/call/infer", code, body, {}, io.BytesIO(body.encode()))


class Response:
    """The handful of ``urlopen`` behaviour the adapter uses."""

    def __init__(self, body: bytes | str = b"", status: int = 200) -> None:
        self.body = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.status = status

    def read(self, *_args: object) -> bytes:
        return self.body

    def __iter__(self):
        return iter(self.body.splitlines())

    def __enter__(self) -> "Response":
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


def json_response(payload: object, status: int = 200) -> Response:
    return Response(json.dumps(payload).encode("utf-8"), status)


def sse(*events: tuple[str, object]) -> Response:
    """An ``text/event-stream`` body built the way Gradio writes it."""
    blocks = []
    for name, data in events:
        text = data if isinstance(data, str) else json.dumps(data)
        blocks.append(f"event: {name}\ndata: {text}\n")
    return Response("\n".join(blocks).encode("utf-8"))


class Transport:
    """A stand-in Space: it answers routes and remembers every request it was handed."""

    def __init__(self) -> None:
        self.handlers: list[tuple[str, object]] = []
        self.calls: list[dict[str, object]] = []

    def on(self, needle: str, reply: object) -> "Transport":
        self.handlers.append((needle, reply))
        return self

    def __call__(self, request, timeout=None):  # noqa: ANN001 - urllib's Request
        url = request.full_url
        self.calls.append(
            {
                "url": url,
                "method": request.get_method(),
                "body": request.data,
                "headers": dict(request.headers),
            }
        )
        for needle, reply in self.handlers:
            if needle in url:
                if isinstance(reply, Exception):
                    raise reply
                if callable(reply):
                    reply = reply(url, request.data)
                return reply if isinstance(reply, Response) else Response(reply)
        raise AssertionError(f"the adapter asked for something this Space never offered: {url}")

    def urls(self) -> list[str]:
        return [str(call["url"]) for call in self.calls]

    def token_carriers(self) -> list[str]:
        """The URLs that were handed an Authorization header."""
        return [str(call["url"]) for call in self.calls if call["headers"].get("Authorization")]


def info_payload() -> dict:
    """``GET /gradio_api/info`` as the Space answered it on 2026-12-12."""

    def param(name: str, label: str, kind: str, description: str, default, component: str) -> dict:
        return {
            "label": label,
            "parameter_name": name,
            "parameter_default": default,
            "component": component,
            "type": {"description": description, "type": kind},
        }

    return {
        "named_endpoints": {
            "/infer": {
                "parameters": [
                    param("prompt", "Prompt", "string", "string", None, "Textbox"),
                    param("seed", "Seed", "number", "float, Value between 0 and 2147483647", 0,
                          "Number"),
                    param("randomize_seed", "Randomize seed", "boolean", "bool", True, "Checkbox"),
                    param("width", "Width", "number", "float, Value between 256 and 2048", 1024,
                          "Slider"),
                    param("height", "Height", "number", "float, Value between 256 and 2048", 1024,
                          "Slider"),
                    param("num_inference_steps", "Number of inference steps", "number",
                          "float, Value between 1 and 50", 4, "Slider"),
                ]
            }
        }
    }


def config_payload(**over: object) -> dict:
    cfg = {
        "version": "5.43.1",
        "protocol": "sse_v3",
        "api_prefix": "/gradio_api",
        "components": [
            {"id": 1, "type": "textbox", "props": {"label": "Prompt"}},
            {
                "id": 2,
                "type": "slider",
                "props": {
                    "label": "Width",
                    "minimum": 256,
                    "maximum": 2048,
                    "step": 32,
                    "value": 1024,
                },
            },
        ],
        "dependencies": [
            {"api_name": "infer", "inputs": [1, 2], "outputs": [3, 4], "queue": True}
        ],
    }
    cfg.update(over)
    return cfg


def hub_payload() -> dict:
    return {"cardData": {"license": "apache-2.0"}, "pipeline_tag": "text-to-image"}


def generation_routes(image: object = png_bytes()) -> Transport:
    """A Space that answers: queue the call, stream one image, serve the file."""
    transport = Transport()
    transport.on(
        "/call/infer/ev1",
        sse(("data", {"value": [{"image": {"url": IMAGE_URL}}, 4711]}), ("complete", "null")),
    )
    transport.on("/call/infer", json_response({"event_id": "ev1"}))
    transport.on("/file=", image if isinstance(image, Response) else Response(image))
    return transport


# -- fixtures ----------------------------------------------------------------


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def settings(tmp_path):
    return SimpleNamespace(
        media_root=tmp_path / "media",
        data_root=tmp_path,
        logs_root=tmp_path / "logs",
        min_free_ram_mb=900,
    )


def seed_item(conn: sqlite3.Connection, state: str = FREE_AND_AVAILABLE) -> str:
    """A piece to hang a row on, and a provider row the registry has actually observed.

    Both are preconditions rather than the thing under test: ``media_assets.item_id`` is a foreign
    key, and :meth:`ProviderRegistry.require` refuses to call a route nobody probed.
    """
    conn.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, current_version,"
        " locked, created_at, updated_at) VALUES (?, 'brief', 'courts', 'Award stands',"
        " 'award-stands', 'creative_ready', 1, 0, ?, ?)",
        (ITEM, NOW, NOW),
    )
    registry = ProviderRegistry(conn)
    registry.sync()
    conn.execute(
        "UPDATE providers SET state = ?, detail = 'stubbed for tests' WHERE provider_id = ?",
        (state, PROVIDER),
    )
    conn.commit()
    return ITEM


def rows(conn: sqlite3.Connection, table: str) -> list[dict]:
    return [dict(row) for row in conn.execute(f"SELECT * FROM {table}")]


def provider_row(conn: sqlite3.Connection) -> dict:
    return next(row for row in rows(conn, "providers") if row["provider_id"] == PROVIDER)


def stored_everywhere(conn: sqlite3.Connection, settings: SimpleNamespace) -> str:
    """Every cell of every table, plus every file under the media root, as one haystack."""
    hay: list[str] = []
    for table in ("providers", "provider_calls", "media_assets", "content_items", "jobs"):
        for row in conn.execute(f"SELECT * FROM {table}"):
            hay.extend(str(value) for value in row)
    root = Path(settings.media_root)
    if root.is_dir():
        for file in root.rglob("*"):
            if file.is_file():
                hay.append(file.name)
                hay.append(file.read_bytes()[:4096].decode("utf-8", "replace"))
    return "\n".join(hay)


def ask(settings: SimpleNamespace, transport: Transport, **kwargs: object) -> flux.FluxResult:
    """One call with the boring arguments already in place."""
    return flux.generate(
        PROMPT,
        settings=settings,
        opener=transport,
        environ={"HF_TOKEN": TOKEN},
        width=WIDTH,
        height=HEIGHT,
        **kwargs,  # type: ignore[arg-type]
    )


# -- reading the Space -------------------------------------------------------


def test_the_shape_comes_from_what_the_space_declares():
    transport = (
        Transport()
        .on("/info", json_response(info_payload()))
        .on("/config", json_response(config_payload()))
        .on("/api/models/", json_response(hub_payload()))
    )
    shape = flux.read_shape(opener=transport)
    assert shape["ok"] is True
    assert shape["gradio_version"] == "5.43.1"
    assert shape["protocol"] == "sse_v3"
    assert shape["api_prefix"] == "/gradio_api"
    assert shape["named_endpoints"] == ["infer"]
    assert [item["name"] for item in shape["params"]] == [param.name for param in flux.PARAMS]
    width = next(item for item in shape["params"] if item["name"] == "width")
    assert (width["low"], width["high"], width["default"]) == (256.0, 2048.0, 1024)
    assert shape["licence"] == "apache-2.0"
    assert shape["cost_inr"] == 0.0
    assert shape["problems"] == []
    assert flux.compare_shape(shape) == []
    assert "₹0" in flux.render_shape_report(shape)


def test_a_space_that_stays_silent_is_reported_as_silent():
    transport = (
        Transport()
        .on("/info", URLError("cannot connect"))
        .on("/config", URLError("cannot connect"))
    )
    shape = flux.read_shape(opener=transport, with_licence=False)
    assert shape["ok"] is False
    assert shape["params"] == []
    assert "did not describe its API" in shape["detail"]
    assert any("/info" in problem for problem in shape["problems"])
    assert any("/config" in problem for problem in shape["problems"])
    # A dead Space is never upgraded to "works" because the constants say it used to.
    assert flux.compare_shape(shape) == [
        "the Space's parameter list could not be read, so no comparison is possible"
    ]


def test_drift_is_written_down_rather_than_absorbed():
    shape = {
        "params": [
            {"name": "seed", "low": 0.0, "high": 2147483647.0},
            {"name": "randomize_seed", "low": None, "high": None},
            {"name": "width", "low": 128.0, "high": 1024.0},
            {"name": "height", "low": 256.0, "high": 2048.0},
            {"name": "num_inference_steps", "low": 1.0, "high": 50.0},
            {"name": "guidance_scale", "low": 0.0, "high": 20.0},
        ],
        "api_prefix": "/api",
        "gradio_version": "6.0.0",
    }
    notes = flux.compare_shape(shape)
    assert any("prompt" in note and "code sends" in note for note in notes)
    assert any("width low is 128" in note for note in notes)
    assert any("guidance_scale is new" in note for note in notes)
    assert any("api prefix is /api" in note for note in notes)
    assert any("written against 5.43.1" in note for note in notes)
    assert flux._bounds("float, Value between 256 and 2048") == (256.0, 2048.0)
    assert flux._bounds("string") == (None, None)


# -- the guard runs before anything else -------------------------------------


def test_a_metered_host_a_billing_path_and_a_public_ollama_are_refused_at_the_door():
    transport = Transport()
    with pytest.raises(policy.PolicyViolation):
        flux._open(transport, "https://api.openai.com/v1/images/generations", capability="image")
    with pytest.raises(policy.PolicyViolation):
        flux._open(transport, f"{BASE}/billing/checkout", capability="image")
    with pytest.raises(policy.PolicyViolation):
        flux._open(transport, "http://127.0.0.1:11434/generate", capability="image")
    with pytest.raises(policy.PolicyViolation):
        flux._open(transport, "https://router.huggingface.co/v1/images", capability="image")
    # The manual-only route is refused by the same door the adapter always walks through.
    with pytest.raises(policy.PolicyViolation):
        policy.guard(f"{BASE}/x.png", capability="image", provider="perchance")
    assert transport.calls == []


def test_a_route_the_policy_makes_manual_stops_before_the_token(monkeypatch, settings):
    transport = generation_routes()
    monkeypatch.setattr(flux.policy, "automatic_generation_allowed", lambda _provider: False)
    result = flux.generate(PROMPT, opener=transport, environ={"HF_TOKEN": TOKEN})
    assert result.state == flux.STATE_REFUSED
    assert "manual-only" in result.detail
    assert transport.calls == []
    assert result.request_made is False


# -- preflight: no prompt, no arithmetic, no token, no request ---------------


def test_an_empty_prompt_is_an_error_not_a_request(settings):
    transport = generation_routes()
    result = flux.generate("   ", settings=settings, opener=transport, environ={"HF_TOKEN": TOKEN})
    assert result.state == flux.STATE_ERROR
    assert "no prompt" in result.detail
    assert transport.calls == []
    assert result.request_made is False


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        ({"width": 1000}, "width=1000 is not a multiple of 32"),
        ({"height": 90}, "height=90 is not a multiple of 32"),
        ({"width": 2048, "height": 2080}, "height=2080 is above 2048"),
        ({"steps": 0}, "num_inference_steps=0 is below 1"),
        ({"seed": -5}, "seed=-5 is below 0"),
    ],
)
def test_a_size_the_space_cannot_take_is_refused_here(settings, kwargs: dict, expected: str):
    transport = generation_routes()
    result = flux.generate(PROMPT, settings=settings, opener=transport, **kwargs)
    assert result.state == flux.STATE_ERROR
    assert expected in result.detail
    assert "refused before the request" in result.detail
    assert flux.width_hint() in result.detail
    assert transport.calls == []


def test_a_missing_token_is_setup_work_and_it_costs_no_request(conn, settings):
    seed_item(conn)
    transport = generation_routes()
    result = flux.generate(
        PROMPT, conn=conn, item_id=ITEM, role="featured", settings=settings,
        width=WIDTH, height=HEIGHT, opener=transport, environ={},
    )
    assert result.state == flux.STATE_UNAVAILABLE
    assert result.error == "token_missing"
    assert "HF_TOKEN" in result.detail
    assert transport.calls == [], "asking anonymously would burn the two-minute anonymous cap"
    assert result.request_made is False and result.recorded is False
    asset = rows(conn, "media_assets")[0]
    assert asset["status"] == library.STATUS_UNAVAILABLE
    assert asset["error"] == "token_missing"


def test_an_unobserved_provider_defers_and_is_never_recorded_as_a_call(conn, settings):
    seed_item(conn, UNCHECKED)
    transport = generation_routes()
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_DEFERRED
    assert transport.calls == []
    assert rows(conn, "provider_calls") == []
    asset = rows(conn, "media_assets")[0]
    assert asset["status"] == library.STATUS_DEFERRED
    assert asset["provider_state"] == FREE_BUT_QUEUED
    assert asset["bytes"] == 0 and asset["sha256"] == ""


def test_a_provider_the_owner_must_drive_in_a_browser_says_so(conn, settings):
    seed_item(conn, MANUAL_BROWSER_REQUIRED)
    transport = generation_routes()
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_UNAVAILABLE
    assert "browser" in result.detail
    assert transport.calls == [], "the automated path never impersonates the owner"
    assert rows(conn, "media_assets")[0]["provider_state"] == TEMPORARILY_UNAVAILABLE


def test_a_route_the_registry_calls_paid_is_refused_not_retried(conn, settings):
    seed_item(conn, UNSUPPORTED_OR_PAID)
    transport = generation_routes()
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_REFUSED
    assert "not available at ₹0" in result.detail
    assert transport.calls == []
    assert rows(conn, "media_assets")[0]["status"] == library.STATUS_UNAVAILABLE


# -- the happy path ----------------------------------------------------------


def test_one_generated_image_lands_on_disk_and_in_the_ledger(conn, settings):
    seed_item(conn)
    transport = generation_routes()
    result = ask(settings, transport, conn=conn, item_id=ITEM, role="featured", now=NOW)
    assert result.ok and result.state == flux.STATE_READY
    file = Path(result.path)
    assert file.is_file() and file.read_bytes() == png_bytes()
    assert (result.width, result.height) == (WIDTH, HEIGHT)
    assert result.bytes == len(png_bytes())
    assert result.seed == 4711, "the seed the Space reported, not the one we sent"
    assert not file.with_name(file.name + ".part").exists()
    assert transport.urls() == [
        f"{BASE}/gradio_api/call/infer",
        f"{BASE}/gradio_api/call/infer/ev1",
        IMAGE_URL,
    ]
    payload = json.loads(transport.calls[0]["body"].decode("utf-8"))  # type: ignore[union-attr]
    assert payload["data"] == [PROMPT, 0, True, WIDTH, HEIGHT, 4], "positional, as declared"
    asset = rows(conn, "media_assets")[0]
    assert asset["provider"] == PROVIDER
    assert asset["provider_state"] == FREE_AND_AVAILABLE
    assert asset["model"] == flux.MODEL
    assert asset["licence"] == flux.LICENCE
    assert asset["licence_url"] == flux.MODEL_CARD
    assert asset["status"] == library.STATUS_READY
    assert asset["rights_reviewed"] == 0, "reviewing a licence is the owner's call"
    assert asset["selected"] == 0, "a generated picture is not automatically the pack's image"
    assert asset["prompt"] == PROMPT
    call = rows(conn, "provider_calls")[0]
    assert (call["status"], call["cost_inr"], call["capability"]) == (OK, 0.0, "image")
    assert result.recorded is True
    assert result.as_dict()["cost_inr"] == 0.0
    assert "₹0" in result.as_dict()["detail"]


def test_a_generated_image_can_be_selected_in_the_same_action(conn, settings):
    seed_item(conn)
    result = ask(settings, generation_routes(), conn=conn, item_id=ITEM, select=True)
    asset = rows(conn, "media_assets")[0]
    assert asset["selected"] == 1
    assert "owner" in json.loads(asset["detail_json"])["selection_reason"]
    assert result.asset_id == asset["asset_id"]


def test_a_data_url_is_taken_as_it_is_and_needs_no_second_request(conn, settings):
    seed_item(conn)
    transport = (
        Transport()
        .on(
            "/call/infer/ev1",
            sse(("data", {"value": [{"image": {"url": data_url(png_bytes())}}, 7]}),
                ("complete", "null")),
        )
        .on("/call/infer", json_response({"event_id": "ev1"}))
    )
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.ok
    assert result.seed == 7
    assert len(transport.calls) == 2, "queue the call, follow the stream — the bytes were in the answer"
    assert not [url for url in transport.urls() if "/file=" in url]
    assert Path(result.path).read_bytes() == png_bytes()


def test_an_image_the_model_resized_is_said_out_loud(conn, settings):
    seed_item(conn)
    result = ask(settings, generation_routes(png_bytes(32, 32)), conn=conn, item_id=ITEM)
    assert result.ok, "a rounded size is a note, not a lie"
    assert result.notes == [f"asked for {WIDTH}x{HEIGHT}, got 32x32"]
    assert "asked for" in flux.render_report(result)


def test_making_the_same_card_twice_updates_one_row(conn, settings):
    seed_item(conn)
    first = ask(settings, generation_routes(), conn=conn, item_id=ITEM)
    second = ask(settings, generation_routes(), conn=conn, item_id=ITEM)
    assets = rows(conn, "media_assets")
    assert len(assets) == 1
    assert first.asset_id == second.asset_id == assets[0]["asset_id"]
    assert first.path == second.path
    assert Path(first.path).read_bytes() == png_bytes()


def test_a_file_without_a_piece_to_hang_on_is_written_and_claimed_as_nothing(settings, tmp_path):
    out = tmp_path / "loose"
    transport = generation_routes()
    result = flux.generate(
        PROMPT, save_dir=out, width=WIDTH, height=HEIGHT, opener=transport,
        environ={"HF_TOKEN": TOKEN},
    )
    assert result.ok
    assert Path(result.path).is_file()
    assert result.asset_id == "", "no content item, so no media row and no promise"


# -- the honest failure states ------------------------------------------------


def test_a_spent_free_allocation_is_rate_limited_and_not_argued_with(conn, settings):
    seed_item(conn)
    transport = Transport().on(
        "/call/infer", http_error(429, "Too Many Requests: ZeroGPU daily quota exceeded")
    )
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_RATE_LIMITED
    assert result.http_status == 429
    assert len(transport.calls) == 1, "one ask, then stop"
    assert rows(conn, "provider_calls")[0]["status"] == RATE_LIMITED
    assert provider_row(conn)["state"] == FREE_QUOTA_EXHAUSTED
    assert rows(conn, "media_assets")[0]["status"] == library.STATUS_DEFERRED
    assert "no paid route" in result.detail


def test_an_error_event_in_the_stream_ends_the_attempt(conn, settings):
    seed_item(conn)
    transport = (
        Transport()
        .on("/call/infer/ev1", sse(("error", {"error": "CUDA out of memory"}), ("complete", "null")))
        .on("/call/infer", json_response({"event_id": "ev1"}))
    )
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_ERROR
    assert "CUDA out of memory" in result.detail
    assert rows(conn, "media_assets")[0]["status"] == library.STATUS_FAILED


def test_a_stream_that_asks_for_money_is_a_refusal(conn, settings):
    seed_item(conn)
    transport = (
        Transport()
        .on(
            "/call/infer/ev1",
            sse(("error", {"error": "Upgrade to a pro plan to continue"}), ("complete", "null")),
        )
        .on("/call/infer", json_response({"event_id": "ev1"}))
    )
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_REFUSED
    assert rows(conn, "media_assets")[0]["status"] == library.STATUS_UNAVAILABLE


def test_a_quota_error_inside_the_stream_is_still_rate_limited(conn, settings):
    seed_item(conn)
    transport = (
        Transport()
        .on(
            "/call/infer/ev1",
            sse(("error", {"error": "You have exceeded your daily free GPU time"}),
                ("complete", "null")),
        )
        .on("/call/infer", json_response({"event_id": "ev1"}))
    )
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_RATE_LIMITED


def test_a_finished_answer_with_no_image_writes_no_placeholder(conn, settings):
    seed_item(conn)
    transport = (
        Transport()
        .on("/call/infer/ev1", sse(("data", {"value": [None, 3]}), ("complete", "null")))
        .on("/call/infer", json_response({"event_id": "ev1"}))
    )
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_ERROR
    assert result.error == "no_image_in_answer"
    assert not any(f.suffix == ".png" for f in Path(settings.media_root).rglob("*") if f.is_file())
    assert rows(conn, "media_assets")[0]["bytes"] == 0


def test_a_call_answered_without_an_event_id_is_not_treated_as_a_queue(conn, settings):
    seed_item(conn)
    transport = Transport().on("/call/infer", json_response({}))
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_ERROR
    assert result.error == "no_event_id"
    assert len(transport.calls) == 1


def test_html_where_an_image_should_be_is_discarded_not_filed(conn, settings):
    seed_item(conn)
    transport = generation_routes(b"<html><body>try again later</body></html>")
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_ERROR
    assert result.error == "not_an_image"
    assert list(Path(settings.media_root).rglob("*.part")) == []
    assert not any(f.suffix == ".png" for f in Path(settings.media_root).rglob("*") if f.is_file())


def test_an_empty_body_is_not_called_an_image(conn, settings):
    seed_item(conn)
    result = ask(settings, generation_routes(b""), conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_ERROR
    assert result.error == "empty_body"


def test_a_sleeping_space_is_a_wait_not_a_fallback(conn, settings):
    seed_item(conn)
    transport = Transport().on("/call/infer", URLError("timed out"))
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_UNAVAILABLE
    assert result.error == "network"
    assert "may be sleeping" in result.detail
    assert rows(conn, "provider_calls")[0]["status"] == "unavailable"


# -- the token stays in the header ------------------------------------------


def test_a_link_to_another_host_is_refused_and_nothing_is_fetched(conn, settings):
    seed_item(conn)
    transport = (
        Transport()
        .on(
            "/call/infer/ev1",
            sse(
                ("data", {"value": [{"image": {"url": "https://cdn.example.xyz/flux.png"}}, 9]}),
                ("complete", "null"),
            ),
        )
        .on("/call/infer", json_response({"event_id": "ev1"}))
        .on("cdn.example.xyz", Response(png_bytes()))
    )
    result = ask(settings, transport, conn=conn, item_id=ITEM)
    assert result.state == flux.STATE_REFUSED
    assert result.error == "foreign_host"
    assert "not the Space's own host" in result.detail
    assert [call for call in transport.calls if "cdn.example.xyz" in str(call["url"])] == []


def test_the_token_appears_in_no_row_no_file_no_report_and_no_returned_structure(
    conn, settings
):
    seed_item(conn)
    transport = generation_routes()
    result = ask(settings, transport, conn=conn, item_id=ITEM, select=True)
    assert result.ok
    haystack = json.dumps(result.as_dict(), ensure_ascii=False)
    haystack += flux.render_report(result)
    haystack += flux.render_report(
        ask(settings, Transport().on("/call/infer", http_error(402, "payment required")),
            conn=conn, item_id=ITEM)
    )
    haystack += stored_everywhere(conn, settings)
    assert TOKEN not in haystack
    assert "Bearer" not in haystack
    assert transport.token_carriers(), "the token does have to reach the Space"
    assert all(SPACE_HOST in url for url in transport.token_carriers())


def test_the_hub_metadata_read_never_carries_the_token():
    transport = (
        Transport()
        .on("/info", json_response(info_payload()))
        .on("/config", json_response(config_payload()))
        .on("/api/models/", json_response(hub_payload()))
    )
    flux.read_shape(opener=transport, token=TOKEN)
    hub = [call for call in transport.calls if "/api/models/" in str(call["url"])]
    assert hub and hub[0]["headers"].get("Authorization") is None
    assert all(TOKEN not in json.dumps(call["headers"]) for call in hub)


# -- the state table itself --------------------------------------------------


def test_every_state_has_a_call_status_an_asset_status_and_a_provider_state():
    assert set(flux.OUTCOME_MAP) == set(flux.STATES)
    ready = [value[1] for value in flux.OUTCOME_MAP.values()]
    assert ready.count(library.STATUS_READY) == 1, "only a real file may be filed as ready"
    assert flux.OUTCOME_MAP[flux.STATE_READY] == (
        OK, library.STATUS_READY, FREE_AND_AVAILABLE
    )
    for call_status, asset_status, provider_state in flux.OUTCOME_MAP.values():
        assert call_status in (OK, "deferred", RATE_LIMITED, "unavailable", "error", "refused")
        assert asset_status in library.STATUSES
        assert provider_state in (
            FREE_AND_AVAILABLE,
            FREE_BUT_QUEUED,
            FREE_QUOTA_EXHAUSTED,
            TEMPORARILY_UNAVAILABLE,
            UNSUPPORTED_OR_PAID,
            MANUAL_BROWSER_REQUIRED,
        )


def test_an_unknown_state_cannot_be_invented_by_a_typo():
    with pytest.raises(ValueError):
        flux._result("success", "would be nice")


def test_the_report_never_claims_a_file_the_attempt_did_not_make(conn, settings):
    seed_item(conn)
    result = ask(settings, Transport().on("/call/infer", http_error(503, "space is sleeping")),
                 conn=conn, item_id=ITEM)
    report = flux.render_report(result)
    assert "no file there, and none claimed" in report
    assert "cost      : ₹0.00" in report
    assert "rights review outstanding" not in report
    assert result.state == flux.STATE_UNAVAILABLE


def test_a_failure_row_cannot_be_selected(conn, settings):
    seed_item(conn)
    result = ask(settings, Transport().on("/call/infer", http_error(500, "internal")),
                 conn=conn, item_id=ITEM)
    asset = rows(conn, "media_assets")[0]
    assert not Path(asset["path"]).is_file()
    assert asset["status"] != library.STATUS_READY
    with pytest.raises(library.LibraryError):
        library.select_asset(conn, asset["asset_id"])
    assert result.asset_id == asset["asset_id"]
