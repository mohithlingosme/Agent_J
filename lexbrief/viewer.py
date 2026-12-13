"""Offline viewer for LexBrief's exported Markdown briefs.

A single-file, standard-library HTTP server. It reads ``data/exports/briefs``,
renders the small Markdown subset produced by ``export-briefs`` and never
contacts the network, the database or the model.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import threading
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import quote, unquote, urlparse

from lexbrief.config import Settings

_CSS = """
:root {
  --ink: #1c2430; --muted: #5b6675; --line: #d9dee6; --paper: #fbfaf7;
  --card: #ffffff; --accent: #9b2c2c; --accent-soft: #f6e7e5;
  --badge: #eef2f7; --ok: #23663c; --warn: #8a5a00;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--paper); color: var(--ink);
  font: 16px/1.65 "Segoe UI", system-ui, -apple-system, sans-serif;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.wrap { max-width: 920px; margin: 0 auto; padding: 32px 20px 64px; }
header.masthead { border-bottom: 3px double var(--ink); padding-bottom: 14px; margin-bottom: 26px; }
header.masthead h1 { font: 700 34px/1.15 Georgia, "Times New Roman", serif; margin: 0; letter-spacing: -0.02em; }
header.masthead p { margin: 6px 0 0; color: var(--muted); font-size: 14px; }
.meta { color: var(--muted); font-size: 14px; }
table.briefs { width: 100%; border-collapse: collapse; background: var(--card); border: 1px solid var(--line); }
table.briefs th, table.briefs td { text-align: left; padding: 12px 14px; border-bottom: 1px solid var(--line); vertical-align: top; }
table.briefs th { background: #f3f5f8; font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
table.briefs tr:last-child td { border-bottom: 0; }
table.briefs td.num { text-align: right; white-space: nowrap; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; background: var(--badge); color: var(--muted); font-size: 12px; text-transform: lowercase; }
.badge.approved { background: #e4f3e9; color: var(--ok); }
.badge.reviewed { background: #fff4dd; color: var(--warn); }
.badge.draft { background: var(--accent-soft); color: var(--accent); }
.badge.multi { background: #e8eefc; color: #1d4ed8; margin-left: 6px; }
.card { background: var(--card); border: 1px solid var(--line); padding: 28px 30px; }
h1.headline { font: 700 40px/1.15 Georgia, "Times New Roman", serif; margin: 0 0 18px; letter-spacing: -0.02em; }
.meta-card { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px 24px; margin: 0 0 28px; padding: 16px 18px; background: #f6f7f9; border-left: 3px solid var(--accent); font-size: 14px; }
.meta-card dt { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .07em; }
.meta-card dd { margin: 2px 0 0; }
article h2 { font: 700 23px/1.25 Georgia, "Times New Roman", serif; margin: 32px 0 10px; }
article p { margin: 0 0 15px; }
article ul { margin: 0 0 18px; padding-left: 22px; }
article li { margin: 4px 0; }
article hr { border: 0; border-top: 1px solid var(--line); margin: 28px 0; }
article code { background: var(--badge); padding: 1px 5px; border-radius: 4px; font-size: 90%; }
article a { overflow-wrap: anywhere; }
.actions { display: flex; gap: 18px; margin: 22px 0 0; font-size: 14px; }
.empty { background: var(--card); border: 1px dashed var(--line); padding: 28px; }
.empty code { background: var(--badge); padding: 2px 6px; border-radius: 4px; }
footer { margin-top: 40px; color: var(--muted); font-size: 13px; }
@media (max-width: 620px) {
  .wrap { padding: 20px 12px 48px; }
  h1.headline { font-size: 30px; }
  table.briefs th:nth-child(4), table.briefs td:nth-child(4) { display: none; }
}
"""


@dataclass(frozen=True)
class BriefEntry:
    path: Path
    meta: dict[str, Any]
    body: str


def parse_front_matter(text: str) -> tuple[dict[str, Any], str]:
    """Parse the flat scalar front matter written by ``export-briefs``."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        return {}, text
    meta: dict[str, Any] = {}
    for line in lines[1:end]:
        if not line.strip() or line.startswith((" ", "\t")) or ":" not in line:
            continue
        key, raw = line.split(":", 1)
        key = key.strip()
        raw = raw.strip()
        if not key:
            continue
        if raw.startswith('"'):
            try:
                meta[key] = json.loads(raw)
                continue
            except json.JSONDecodeError:
                raw = raw.strip('"')
        meta[key] = raw
    return meta, "\n".join(lines[end + 1 :]).lstrip("\n")


def load_entries(directory: Path) -> list[BriefEntry]:
    """Load every exported brief, newest event first. Index files are skipped."""
    if not directory.is_dir():
        return []
    entries: list[BriefEntry] = []
    for path in directory.glob("*.md"):
        if path.name.startswith("index"):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        meta, body = parse_front_matter(text)
        if not meta.get("brief_id"):
            continue
        entries.append(BriefEntry(path=path, meta=meta, body=body))
    entries.sort(
        key=lambda entry: (
            str(entry.meta.get("event_date") or ""),
            str(entry.meta.get("generated_at") or ""),
            str(entry.meta.get("headline") or ""),
        ),
        reverse=True,
    )
    return entries


def _escaped_inline(text: str) -> str:
    """Escape HTML, then apply the inline Markdown used in the export."""
    text = html.escape(text, quote=False)
    stash: list[str] = []

    def keep(fragment: str) -> str:
        stash.append(fragment)
        return f"\x00{len(stash) - 1}\x00"

    text = re.sub(
        r"`([^`]+)`",
        lambda match: keep(f"<code>{match.group(1)}</code>"),
        text,
    )
    text = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)\)",
        lambda match: _inline_link(match.group(1), match.group(2)),
        text,
    )
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)
    for index, fragment in enumerate(stash):
        text = text.replace(f"\x00{index}\x00", fragment)
    return text


def _inline_link(label: str, target: str) -> str:
    unescaped = html.unescape(target)
    parsed = urlparse(unescaped)
    if parsed.scheme in ("http", "https"):
        return (
            f'<a href="{html.escape(unescaped, quote=True)}" '
            f'target="_blank" rel="noopener">{label}</a>'
        )
    if not parsed.scheme and unescaped.endswith(".md"):
        return (
            f'<a href="/brief/{quote(Path(unescaped).name)}">'
            f"{label}</a>"
        )
    return label


def render_markdown(body: str) -> str:
    """Render the headings, paragraphs, lists, links and rules we emit."""
    output: list[str] = []
    paragraph: list[str] = []
    in_list = False

    def flush_paragraph() -> None:
        if paragraph:
            output.append(f"<p>{_escaped_inline(' '.join(paragraph))}</p>")
            paragraph.clear()

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            output.append("</ul>")
            in_list = False

    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            flush_paragraph()
            close_list()
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush_paragraph()
            close_list()
            level = len(heading.group(1))
            output.append(
                f"<h{level}>{_escaped_inline(heading.group(2))}</h{level}>"
            )
            continue
        if stripped == "---":
            flush_paragraph()
            close_list()
            output.append("<hr>")
            continue
        bullet = re.match(r"^[-*]\s+(.*)$", stripped)
        if bullet:
            flush_paragraph()
            if not in_list:
                output.append("<ul>")
                in_list = True
            output.append(f"<li>{_escaped_inline(bullet.group(1))}</li>")
            continue
        close_list()
        paragraph.append(stripped)
    flush_paragraph()
    close_list()
    return "\n".join(output)


def _page(title: str, content: str, *, subtitle: str = "") -> str:
    subtitle_html = f"<p>{html.escape(subtitle)}</p>" if subtitle else ""
    return (
        "<!doctype html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{_CSS}</style></head>"
        '<body><div class="wrap">'
        f'<header class="masthead"><h1><a href="/">LexBrief</a></h1>'
        f"{subtitle_html}</header>"
        f"{content}"
        '<footer>Local, offline view of exported LexBrief briefs.</footer>'
        "</div></body></html>"
    )


def _badge(status: str) -> str:
    label = status or "draft"
    return f'<span class="badge {html.escape(label)}">{html.escape(label)}</span>'


def _is_multi(meta: dict[str, Any]) -> bool:
    value = str(meta.get("multi_source") or "").strip().lower()
    if value in ("true", "1", "yes"):
        return True
    try:
        return int(meta.get("source_count") or 0) > 1
    except (TypeError, ValueError):
        return False


def _multi_badge() -> str:
    return '<span class="badge multi">Multiple sources</span>'


def render_index(entries: list[BriefEntry]) -> str:
    if not entries:
        content = (
            '<div class="empty"><h2>No exported briefs yet</h2>'
            "<p>Approve a brief, then export it from the project folder:</p>"
            "<p><code>scripts\\pipeline.cmd export-briefs</code></p>"
            "<p>Refresh this page after the export.</p></div>"
        )
        return _page(
            "LexBrief — no briefs",
            content,
            subtitle="Nothing to read yet.",
        )
    rows = []
    for entry in entries:
        meta = entry.meta
        headline = str(meta.get("headline") or "Untitled brief")
        multi = _multi_badge() if _is_multi(meta) else ""
        rows.append(
            "<tr>"
            f"<td>{html.escape(str(meta.get('domain') or ''))}</td>"
            f'<td><a href="/brief/{quote(entry.path.name)}">'
            f"{html.escape(headline)}</a>{multi}</td>"
            f"<td>{_badge(str(meta.get('review_status') or 'draft'))}</td>"
            f'<td class="num">{html.escape(str(meta.get("event_date") or ""))}</td>'
            f'<td class="num">{html.escape(str(meta.get("word_count") or ""))}</td>'
            "</tr>"
        )
    content = (
        f'<p class="meta">{len(entries)} brief'
        f'{"s" if len(entries) != 1 else ""} · newest event first</p>'
        '<table class="briefs"><thead><tr><th>Domain</th><th>Brief</th>'
        "<th>Status</th><th>Event date</th><th>Words</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table>"
    )
    return _page("LexBrief — briefs", content, subtitle="Exported briefs")


def render_detail(entry: BriefEntry) -> str:
    meta = entry.meta
    headline = str(meta.get("headline") or "Untitled brief")
    generated = str(meta.get("generated_at") or meta.get("created_at") or "")
    meta_rows = [
        ("Domain", meta.get("domain")),
        ("Event date", meta.get("event_date")),
        ("Review", meta.get("review_status")),
        ("Words", meta.get("word_count")),
        ("Sources", meta.get("source_count")),
        ("Generated", generated),
        ("Model", meta.get("model")),
        ("Prompt", meta.get("prompt_version")),
    ]
    details = "".join(
        f"<div><dt>{html.escape(label)}</dt><dd>{html.escape(str(value or '—'))}</dd></div>"
        for label, value in meta_rows
    )
    multi = _multi_badge() if _is_multi(meta) else ""
    content = (
        '<div class="card">'
        f'<p class="meta">{html.escape(str(meta.get("domain") or ""))}{multi}</p>'
        f'<h1 class="headline">{html.escape(headline)}</h1>'
        f'<dl class="meta-card">{details}</dl>'
        f"<article>{render_markdown(entry.body)}</article>"
        '<div class="actions"><a href="/">← All briefs</a>'
        f'<a href="/raw/{quote(entry.path.name)}">View raw Markdown</a></div>'
        "</div>"
    )
    return _page(headline, content, subtitle="LexBrief brief")


def read_feed(directory: Path) -> str | None:
    """Return the exported RSS document for a directory, if one exists."""
    path = directory / "feed.xml"
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


class _Handler(BaseHTTPRequestHandler):
    server: "_Server"

    def _send(self, body: str, status: int = 200, content_type: str = "text/html") -> None:
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:  # noqa: N802 - stdlib hook
        path = urlparse(self.path).path
        directory = self.server.directory
        if path in ("/", "/index.html"):
            self._send(render_index(load_entries(directory)))
            return
        if path.startswith("/brief/"):
            name = unquote(path[len("/brief/") :])
            entry = _find_entry(directory, name)
            if entry is None:
                self._send(_page("Not found", "<p>Brief not found.</p>"), 404)
                return
            self._send(render_detail(entry))
            return
        if path.startswith("/raw/"):
            name = unquote(path[len("/raw/") :])
            entry = _find_entry(directory, name)
            if entry is None:
                self._send("Not found", 404, "text/plain")
                return
            self._send(entry.path.read_text(encoding="utf-8"), 200, "text/markdown")
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path == "/feed.xml":
            feed = read_feed(directory)
            if feed is None:
                self._send("Not found", 404, "text/plain")
            else:
                self._send(feed, 200, "application/rss+xml")
            return
        self._send(_page("Not found", "<p>Page not found.</p>"), 404)

    def log_message(self, format: str, *args: object) -> None:
        return


def _find_entry(directory: Path, name: str) -> BriefEntry | None:
    if not name.endswith(".md") or Path(name).name != name:
        return None
    path = directory / name
    if not path.is_file():
        return None
    try:        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    meta, body = parse_front_matter(text)
    return BriefEntry(path=path, meta=meta, body=body)


class _Server(HTTPServer):
    directory: Path


def serve(
    directory: Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> None:
    server = _Server((host, port), _Handler)
    server.directory = directory
    url = f"http://{host}:{port}/"
    count = len(load_entries(directory))
    print(f"LexBrief viewer: {count} brief(s) at {url}")
    print("Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lexbrief-view",
        description="Serve exported LexBrief Markdown briefs on localhost.",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="exported briefs directory (default: data/exports/briefs)",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="do not open the browser automatically",
    )
    args = parser.parse_args(argv)
    directory = (args.dir or (Settings.from_env().exports_root / "briefs")).resolve()
    if not directory.is_dir():
        print(
            f"lexbrief-view: {directory} does not exist; "
            "run scripts\\pipeline.cmd export-briefs first",
            file=sys.stderr,
        )
    try:
        serve(
            directory,
            host=args.host,
            port=args.port,
            open_browser=not args.no_open,
        )
    except OSError as exc:
        print(
            f"lexbrief-view: cannot listen on {args.host}:{args.port}: {exc}",
            file=sys.stderr,
        )
        return 1
    return 0
