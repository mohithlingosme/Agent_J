"""Extract the legal identifiers a piece of writing claims, and check them against what
this machine actually stored.

The rule this exists for: *never invent a judgment, section, case citation, URL or quote*.
A validator on one laptop cannot prove that ``(2024) 3 SCR 456`` is a real citation. What it
**can** prove, deterministically and for free, is whether the string appears anywhere in the
source material the brief was written from. So every finding here is phrased as what was
observed — ``unmatched``: *not present in the stored sources* — and never as ``false``. An
absent citation is a reason to look before publishing; it is not a claim about the world.

What counts as an identifier, and what happens when it cannot be found:

=========================== ================== ==================================
Kind                        Severity           Why
=========================== ================== ==================================
``url``                     fabrication risk   A link is the one identifier a reader
                                               will click, so an invented one is the
                                               most expensive mistake available.
``reported_citation``       fabrication risk   Volume/reporter/page is a precise claim.
``case_name``               fabrication risk   "X v. Y" asserts a case exists.
``statutory_provision``     fabrication risk   "Article 137" asserts a numbered provision.
``law_name``                fabrication risk   Names a statute or instrument.
``quote``                   fabrication risk   Words inside quotation marks are claimed
                                               verbatim; a paraphrase in quotes is a
                                               fabrication even when the sense is right.
``court``                   review             "the Supreme Court" is usually a real
                                               institution referred to loosely.
=========================== ================== ==================================

Known limits, stated rather than hidden:

* **Only this corpus.** An identifier sourced from a page that was never stored reads
  ``unmatched``. That is why the report prints the corpus it checked against, and why an
  empty corpus yields ``unchecked`` findings rather than blockers — absence of evidence is
  not evidence of invention.
* **Only English-language Indian-style citation patterns.** Foreign neutral citations, SCOTUS
  reporter strings and non-Latin scripts are not extracted. A missed identifier is a false
  negative, and the module says so instead of pretending to coverage.
* **Extraction is deliberately over-inclusive** on legal-looking text. A false alarm costs
  the owner ten seconds of review; a missed invented section costs the publication.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlsplit, urlunsplit

from lexbrief.evidence.text import (
    contains_sequence,
    fold,
    overlap,
    snippet,
    tokens,
)

KIND_URL = "url"
KIND_CASE = "case_name"
KIND_REPORT = "reported_citation"
KIND_PROVISION = "statutory_provision"
KIND_LAW = "law_name"
KIND_COURT = "court"
KIND_QUOTE = "quote"

#: Kinds whose absence from the stored sources is treated as a fabrication risk.
HARD_KINDS = frozenset(
    {KIND_URL, KIND_CASE, KIND_REPORT, KIND_PROVISION, KIND_LAW, KIND_QUOTE}
)
#: Kinds that earn a human look but never block an approval.
SOFT_KINDS = frozenset({KIND_COURT})
KINDS = HARD_KINDS | SOFT_KINDS

STATUS_GROUNDED = "grounded"
STATUS_WEAK = "weak"
STATUS_UNMATCHED = "unmatched"
#: Only used when there was nothing to check against — never a verdict on the claim.
STATUS_UNCHECKED = "unchecked"
STATUSES = (STATUS_GROUNDED, STATUS_WEAK, STATUS_UNMATCHED, STATUS_UNCHECKED)

VERDICT_CLEAN = "clean"
VERDICT_REVIEW = "review"
VERDICT_BLOCKED = "blocked"

_MAX_TEXT = 300
_MIN_QUOTE_WORDS = 3

_REPORTERS = (
    "SCC", "SCR", "CrLJ", "CriLJ", "CLT", "ITR", "AITC", "ILR", "MJI", "KAR",
    "CAD", "CPC", "CP", "CPR", "LT", "LJ", "AC", "All ER", "IC", "TLN", "BOMCR",
)

_COURT_PATTERNS = (
    r"Supreme Court of India",
    r"Supreme Court of the United States",
    r"Privy Council",
    r"National Company Law (?:Tribunal|Appellate Tribunal)",
    r"(?:[A-Z][a-z]+ )?High Court",
    r"Calcutta High Court|Bombay High Court|Delhi High Court|Madras High Court",
    r"[A-Z][a-z]+ District Court",
    r"Supreme Court",
)

#: Bare statutory abbreviations that appear in Indian legal copy. Deliberately a closed
#: list: regulators (SEBI, RBI, MCA) are parties, not provisions, and are not treated here.
_STATUTE_ABBREVIATIONS = (
    "IPC", "Indian Penal Code", "CrPC", "Cr.P.C.", "BNSS", "BNS", "Nyaya Sanhita",
    "NI Act", "Negotiable Instruments Act", "RERA", "PMLA", "FEMA", "SARFAESI",
    "IT Act", "Information Technology Act", "NDPS", "LACC", "MMS Act", "TOMC Act",
    " Companies Act", "Partnership Act", "Arbitration Act", "Contempt of Courts Act",
)

_URL_RE = re.compile(r"""https?://[^\s"'<>()\[\]{}]+""")
#: Two patterns rather than one. Straight ``'`` is deliberately not a delimiter: an apostrophe
#: pair ("didn't … they won't") would otherwise read as a quotation, and a validator that
#: invents quote findings is worse than one that misses a phrase quoted in plain ASCII marks.
#: Inside a curly-single span a ``’`` followed by a letter is an apostrophe, not the closing
#: mark — "‘We urge Unity’s board … stakeholders,’" is one quote, and reading it as the
#: thirteen-character quote "We urge Unity" would flag a real quotation as fabricated.
_QUOTE_PATTERNS = (
    re.compile(r"[“\"]([^“”\"]{12,400})[”\"]"),
    re.compile(r"‘((?:[^‘”]|’(?=\w)){12,400}?)’(?!\w)"),
)
#: One word of a cause title. Every party is written capitalised, and that is what makes a
#: cause title findable at all: a class that also accepted lower case let the match start at any
#: earlier capital and swallow the prose in between — "... the Bombay High Court on Tuesday in
#: Rural Machinery Ltd v. Kiran Steels Pvt Ltd" — and then be thrown away for not being a name.
#: The optional brackets carry the "(P)" of "ArcelorMittal India (P) Ltd"; a bracketed number is
#: excluded by requiring a letter, so "(2024) 3 SCR 456" is a citation rather than a party.
_PARTY_TOKEN = r"(?:\(?[A-Z][A-Za-z0-9.&'’\-/]*\)?)"
#: Lowercase words that legitimately sit inside a party name ("Union **of** India").
_PARTY_JOIN = r"(?:and|of|the|for|versus|&)"
_PARTY = (
    _PARTY_TOKEN
    + r"(?:\s+(?:"
    + _PARTY_TOKEN
    + r"|"
    + _PARTY_JOIN
    + r"\s+"
    + _PARTY_TOKEN
    + r")){0,6}"
)
#: Words that begin a sentence far more often than they begin a party name. Left unblocked,
#: "In Pegasus Airways Ltd. vs. Airport Authority of India" reads as a cause title starting with
#: "In", which :func:`_looks_like_a_name` then rejects — and because the scan resumes *after* a
#: finished match, the real title on the same line is never retried.
_PARTY_LEAD_BLOCKS = ("The", "A", "An", "In", "On", "Of", "For", "And", "At", "To", "By", "As",
                      "Or", "Vs", "V", "Their", "This", "That", "These", "Those")
_CASE_RE = re.compile(
    r"\b(?!" + "|".join(lead + r"\b" for lead in _PARTY_LEAD_BLOCKS) + r")(?P<lhs>" + _PARTY + r")"
    r"\s+(?P<v>v(?:s?|ersus)?)\.?\s+"
    r"(?P<rhs>" + _PARTY + r")"
    # Where a cause title stops: the punctuation that follows one, the year in brackets that
    # reports it ("Rural Machinery Ltd v. Kiran Steels Pvt Ltd (2024) 3 SCR 456"), or simply the
    # verb that resumes the sentence ("Union of India v. State of Maharashtra was referred").
    # Requiring closing punctuation alone meant the two commonest written forms were never
    # extracted at all.
    r"(?=\s*(?:[,.;:)\(\[\n]|$|\s))"
)
_REPORT_RE = re.compile(
    r"""(?P<booked>[\(\[]\s*(?P<year1>(?:19|20)\d{2})\s*[\)\]]\s*\d{1,3}\s+"""
    r"""(?P<rep1>%(reporters)s)\b\.?\s*(?P<page1>\d{1,7})?)"""
    r"""|\bAIR\s*(?P<year2>(?:19|20)\d{2})\s+(?P<acourt>[A-Z][A-Za-z.&]{1,12})\s+"""
    r"""(?P<page2>\d{1,6})\b"""
    r"""|\b(?P<vol3>\d{1,3})\s+(?P<rep3>SCC|SCR)\s+(?P<page3>\d{2,7})\b"""
    % {"reporters": "|".join(_REPORTERS)},
    re.VERBOSE,
)
_PROVISION_WORD = (
    r"sections?|sec\.|s\.(?=\s*\d)|articles?|art\.|rules?|paragraphs?|paras?\.|clauses?|"
    r"schedules?|regs?\.|regulations?"
)
_PROVISION_RE = re.compile(
    r"\b(?P<word>%s)\s*(?P<num>\d{1,4}[A-Za-z]?)"
    r"(?P<sub>(?:\s*[\(\[]\s*(?:\d{1,2}|[a-z]{1,2}|[ivx]{1,5})\s*[\)\]]){0,3})"
    # A run of numbers under one provision word ("Sections 302 and 306", "paragraphs 3, 4 and
    # 5"). Each of them is a separate assertion about a numbered part of an instrument, so the
    # checker has to see each of them: reading only the first would let an invented second
    # section pass unnoticed, which is the exact failure this module exists to catch.
    r"(?P<extra>(?:\s*(?:,|;|&|\band\b|\bor\b|\bto\b)\s*\d{1,4}[A-Za-z]?){0,6})?"
    r"(?:\s+(?:of|under|in|read\s+with|with|for|to)\s+(?P<law>the\s+[^.,;)']{2,70}|[A-Z][^.,;)']{2,70}))?"
    % _PROVISION_WORD,
    re.I,
)
#: A statute's words, and the two lowercase connectors that sit inside a real title
#: ("Arbitration **and** Conciliation Act", "Negotiable Instruments **of**…" never, but
#: "Code **of** Civil Procedure" always). Without them the name below was read as
#: "Conciliation Act", which is not an instrument anybody can look up.
_NAME_WORD = r"[A-Z][A-Za-z&'’()\.\-]+"
_LAW_RE = re.compile(
    r"\b(?P<name>" + _NAME_WORD + r"(?:\s+(?:" + _NAME_WORD + r"|\band\b|\bof\b)){0,6}\s+"
    r"(?:Act|Code|Ordinance|Treaty|Constitution|Regulations|Rules|Framework|Policy|Amendment"
    r"|Sanhita|Sanhhita))"
    r"(?:,?\s*(?P<year>(?:19|20)\d{2}))?"
)
_ABBREV_RE = re.compile(
    r"\b(?P<name>%s)\b"
    % "|".join(re.escape(abbrev.strip()) for abbrev in _STATUTE_ABBREVIATIONS),
)
_COURT_RE = re.compile(r"\b(?P<name>%s)\b" % "|".join(_COURT_PATTERNS))
_SECTIONISH_SUFFIX_RE = re.compile(r"^\d{1,4}[A-Za-z]?$")
#: The numbers listed after the first one in "Sections 302, 306 and 411".
_EXTRA_NUMBER_RE = re.compile(r"\d{1,4}[A-Za-z]?")


@dataclass(frozen=True)
class Identifier:
    """One legal claim found in the text, with the parsed parts needed to check it.

    ``parts["strong"]`` decides whether an absence blocks an approval. Every kind starts out
    strong except :data:`KIND_LAW`, where prose in a title-cased headline ("Trump Admits
    Deportation Policy") and a real instrument ("Negotiable Instruments Act, 1881") look
    identical to a regex. A law name therefore counts as strong only when it carries a year,
    matches the closed abbreviation list, or ends in a word that only an instrument ends in —
    otherwise it is reported for review but never blocks, because a gate that fires on ordinary
    prose gets clicked through, and then it protects nothing.
    """

    kind: str
    text: str
    origin: str = ""
    parts: Mapping[str, str] = field(default_factory=dict)

    @property
    def strong(self) -> bool:
        return self.kind in HARD_KINDS and bool(self.parts.get("strong", True))

    @property
    def severity(self) -> str:
        return "fabrication_risk" if self.strong else "review"

    @property
    def blocked_by_default(self) -> bool:
        return self.strong

    def key(self) -> str:
        return fold(self.text)


@dataclass
class Corpus:
    """Everything this machine holds that a claim can be checked against."""

    folded: str
    token_list: list[str]
    urls: set[str]
    units: list[dict[str, Any]]

    @property
    def empty(self) -> bool:
        return not self.folded.strip() and not self.urls

    @property
    def chars(self) -> int:
        return len(self.folded)

    def summary(self) -> dict[str, Any]:
        return {
            "units": len(self.units),
            "chars": self.chars,
            "urls": len(self.urls),
            "empty": self.empty,
            "labels": [str(unit.get("label") or "") for unit in self.units][:12],
        }


def normalise_url(value: str) -> str:
    """Compare-ready form of a URL: lowercase host, no ``www.``, no trailing slash."""
    raw = str(value or "").strip().rstrip(").,;'\"")
    if not raw:
        return ""
    parts = urlsplit(raw if re.match(r"^https?://", raw, re.I) else f"https://{raw}")
    host = (parts.netloc or "").lower().removeprefix("www.")
    path = (parts.path or "").rstrip("/")
    return urlunsplit((parts.scheme.lower() or "https", host, path, parts.query, ""))


def build_corpus(
    sources: Iterable[Mapping[str, Any]] | None = None,
    citations: Iterable[Mapping[str, Any]] | None = None,
) -> Corpus:
    """Flatten stored articles and citation rows into one comparable body of text.

    Only text that already exists on this machine goes in. Titles and URLs count — an
    identifier that appears in a headline of a stored source is grounded — but a source with
    no body still contributes less than one with it, which the report shows as a corpus size.
    """
    chunks: list[str] = []
    urls: set[str] = set()
    units: list[dict[str, Any]] = []
    for index, source in enumerate(sources or []):
        row = dict(source)
        label = str(row.get("label") or f"source {index + 1}")
        text = str(row.get("text") or row.get("cleaned_text") or "")
        title = str(row.get("title") or "")
        summary = str(row.get("summary") or "")
        chunks.append(" ".join((title, summary, text)))
        for candidate in (row.get("url"), row.get("canonical_url")):
            normalised = normalise_url(str(candidate or ""))
            if normalised:
                urls.add(normalised)
        units.append(
            {
                "label": label,
                "chars": len(fold(" ".join((title, summary, text)))),
                "url": normalise_url(str(row.get("url") or "")),
            }
        )
    for index, citation in enumerate(citations or []):
        row = dict(citation)
        label = str(row.get("label") or f"citation {index + 1}")
        text = " ".join(
            str(row.get(key) or "") for key in ("title", "quote", "locator", "publisher")
        )
        chunks.append(text)
        normalised = normalise_url(str(row.get("url") or ""))
        if normalised:
            urls.add(normalised)
        units.append({"label": label, "chars": len(fold(text)), "url": normalised})
    joined = fold("\n".join(chunks))
    return Corpus(
        folded=joined, token_list=tokens(joined), urls=urls, units=units
    )


# -- extraction ------------------------------------------------------------


def extract(text: str, *, origin: str = "") -> list[Identifier]:
    """Every legal identifier claimed by one block of prose, deduplicated."""
    raw = str(text or "")
    found: list[Identifier] = []
    for match in _URL_RE.finditer(raw):
        found.append(Identifier(KIND_URL, match.group(0).rstrip(".,;:'”\""), origin))
    for pattern in _QUOTE_PATTERNS:
        for match in pattern.finditer(raw):
            body = match.group(1).strip()
            if len(tokens(body)) >= _MIN_QUOTE_WORDS:
                found.append(Identifier(KIND_QUOTE, body, origin))
    for match in _REPORT_RE.finditer(raw):
        booked = (match.group("booked") or "").strip()
        value = booked or match.group(0).strip()
        if not value:
            continue
        found.append(
            Identifier(
                KIND_REPORT,
                value,
                origin,
                {
                    "reporter": match.group("rep1") or match.group("rep3") or "",
                    "year": match.group("year1") or match.group("year2") or "",
                    "page": match.group("page1") or match.group("page2") or match.group("page3") or "",
                },
            )
        )
    for match in _CASE_RE.finditer(raw):
        lhs = match.group("lhs").strip()
        rhs = _trim_reporter_tail(match.group("rhs").strip())
        if _looks_like_a_name(lhs) and _looks_like_a_name(rhs):
            found.append(
                Identifier(
                    KIND_CASE,
                    f"{lhs} {match.group('v')} {rhs}",
                    origin,
                    {"petitioner": lhs, "respondent": rhs},
                )
            )
    for match in _PROVISION_RE.finditer(raw):
        word = match.group("word").strip().rstrip(".")
        sub = (match.group("sub") or "").strip()
        law = _trim_law_phrase(match.group("law") or "")
        if not _provision_word_is_real(word):
            continue
        numbers = [match.group("num")]
        numbers.extend(_EXTRA_NUMBER_RE.findall(match.group("extra") or ""))
        for number in numbers:
            if _looks_like_a_year(number) and not law:
                # "Rules 2015" is a year, not a numbered provision; without an instrument named
                # after it there is nothing here to check, and calling it one would be noise.
                continue
            # Rebuilt from the parts rather than ``match.group(0)``, because the instrument phrase
            # is trimmed and the whole match would show the reader prose that is not part of the
            # citation.
            text = f"{word} {number}{' ' + sub if sub else ''}{' of ' + law if law else ''}"
            found.append(
                Identifier(
                    KIND_PROVISION,
                    text,
                    origin,
                    {"word": word, "number": number, "law": law, "sub": sub},
                )
            )
    for pattern, kind in ((_LAW_RE, KIND_LAW), (_ABBREV_RE, KIND_LAW)):
        for match in pattern.finditer(raw):
            name = match.group("name").strip().rstrip(".,;")
            if not _law_name_is_real(name):
                continue
            year = (match.groupdict().get("year") or "").strip()
            strong = bool(year) or _is_abbreviation(name) or _names_an_instrument(name)
            found.append(
                Identifier(
                    kind,
                    f"{name}, {year}" if year else name,
                    origin,
                    {"name": name, "year": year, "strong": "1" if strong else ""},
                )
            )
    for match in _COURT_RE.finditer(raw):
        found.append(
            Identifier(KIND_COURT, match.group("name").strip(), origin,
                       {"name": match.group("name").strip()})
        )
    return _dedupe(found)


#: Words that name a numbered part of an instrument. Deliberately excludes "order" and
#: "head", which are verbs and common nouns in court copy about as often as they are
#: provisions, and a validator that cries wolf trains its reader to ignore it.
_PROVISION_WORDS = frozenset(
    {
        "s", "s.", "sec", "sec.", "section", "sections",
        "art", "art.", "article", "articles",
        "reg", "reg.", "rule", "rules", "regulation", "regulations",
        "para", "para.", "paragraph", "paragraphs", "clause", "clauses",
        "schedule", "schedules",
    }
)

#: Instrument keywords bare enough to need a name in front of them.
_GENERIC_LAW_WORDS = frozenset(
    {"rules", "regulations", "policy", "policies", "framework", "amendment"}
)

#: Keywords only an enacted instrument ends with. A name closing on one of these is a citation
#: of a document, not a description of a stance.
_INSTRUMENT_WORDS = frozenset(
    {"act", "code", "ordinance", "treaty", "constitution", "regulations", "rules",
     "sanhita", "sanhhita"}
)

#: Words that get capitalised for a reason that has nothing to do with a statute. "March
#: Regulations" and "Monday Ordinance" are prose about when, and a gate that reports them as
#: unnamed instruments spends the owner's attention for nothing.
_DATE_WORDS = frozenset(
    {
        "january", "february", "march", "april", "may", "june", "july", "august",
        "september", "october", "november", "december", "monday", "tuesday", "wednesday",
        "thursday", "friday", "saturday", "sunday", "first", "second", "third", "fourth",
        "fifth", "next", "last", "this",
    }
)


def _names_an_instrument(name: str) -> bool:
    last = str(name or "").strip().rstrip(",.").split()[-1].casefold() if name else ""
    return last in _INSTRUMENT_WORDS


#: Where a provision's instrument phrase is allowed to stop. Wider than
#: :data:`_INSTRUMENT_WORDS`, which decides whether a law name is *strong* enough to block: this
#: one only decides where to stop reading a phrase, so being generous costs a truncated
#: identifier, never a false alarm.
_INSTRUMENT_ENDINGS = _INSTRUMENT_WORDS | frozenset(
    {
        "policy", "framework", "amendment", "order", "orders", "schedule", "schedules",
        "part", "chapter", "guidelines", "circular", "notification", "norms", "bill",
        "contract", "agreement", "statute", "sanhhita", "sanahita", "nyaya", "dastavez",
    }
)

#: How many words a provision may name its instrument with. "Section 14 of the Act" is a
#: citation; "Section 14 of the Act applies and cited the Delhi High Court" is the rest of the
#: sentence, and a report that shows the owner the second one teaches them to ignore the first.
_PROVISION_LAW_MAX_WORDS = 4

#: Lowercase words that legitimately sit inside an instrument name ("Arbitration **and**
#: Conciliation Act", "**of**" between an institution and its subject). Anything else written in
#: lower case ends the name and starts the sentence, which is what makes a verb like "were" a
#: reliable cut point without needing a list of verbs.
_LAW_PHRASE_CONNECTORS = frozenset(
    {"of", "and", "to", "in", "for", "under", "upon", "against", "with"}
)


def _trim_law_phrase(raw: str) -> str:
    """Cut a provision's trailing instrument phrase at the instrument, not at the sentence.

    Truncating to four words is the fallback, not the rule: the phrase normally ends at a word
    that only an instrument ends at, or where the prose resumes in lower case. Both matter for
    more than tidiness — ``law`` is a lookup key, and "the IPC were pressed" never appears in a
    source, so an untrimmed phrase turns a findable citation into a weak finding.
    """
    words = [word.strip(".,;:\"'”") for word in str(raw or "").split()]
    words = [word for word in words if word]
    if not words:
        return ""
    leading = words[0].casefold() == "the"
    body = words[1:] if leading else words
    kept: list[str] = []
    for word in body[:_PROVISION_LAW_MAX_WORDS]:
        lower = word.casefold()
        if kept and word.islower() and lower not in _LAW_PHRASE_CONNECTORS:
            if lower not in _INSTRUMENT_ENDINGS:
                break
        kept.append(word)
        if lower in _INSTRUMENT_ENDINGS:
            break
    text = " ".join(kept)
    return f"the {text}" if leading and text else text


def _provision_word_is_real(word: str) -> bool:
    """Whether the captured word really names a provision."""
    cleaned = str(word or "").strip().casefold()
    if cleaned in _PROVISION_WORDS:
        return True
    return bool(re.fullmatch(r"(s|sec|art|reg|para)\.?", cleaned))


def _looks_like_a_year(number: str) -> bool:
    return bool(re.fullmatch(r"(?:19|20)\d{2}[A-Za-z]?", str(number or "")))


def _law_name_is_real(name: str) -> bool:
    """Reject the ways the statute regex over-fires.

    A bare "Rules" or "Policy" is not a named instrument, and "March Regulations" is a date plus
    a noun. What is left has to read like something a lawyer would cite: a name plus a keyword,
    or a known abbreviation. A place name is not filtered, because "Delhi Transport Corporation
    Rules" and "the Delhi survey" both begin the same way — so a capitalised place can still
    produce a law name, and the strong/review split below is what keeps that from blocking.
    """
    cleaned = str(name or "").strip()
    words = [word.strip(".,()’'\"") for word in cleaned.split()]
    words = [word for word in words if word]
    if not words:
        return False
    last = words[-1].casefold()
    if last in _GENERIC_LAW_WORDS and len(words) < 2:
        return False
    if len(words) == 2 and words[0].casefold() in _DATE_WORDS:
        return False  # "March Regulations", "Monday Ordinance" — prose about when, not a title
    if len(words) == 1 and not _is_abbreviation(cleaned):
        return False
    return len(tokens(cleaned)) >= 2 or _is_abbreviation(cleaned)


def _is_abbreviation(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Z][A-Z.&]{1,8}", name.strip())) or "." in name


#: Short all-caps tokens that belong to the citation following a cause title rather than to the
#: party itself ("…v. Bakerub T. Sharma AIR 1996 SC 2473"), which the party pattern would
#: otherwise read as part of the name.
_REPORTER_TAIL_WORDS = frozenset(_REPORTERS) | {"AIR", "SC", "HC", "IT", "NCLT", "NCLAT"}


def _trim_reporter_tail(name: str) -> str:
    words = str(name or "").split()
    while words and words[-1].strip(".()").upper() in _REPORTER_TAIL_WORDS:
        words = words[:-1]
    return " ".join(words)


def _looks_like_a_name(value: str) -> bool:
    """Reject the two ways the case regex most often over-fires.

    A party must contain a substantial word and must not be a sentence fragment that merely
    begins with a capital (a leading article, or a month/day, is the usual culprit).
    """
    words = [word for word in str(value or "").split() if word.strip(".,&'’-")]
    if not words:
        return False
    if len(words) > 6:
        return False
    lowered = [word.casefold() for word in words]
    if lowered[0] in {"the", "a", "an", "and", "of", "in", "on", "for", "v"}:
        return False
    return any(len(word) >= 3 for word in lowered)


# -- grounding -------------------------------------------------------------


def ground(identifier: Identifier, corpus: Corpus) -> dict[str, Any]:
    """One finding: what the text claims, and whether the stored sources carry it."""
    key = identifier.key()
    finding: dict[str, Any] = {
        "kind": identifier.kind,
        "text": identifier.text[:_MAX_TEXT],
        "origin": identifier.origin,
        "severity": identifier.severity,
        "strong": identifier.strong,
        "status": STATUS_UNCHECKED if corpus.empty else STATUS_UNMATCHED,
        "method": "",
        "note": "",
        "snippet": "",
    }
    if corpus.empty:
        finding["note"] = (
            "nothing was stored for this piece, so this identifier could not be compared "
            "against a source"
        )
        return finding

    if key and key in corpus.folded:
        finding["status"] = STATUS_GROUNDED
        finding["method"] = "exact-text"
        finding["snippet"] = snippet(corpus.folded, key)
        return finding

    handler = {
        KIND_URL: _ground_url,
        KIND_CASE: _ground_case,
        KIND_REPORT: _ground_report,
        KIND_PROVISION: _ground_provision,
        KIND_LAW: _ground_name,
        KIND_COURT: _ground_name,
        KIND_QUOTE: _ground_quote,
    }.get(identifier.kind, _ground_default)
    handler(identifier, corpus, finding)
    if finding["status"] == STATUS_GROUNDED and not finding["snippet"]:
        finding["snippet"] = snippet(corpus.folded, identifier.text)
    return finding


def _ground_url(identifier: Identifier, corpus: Corpus, finding: dict[str, Any]) -> None:
    target = normalise_url(identifier.text)
    if target and target in corpus.urls:
        finding["status"] = STATUS_GROUNDED
        finding["method"] = "stored-url"
        finding["snippet"] = target
        return
    path = urlsplit(target).path.strip("/")
    if path and any(path == urlsplit(url).path.strip("/") for url in corpus.urls):
        finding["status"] = STATUS_GROUNDED
        finding["method"] = "stored-url-path"
        finding["snippet"] = target
        return
    host = urlsplit(target).netloc
    if host and host in corpus.folded:
        finding["status"] = STATUS_WEAK
        finding["method"] = "host-only"
        finding["note"] = (
            "the site is mentioned but this exact address is not among the stored URLs; "
            "open it and confirm before publishing"
        )
        return
    finding["note"] = "no stored source or citation carries this address"


def _ground_case(identifier: Identifier, corpus: Corpus, finding: dict[str, Any]) -> None:
    petitioner = str(identifier.parts.get("petitioner") or "")
    respondent = str(identifier.parts.get("respondent") or "")
    left = significant_presence(petitioner, corpus)
    right = significant_presence(respondent, corpus)
    # The whole title, not the petitioner alone: "Rural Machinery Ltd v. Anvil Heavy Industries"
    # has a real left side and an invented right one, and clearing it because the first half
    # matched is precisely how a fabricated respondent reaches print.
    if contains_sequence(corpus.token_list, tokens(identifier.text)):
        finding["status"] = STATUS_GROUNDED
        finding["method"] = "party-sequence"
        return
    if left and right:
        finding["status"] = STATUS_GROUNDED
        finding["method"] = "both-parties"
        return
    if left or right:
        finding["status"] = STATUS_WEAK
        finding["method"] = "one-party"
        finding["note"] = (
            "only one side of this cause title appears in the stored sources; the pairing is "
            "unverified"
        )
        return
    finding["note"] = "neither party in this cause title appears in the stored sources"


def _ground_report(identifier: Identifier, corpus: Corpus, finding: dict[str, Any]) -> None:
    reporter = str(identifier.parts.get("reporter") or "")
    numbers = re.findall(r"\d+", identifier.text)
    reporter_present = bool(reporter) and fold(reporter) in corpus.folded
    numbers_present = sum(1 for number in numbers if number in corpus.folded)
    if reporter_present and numbers and numbers_present == len(numbers):
        finding["status"] = STATUS_GROUNDED
        finding["method"] = "reporter-and-numbers"
        return
    if reporter_present or numbers_present:
        finding["status"] = STATUS_WEAK
        finding["method"] = "partial-citation"
        finding["note"] = (
            "the reporter or one of the numbers appears somewhere in the sources, but this "
            "full citation does not"
        )
        return
    finding["note"] = "this reported citation does not appear in the stored sources"


def _ground_provision(identifier: Identifier, corpus: Corpus, finding: dict[str, Any]) -> None:
    number = str(identifier.parts.get("number") or "")
    word = str(identifier.parts.get("word") or "")
    law = str(identifier.parts.get("law") or "")
    if word and number:
        pattern = re.compile(
            rf"{re.escape(fold(word))}[\s\-]{{0,3}}{re.escape(fold(number))}"
        )
        if pattern.search(corpus.folded):
            finding["status"] = STATUS_GROUNDED
            finding["method"] = "provision-phrase"
            finding["snippet"] = snippet(corpus.folded, f"{word} {number}")
            return
    if law and fold(law) in corpus.folded and number and number in corpus.token_list:
        finding["status"] = STATUS_GROUNDED
        finding["method"] = "law-and-number"
        return
    if number and number in corpus.token_list:
        finding["status"] = STATUS_WEAK
        finding["method"] = "number-only"
        finding["note"] = (
            f"“{number}” occurs in the sources but not attached to “{word or 'a provision'}”; "
            "the numbering is unverified"
        )
        return
    finding["note"] = "this provision does not appear in the stored sources"


def _ground_name(identifier: Identifier, corpus: Corpus, finding: dict[str, Any]) -> None:
    share = overlap(identifier.text, corpus.folded)
    wanted = {token for token in tokens(identifier.text) if len(token) >= 3}
    if wanted and all(token in corpus.folded for token in wanted):
        finding["status"] = STATUS_GROUNDED
        finding["method"] = "all-name-tokens"
        return
    if share >= 0.5:
        finding["status"] = STATUS_WEAK
        finding["method"] = "partial-name"
        finding["note"] = (
            f"about {int(share * 100)}% of this name's words appear in the sources, not the "
            "name as given"
        )
        return
    finding["note"] = "this name does not appear in the stored sources"


def _ground_quote(identifier: Identifier, corpus: Corpus, finding: dict[str, Any]) -> None:
    share = overlap(identifier.text, corpus.folded)
    if share >= 0.75:
        finding["status"] = STATUS_WEAK
        finding["method"] = "near-verbatim"
        finding["note"] = (
            "the wording is close to the sources but not verbatim; a quotation is a claim "
            "about exact words, so fix the quote or drop the quotation marks"
        )
        return
    finding["note"] = "these quoted words do not appear in the stored sources"


def _ground_default(identifier: Identifier, corpus: Corpus, finding: dict[str, Any]) -> None:
    if contains_sequence(corpus.token_list, tokens(identifier.text)):
        finding["status"] = STATUS_GROUNDED
        finding["method"] = "token-sequence"
        return
    if overlap(identifier.text, corpus.folded) >= 0.6:
        finding["status"] = STATUS_WEAK
        finding["method"] = "partial-tokens"
        return
    finding["note"] = "not present in the stored sources"


def significant_presence(value: str, corpus: Corpus) -> bool:
    """Whether every significant token of one party name occurs in the corpus."""
    wanted = {token for token in tokens(value) if len(token) >= 3}
    if not wanted:
        return False
    return all(token in corpus.folded for token in wanted)


# -- the entry point -------------------------------------------------------


def check_fields(
    fields: Mapping[str, Any] | Iterable[tuple[str, str]],
    *,
    sources: Iterable[Mapping[str, Any]] | None = None,
    citations: Iterable[Mapping[str, Any]] | None = None,
    corpus: Corpus | None = None,
) -> dict[str, Any]:
    """Validate every identifier claimed by ``fields`` against the stored material.

    ``fields`` is a mapping of label → text (headline, what_happened, key_points …); list
    values are flattened, so a caller can hand it a brief row unchanged. The returned report
    is safe to store and safe to show: it names what was found, which field it was in, how it
    was matched, and the corpus it was matched against.
    """
    pairs = _as_pairs(fields)
    identifiers: list[Identifier] = []
    for label, text in pairs:
        identifiers.extend(extract(text, origin=label))
    corpus = corpus if corpus is not None else build_corpus(sources, citations)

    findings = [ground(identifier, corpus) for identifier in identifiers]
    counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    for finding in findings:
        counts[finding["kind"]] = counts.get(finding["kind"], 0) + 1
        status_counts[finding["status"]] = status_counts.get(finding["status"], 0) + 1

    blockers = [
        finding
        for finding in findings
        if finding["status"] == STATUS_UNMATCHED
        and finding["severity"] == "fabrication_risk"
    ]
    warnings = [
        finding
        for finding in findings
        if finding["status"] == STATUS_WEAK
        or (
            finding["status"] == STATUS_UNMATCHED
            and finding["severity"] != "fabrication_risk"
        )
    ]
    unchecked = [f for f in findings if f["status"] == STATUS_UNCHECKED]
    verdict = (
        VERDICT_BLOCKED if blockers
        else VERDICT_REVIEW if (warnings or unchecked)
        else VERDICT_CLEAN
    )
    order = {STATUS_UNMATCHED: 0, STATUS_WEAK: 1, STATUS_UNCHECKED: 2, STATUS_GROUNDED: 3}
    findings.sort(key=lambda row: (order.get(row["status"], 9), row["kind"], row["origin"]))
    return {
        "verdict": verdict,
        "identifiers": len(identifiers),
        "counts": counts,
        "status_counts": status_counts,
        "blockers": blockers,
        "warnings": warnings,
        "unchecked": unchecked,
        "findings": findings,
        "corpus": corpus.summary(),
        "checked_fields": [label for label, text in pairs if str(text or "").strip()],
    }


def _as_pairs(
    fields: Mapping[str, Any] | Iterable[tuple[str, str]],
) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    items: Sequence[tuple[str, Any]]
    if isinstance(fields, Mapping):
        items = list(fields.items())
    else:
        items = [tuple(item) for item in fields]  # type: ignore[misc]
    for label, value in items:
        name = str(label or "")
        if isinstance(value, (list, tuple)):
            rows.extend((f"{name}[{index}]", str(entry)) for index, entry in enumerate(value))
        else:
            rows.append((name, str(value if value is not None else "")))
    return rows


def _dedupe(identifiers: list[Identifier]) -> list[Identifier]:
    """Keep one entry per (kind, folded text), and drop the contained ones.

    "Section 43A of the IT Act" is also a law name on its own; reporting both would inflate
    the count of things that need looking at without adding any information.
    """
    seen: dict[tuple[str, str], Identifier] = {}
    for identifier in identifiers:
        key = (identifier.kind, identifier.key())
        if not key[1]:
            continue
        existing = seen.get(key)
        if existing is None:
            seen[key] = identifier
        elif not existing.parts and identifier.parts:
            seen[key] = identifier
    kept = list(seen.values())
    result: list[Identifier] = []
    for candidate in kept:
        contained = any(
            other.kind == candidate.kind
            and other is not candidate
            and candidate.key() in other.key()
            and len(candidate.key()) < len(other.key())
            for other in kept
        )
        if not contained:
            result.append(candidate)
    return result
