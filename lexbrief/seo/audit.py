"""Technical checks that run against the *files*, not the rows.

An on-page record built from a database row says what the pipeline intended. The exported
directory says what a crawler will receive, and the two can drift: a brief re-exported after a
retitle, an index page edited by hand, a file deleted while its sitemap entry survived. This
module reads what is on disk — Markdown front matter, headings, links, the JSON-LD block,
`feed.xml` and `sitemap.xml` — and reports the differences.

It never writes. `audit` is safe to run at any time, including immediately after a failed
deploy, which is exactly when an owner wants to know what the site actually looks like.

A finding always names a file and a line where a line exists. "Something is wrong with SEO" is
not actionable at 7am; "line 41 of this file points at a brief that is not in the directory" is.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import quote, unquote

from lexbrief.seo import onpage
from lexbrief.seo.structured import jsonld_from_script, parse_sitemap

SEVERITY_BLOCKER = onpage.SEVERITY_BLOCKER
SEVERITY_WARNING = onpage.SEVERITY_WARNING
SEVERITY_INFO = onpage.SEVERITY_INFO

#: Codes that mean "the site you are publishing is wrong", not "this piece could be better".
BLOCKING_CODES = frozenset(
    {
        "broken_internal_link",
        "sitemap_missing",
        "sitemap_unreadable",
        "jsonld_unreadable",
        "no_h1",
        "missing_front_matter",
    }
)


def _finding(
    code: str,
    severity: str,
    message: str,
    *,
    path: str = "",
    line: int = 0,
    value: object = "",
) -> dict[str, Any]:
    out: dict[str, Any] = {"code": code, "severity": severity, "message": message}
    if path:
        out["path"] = path
    if line:
        out["line"] = line
    if value:
        out["value"] = str(value)
    return out


def split_front_matter(markup: str) -> tuple[dict[str, str], str]:
    """A deliberately small YAML reader: top-level `key: value` lines between `---` fences.

    The exports only need flat scalar keys, and writing thirty lines of YAML to read them back
    would be a bigger risk than the parser it replaces. A nested block (`sources:`) reads as its
    key with an empty value and its children are not parsed — which is fine here, because the
    audit only ever asks whether a `seo_*` scalar is present and what it says.
    """
    text = markup or ""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    block = text[3:end].strip("\n")
    body = text[end + 4 :]
    fields: dict[str, str] = {}
    for raw in block.splitlines():
        if not raw.strip() or raw.startswith((" ", "\t", "#")):
            continue
        key, separator, value = raw.partition(":")
        if not separator:
            continue
        fields[key.strip()] = value.strip().strip('"').strip("'")
    return fields, body


# -- one file -------------------------------------------------------------


def audit_file(path: Path, *, base_url: str = "") -> list[dict[str, Any]]:
    """Findings for a single exported Markdown file."""
    try:
        markup = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [_finding("unreadable", SEVERITY_BLOCKER, f"Cannot read: {exc}", path=path.name)]

    fields, body = split_front_matter(markup)
    findings: list[dict[str, Any]] = []
    name = path.name

    if not markup.startswith("---"):
        findings.append(
            _finding(
                "missing_front_matter",
                SEVERITY_BLOCKER,
                "No front matter block, so no metadata for a crawler or a template to read.",
                path=name,
            )
        )
        return findings

    for key in ("seo_slug", "seo_title", "seo_description"):
        if key not in fields:
            findings.append(
                _finding(
                    "missing_front_matter",
                    SEVERITY_BLOCKER,
                    f"Front matter has no `{key}`; re-run `seo build --write` and re-export.",
                    path=name,
                    value=key,
                )
            )

    # Structure and links are read from the whole file, not the body alone, so every reported line
    # number is the line an editor would jump to. Front matter lines are `key: value`, which none
    # of these patterns can mistake for a heading or a link.
    headings = onpage.extract_headings(markup)
    h1s = [h for h in headings if h["level"] == 1]
    if not h1s:
        findings.append(
            _finding("no_h1", SEVERITY_BLOCKER, "The page has no H1 heading.", path=name)
        )
    elif len(h1s) > 1:
        findings.append(
            _finding(
                "multiple_h1",
                SEVERITY_WARNING,
                f"{len(h1s)} H1 headings; the title should be the only one.",
                path=name,
            )
        )

    previous = 0
    for heading in headings:
        level = int(heading["level"])
        if previous and level > previous + 1:
            findings.append(
                _finding(
                    "heading_skip",
                    SEVERITY_WARNING,
                    f"Heading jumps from H{previous} to H{level} at “{heading['text']}”.",
                    path=name,
                    line=_line_of(markup, heading["text"]),
                )
            )
            break
        previous = level

    for row in onpage.images_without_alt(markup):
        findings.append(
            _finding(
                "image_alt_missing",
                SEVERITY_WARNING,
                "Image has no alt text.",
                path=name,
                line=row["line"],
                value=row["url"],
            )
        )

    findings.extend(_link_findings(markup, path))

    block = jsonld_from_script(markup)
    raw_block = re.search(
        r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', markup, re.S | re.I
    )
    if raw_block is None:
        findings.append(
            _finding(
                "jsonld_missing",
                SEVERITY_WARNING,
                "No JSON-LD block, so the page is not eligible for rich results.",
                path=name,
            )
        )
    elif block is None:
        findings.append(
            _finding(
                "jsonld_unreadable",
                SEVERITY_BLOCKER,
                "The JSON-LD block is present but is not valid JSON.",
                path=name,
                line=markup[: raw_block.start()].count("\n") + 1,
            )
        )
    else:
        findings.extend(_jsonld_findings(block, name, markup, base_url=base_url))

    return findings


def _link_findings(markup: str, path: Path) -> list[dict[str, Any]]:
    """Internal links whose target is not on disk beside the file.

    Only relative targets are checked. An absolute URL is a claim about someone else's server and
    this build does not go looking at it — the export must be auditable offline, in seconds,
    without a network. `link_health` in the CLI is where a live check would go, and it is not
    implemented, because pretending to have checked a URL one cannot reach is the failure this
    whole module is written against.
    """
    out: list[dict[str, Any]] = []
    directory = path.parent
    for link in onpage.extract_links(markup):
        if link["kind"] != "internal":
            continue
        target = link["url"].split("#", 1)[0]
        if not target:
            continue
        if target.startswith("/"):
            # Root-relative is a site-generator concern, not a broken link; report it once, softly.
            out.append(
                _finding(
                    "root_relative_link",
                    SEVERITY_INFO,
                    f"Root-relative link `{target}` only resolves once the site is deployed.",
                    path=path.name,
                    line=link["line"],
                )
            )
            continue
        candidate = (directory / unquote(target)).resolve()
        if not candidate.exists():
            out.append(
                _finding(
                    "broken_internal_link",
                    SEVERITY_BLOCKER,
                    f"Internal link target does not exist: {target}",
                    path=path.name,
                    line=link["line"],
                )
            )
    return out


def _jsonld_findings(
    block: Mapping[str, Any], name: str, markup: str, *, base_url: str
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if str(block.get("@type") or "") != "NewsArticle":
        out.append(
            _finding(
                "jsonld_type",
                SEVERITY_WARNING,
                f"JSON-LD @type is `{block.get('@type')}`, not NewsArticle.",
                path=name,
            )
        )
    if not block.get("@context"):
        out.append(
            _finding("jsonld_context", SEVERITY_WARNING, "JSON-LD has no @context.", path=name)
        )
    for key in ("headline", "datePublished", "url"):
        if not block.get(key):
            out.append(
                _finding(
                    "jsonld_field",
                    SEVERITY_WARNING if key != "url" else SEVERITY_BLOCKER,
                    f"JSON-LD is missing `{key}`.",
                    path=name,
                )
            )
    url = str(block.get("url") or "")
    if url and base_url and not url.startswith(base_url.rstrip("/")):
        out.append(
            _finding(
                "jsonld_url_base",
                SEVERITY_BLOCKER,
                f"JSON-LD url `{url}` is not under the configured site `{base_url}` — the block"
                " would describe a page that does not exist here.",
                path=name,
            )
        )
    published = str(block.get("datePublished") or "")
    if published and not re.match(r"^\d{4}-\d{2}-\d{2}", published):
        out.append(
            _finding(
                "jsonld_date",
                SEVERITY_WARNING,
                f"`datePublished` is not an ISO date: {published}",
                path=name,
            )
        )
    return out


def _line_of(text: str, needle: str) -> int:
    index = (text or "").find(needle)
    return text[:index].count("\n") + 1 if index >= 0 else 0


# -- the directory ---------------------------------------------------------


def audit_exports(
    exports_dir: Path | str,
    *,
    base_url: str = "",
    briefs: Sequence[Mapping[str, Any]] = (),
    include_indexes: bool = False,
) -> dict[str, Any]:
    """Audit every exported brief file, plus `sitemap.xml` and `feed.xml` against the files.

    ``briefs`` is optional context: when the caller passes the published rows, a file on disk
    with no live brief (a rejection that failed to clean up) and a published brief with no file
    (an export that never ran) both become findings instead of staying invisible.
    """
    root = Path(exports_dir)
    if not root.is_dir():
        return {
            "exports_root": str(root),
            "files_checked": 0,
            "findings": [
                _finding("missing_exports", SEVERITY_BLOCKER, f"No export directory at {root}")
            ],
            "summary": {"blockers": 1, "warnings": 0, "info": 0, "by_code": {}},
            "ok": False,
        }

    files = sorted(p for p in root.glob("*.md") if include_indexes or not p.name.startswith("index"))
    findings: list[dict[str, Any]] = []
    for path in files:
        findings.extend(audit_file(path, base_url=base_url))

    slugs: dict[str, list[str]] = {}
    for path in files:
        fields, _ = split_front_matter(path.read_text(encoding="utf-8", errors="replace"))
        slug = fields.get("seo_slug", "")
        if slug:
            slugs.setdefault(slug, []).append(path.name)

    findings.extend(_duplicate_findings(slugs, root=root))
    findings.extend(_sitemap_findings(root, files, base_url=base_url))
    findings.extend(_feed_findings(root, files))
    findings.extend(_orphan_findings(root, files, briefs))

    counts = {
        "blockers": sum(1 for f in findings if f["severity"] == SEVERITY_BLOCKER),
        "warnings": sum(1 for f in findings if f["severity"] == SEVERITY_WARNING),
        "info": sum(1 for f in findings if f["severity"] == SEVERITY_INFO),
        "by_code": onpage.findings_by_code(findings),
    }
    return {
        "exports_root": str(root),
        "files_checked": len(files),
        "findings": findings,
        "summary": counts,
        "ok": counts["blockers"] == 0,
    }


def _duplicate_findings(slugs: Mapping[str, Sequence[str]], *, root: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for slug, names in sorted(slugs.items()):
        if len(names) < 2:
            continue
        out.append(
            _finding(
                "duplicate_slug",
                SEVERITY_BLOCKER,
                f"{len(names)} exported pages share the slug `{slug}`: "
                + ", ".join(names[:6])
                + ("" if len(names) <= 6 else f" (+{len(names) - 6} more)"),
                path=str(root),
                value=slug,
            )
        )
    return out


def _sitemap_findings(
    root: Path, files: Sequence[Path], *, base_url: str
) -> list[dict[str, Any]]:
    path = root / "sitemap.xml"
    if not path.is_file():
        return [
            _finding(
                "sitemap_missing",
                SEVERITY_BLOCKER,
                "No sitemap.xml in the export directory.",
                path=str(root),
            )
        ]
    xml = path.read_text(encoding="utf-8", errors="replace")
    entries = parse_sitemap(xml)
    if not entries:
        # A sitemap with no entries next to pages that exist is the blocker. With nothing exported
        # it is not a contradiction — a fresh install writes an empty sitemap before it writes its
        # first brief — and reporting one would send the owner looking for a problem that isn't
        # there, so the finding waits until there are files to compare against.
        if not files:
            return []
        return [
            _finding(
                "sitemap_unreadable",
                SEVERITY_BLOCKER,
                "sitemap.xml exists but contains no <url> entries.",
                path=path.name,
            )
        ]
    listed = {entry["loc"] for entry in entries}
    out: list[dict[str, Any]] = []
    base = str(base_url or "").rstrip("/")
    for file in files:
        if not base:
            break
        expected = f"{base}/brief/{quote(file.name)}"
        if expected not in listed:
            out.append(
                _finding(
                    "sitemap_missing_entry",
                    SEVERITY_WARNING,
                    f"{file.name} is exported but not listed in sitemap.xml.",
                    path=path.name,
                    value=file.name,
                )
            )
    for entry in entries:
        loc = entry["loc"]
        name = unquote(loc.rsplit("/", 1)[-1])
        if name and not (root / name).is_file():
            out.append(
                _finding(
                    "sitemap_dead_entry",
                    SEVERITY_BLOCKER,
                    f"sitemap.xml lists {loc}, which is not in the export directory.",
                    path=path.name,
                    value=loc,
                )
            )
    if not base:
        out.append(
            _finding(
                "sitemap_relative_urls",
                SEVERITY_WARNING,
                "No site base URL configured, so sitemap locations cannot be checked against the"
                " deployed host.",
                path=path.name,
            )
        )
    return out


def _feed_findings(root: Path, files: Sequence[Path]) -> list[dict[str, Any]]:
    path = root / "feed.xml"
    if not path.is_file():
        return [
            _finding("feed_missing", SEVERITY_INFO, "No feed.xml in the export directory.", path=str(root))
        ]
    xml = path.read_text(encoding="utf-8", errors="replace")
    out: list[dict[str, Any]] = []
    for link in re.findall(r"<link>(.*?)</link>", xml, re.S)[1:]:
        name = unquote(link.strip().rsplit("/", 1)[-1])
        if name.endswith(".md") and not (root / name).is_file():
            out.append(
                _finding(
                    "feed_dead_item",
                    SEVERITY_BLOCKER,
                    f"feed.xml points at {name}, which is not in the export directory.",
                    path=path.name,
                    value=link.strip(),
                )
            )
    return out


def _orphan_findings(
    root: Path, files: Sequence[Path], briefs: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Files with no live brief, and published briefs with no file.

    Only runs when the caller supplies the rows: without them this check would have to guess
    what "published" means from filenames, which is the kind of guess that produces false
    alarms and trains the owner to ignore the audit.
    """
    if not briefs:
        return []
    out: list[dict[str, Any]] = []
    names = {p.name for p in files}
    expected: dict[str, str] = {}
    for row in briefs:
        brief_id = str(row.get("brief_id") or "")
        if not brief_id:
            continue
        matches = {name for name in names if brief_id in name}
        if not matches:
            expected[brief_id] = str(row.get("headline") or "")
    for brief_id, headline in sorted(expected.items()):
        out.append(
            _finding(
                "export_missing",
                SEVERITY_BLOCKER,
                f"Published brief {brief_id} (“{headline}”) has no exported file.",
                path=str(root),
                value=brief_id,
            )
        )
    for path in files:
        fields, _ = split_front_matter(path.read_text(encoding="utf-8", errors="replace"))
        brief_id = fields.get("brief_id", "")
        if brief_id and not any(str(row.get("brief_id")) == brief_id for row in briefs):
            out.append(
                _finding(
                    "stale_export",
                    SEVERITY_WARNING,
                    f"{path.name} carries brief_id {brief_id}, which is not in the published set.",
                    path=path.name,
                    value=brief_id,
                )
            )
    return out


# -- duplicates across the ledger -----------------------------------------


def duplicate_slugs(rows: Iterable[Mapping[str, Any]], *, key: str = "slug") -> list[dict[str, Any]]:
    """Slug collisions across stored SEO records — the second half of the acceptance test.

    Takes rows rather than a connection so the same function serves the CLI, the panel and a
    unit test, and so it can be pointed at anything shaped like `{slug, item_id}`.
    """
    groups: dict[str, list[str]] = {}
    for row in rows:
        slug = str(row.get(key) or "").strip()
        if not slug:
            continue
        ident = str(row.get("item_id") or row.get("brief_id") or row.get("id") or "")
        groups.setdefault(slug, []).append(ident)
    return [
        {"slug": slug, "owners": sorted(owners), "count": len(owners)}
        for slug, owners in sorted(groups.items())
        if len(owners) > 1
    ]


def json_ready(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)
