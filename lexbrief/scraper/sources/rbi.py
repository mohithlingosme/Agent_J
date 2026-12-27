"""Reserve Bank of India — press releases and notifications.

Discovery: RBI's two XML feeds. The article URL carries the release id in a query
string, so this source keeps the query (``prid=``/``Id=``) during canonicalisation.

Extraction: no JSON-LD. The headline is the centred bold cell in ``.tablebg``, the
date is the right-aligned bold cell, and the body is ``.tablecontent1``. A PDF of
the same release is linked from the header and is recorded in ``attachments``.
"""

from __future__ import annotations

from lexbrief.scraper.base import SourceSpec

SOURCE = SourceSpec(
    name="rbi",
    domain="finance",
    display_name="Reserve Bank of India",
    base_url="https://www.rbi.org.in",
    kind="rss",
    notes="Press-release and notification feeds; table-based press-release pages.",
    feeds=(
        "https://www.rbi.org.in/pressreleases_rss.xml",
        "https://www.rbi.org.in/notifications_rss.xml",
    ),
    # The id lives in the query string, so these cannot anchor on ``$``.
    url_patterns=(
        r"/Scripts/BS_PressReleaseDisplay\.aspx(?:\?|$)",
        r"/Scripts/NotificationUser\.aspx(?:\?|$)",
    ),
    hosts=("rbi.org.in", "www.rbi.org.in"),
    keep_query=True,
    query_allowlist=("prid", "Id", "id"),
    title_selectors=('td[align="center"] b',),
    date_selectors=('td[align="right"] b',),
    body_selectors=(".tablecontent1", ".tablebg"),
)
