#!/usr/bin/env python3
"""
Unpaywall MCP Server for Claude Desktop

Provides Claude Desktop with tools to look up open-access availability
for scholarly articles, search by title, and export citations.

Unpaywall API docs: https://unpaywall.org/products/api
"""

import html
import os
import pathlib
import re
import unicodedata
from importlib.metadata import PackageNotFoundError, version as _installed_version
from typing import Optional
try:
    # mcp 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    # mcp 1.x
    from mcp.server.fastmcp import FastMCP
import httpx

# ── Configuration ──────────────────────────────────────────────────────────

EMAIL = os.environ.get("UNPAYWALL_EMAIL", "")
BASE_URL = "https://api.unpaywall.org/v2"

PACKAGE = "unpaywall-mcp-server"


def _checkout_version(folder: pathlib.Path) -> Optional[str]:
    """The version in this project's pyproject.toml in `folder`, or None.

    Another project's pyproject.toml is not ours to read a version from.
    """
    try:
        text = (folder / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return None
    table = re.search(r"(?ms)^\[project\]$(.*?)^\[", text + "\n[")
    if not table or not re.search(rf'(?m)^name\s*=\s*"{re.escape(PACKAGE)}"\s*$', table.group(1)):
        return None
    found = re.search(r'(?m)^version\s*=\s*"([^"]+)"\s*$', table.group(1))
    return found.group(1) if found else None


def _server_version() -> str:
    """This server's version, as it reports it to a client.

    A checkout says it in pyproject.toml: beside this file for server.py at the
    root, two folders up for the package under src/. An installed package has
    no pyproject.toml near it and is asked through its metadata.
    """
    here = pathlib.Path(__file__).resolve().parent
    for folder in (here, here.parent, here.parent.parent):
        found = _checkout_version(folder)
        if found:
            return found
    try:
        return _installed_version(PACKAGE)
    except PackageNotFoundError:
        return "unknown"


def _create_server() -> FastMCP:
    """The server, reporting its own version.

    Left alone, mcp 2.x reports an empty version and mcp 1.x reports the SDK's.
    """
    try:
        return FastMCP("Unpaywall", version=_server_version())
    except TypeError:
        # mcp 1.x takes no version
        server = FastMCP("Unpaywall")
        server._mcp_server.version = _server_version()
        return server


mcp = _create_server()


# ── Helpers ────────────────────────────────────────────────────────────────

async def _get(url: str, params: dict = None) -> dict:
    """Make a GET request to the Unpaywall API."""
    p = params or {}
    p["email"] = EMAIL
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(url, params=p)
        resp.raise_for_status()
        return resp.json()


def _get_authors(data: dict) -> str:
    """Extract author names from an Unpaywall record."""
    authors = data.get("z_authors") or []
    names = []
    for a in authors:
        given = a.get("given", "")
        family = a.get("family", "")
        name = f"{family}, {given}".strip(", ") if family else given
        if name:
            names.append(name)
    return "; ".join(names) if names else "Unknown"


def _format_location(loc: dict) -> str:
    """Format a single OA location."""
    host = loc.get("host_type", "")
    url = loc.get("url_for_pdf") or loc.get("url_for_landing_page") or loc.get("url", "")
    version = loc.get("version", "")
    license_ = loc.get("license", "")
    source = loc.get("evidence", "")

    line = f"  - [{host}]"
    if version:
        line += f" {version}"
    if license_:
        line += f" ({license_})"
    if url:
        line += f"\n    {url}"
    if source:
        line += f"\n    Evidence: {source}"
    return line


def _format_result(i: int, data: dict) -> str:
    """Format a single Unpaywall record as readable text."""
    title = data.get("title", "Untitled")
    authors = _get_authors(data)
    year = data.get("year", "")
    doi = data.get("doi", "")
    journal = data.get("journal_name", "")
    publisher = data.get("publisher", "")
    is_oa = data.get("is_oa", False)
    oa_status = data.get("oa_status", "")

    line = f"{i}. {title}"
    line += f"\n   Authors: {authors}"
    if journal:
        line += f"\n   Journal: {journal}"
    if year:
        line += f"\n   Year: {year}"
    if publisher:
        line += f"\n   Publisher: {publisher}"
    if doi:
        line += f"\n   DOI: https://doi.org/{doi}"
    line += f"\n   Open Access: {'Yes' if is_oa else 'No'}"
    if oa_status:
        line += f" ({oa_status})"

    best = data.get("best_oa_location")
    if best:
        pdf = best.get("url_for_pdf", "")
        landing = best.get("url_for_landing_page", "")
        license_ = best.get("license", "")
        if pdf:
            line += f"\n   PDF: {pdf}"
        elif landing:
            line += f"\n   URL: {landing}"
        if license_:
            line += f"\n   License: {license_}"

    return line


def _format_lookup(data: dict) -> str:
    """Format a full DOI lookup response."""
    title = data.get("title", "Untitled")
    authors = _get_authors(data)
    year = data.get("year", "")
    doi = data.get("doi", "")
    journal = data.get("journal_name", "")
    publisher = data.get("publisher", "")
    is_oa = data.get("is_oa", False)
    oa_status = data.get("oa_status", "")
    genre = data.get("genre", "")
    published_date = data.get("published_date", "")
    journal_is_oa = data.get("journal_is_oa", False)
    journal_issns = data.get("journal_issns", "")

    output = f"Title: {title}\n"
    output += f"Authors: {authors}\n"
    if journal:
        output += f"Journal: {journal}"
        if journal_issns:
            output += f" (ISSN: {journal_issns})"
        output += "\n"
        if journal_is_oa:
            output += "Journal is fully OA: Yes\n"
    if year:
        output += f"Year: {year}\n"
    if published_date:
        output += f"Published: {published_date}\n"
    if genre:
        output += f"Type: {genre}\n"
    if publisher:
        output += f"Publisher: {publisher}\n"
    if doi:
        output += f"DOI: https://doi.org/{doi}\n"

    output += f"\nOpen Access: {'Yes' if is_oa else 'No'}"
    if oa_status:
        output += f" (status: {oa_status})"
    output += "\n"

    # Best OA location
    best = data.get("best_oa_location")
    if best:
        output += f"\nBest OA Location:\n{_format_location(best)}\n"

    # All OA locations
    locations = data.get("oa_locations") or []
    if len(locations) > 1:
        output += f"\nAll OA Locations ({len(locations)}):\n"
        for loc in locations:
            output += f"{_format_location(loc)}\n"

    return output


# ── Export helpers ─────────────────────────────────────────────────────────

# Tags that end a line or paragraph; the text on either side needs a space
_BLOCK_TAG = re.compile(r"</?(?:jats:)?(?:p|title|sec|list|list-item|break|br|disp-formula)\b[^<>]*>", re.IGNORECASE)
# A letter must follow "<", so "p < 0.05 and x > 3" is left alone
_TAG = re.compile(r"</?[a-z][^<>]*>", re.IGNORECASE)
# Tags that arrive written as entities ("&lt;i&gt;"): known names only, as the rest is text
_ESCAPED_TAG = re.compile(r"</?(?:i|b|u|em|strong|sub|sup|scp|italic|bold)\s*/?>", re.IGNORECASE)


def _plain_text(value) -> str:
    """One line of plain text: no tags, no entities, no line breaks.

    RIS is read line by line, so a line break inside a value corrupts the record.
    """
    text = _TAG.sub("", _BLOCK_TAG.sub(" ", str(value or "")))
    # Twice, because some records hold "&amp;amp;"
    text = html.unescape(html.unescape(text))
    # Tags that were written as entities have only now become tags
    return " ".join(_ESCAPED_TAG.sub("", _BLOCK_TAG.sub(" ", text)).split())


def _export_authors(data: dict) -> list[tuple[str, str]]:
    """The authors of a record as (family name, given name) pairs, in plain text.

    A comma at either end of a part is dropped: the exports put their own
    between the parts, and BibTeX refuses a name that ends in one.
    """
    people = []
    for a in (data.get("z_authors") or []):
        if not isinstance(a, dict):
            continue
        family, given = (_plain_text(a.get(part)).strip(", ") for part in ("family", "given"))
        if family or given:
            people.append((family, given))
    return people


def _result_to_ris(data: dict) -> str:
    """Convert an Unpaywall record to RIS format."""
    genre = (data.get("genre") or "").lower()
    ris_type = "JOUR" if "journal" in genre else "GEN"
    lines = [f"TY  - {ris_type}"]

    def add(tag: str, value) -> None:
        text = _plain_text(value)
        if text:
            lines.append(f"{tag}  - {text}")

    add("TI", data.get("title"))
    for family, given in _export_authors(data):
        add("AU", f"{family}, {given}" if family and given else family or given)
    add("JO", data.get("journal_name"))
    add("PY", data.get("year"))
    add("DO", data.get("doi"))
    add("PB", data.get("publisher"))
    add("SN", data.get("journal_issns"))

    best = data.get("best_oa_location") or {}
    add("UR", best.get("url_for_pdf") or best.get("url_for_landing_page"))

    lines.append("ER  - ")
    return "\n".join(lines)


# What LaTeX reads as a command or a marker, and what to write in its place
_BIBTEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}

_LONE_BRACES = {"{": r"\textbraceleft{}", "}": r"\textbraceright{}"}


def _lone_braces(text: str) -> set:
    r"""The positions of the braces in a text that have no partner.

    BibTeX counts braces even after a backslash, so "\{" on its own would leave
    the field open and "\}" would close it early: either way the rest of the
    file is misread.
    """
    lone, opened = set(), []
    for i, c in enumerate(text):
        if c == "{":
            opened.append(i)
        elif c == "}":
            if opened:
                opened.pop()
            else:
                lone.add(i)
    lone.update(opened)
    return lone


def _bibtex_escape(text: str) -> str:
    r"""Text made safe for a BibTeX field.

    Paired braces become \{ and \}; a brace with no partner becomes a command.
    """
    lone = _lone_braces(text)
    return "".join(_LONE_BRACES[c] if i in lone else _BIBTEX_ESCAPES.get(c, c) for i, c in enumerate(text))


def _bibtex_verbatim(text: str) -> str:
    """A DOI for a BibTeX field.

    LaTeX packages read this field as it stands, so nothing in it is escaped.
    BibTeX still counts its braces, though, and one with no partner would leave
    the field open or close it early. Such a brace is written as %7B or %7D,
    the way a web address writes a brace, so a link made from the field still
    leads to the same place.
    """
    lone = _lone_braces(text)
    return "".join(("%7B" if c == "{" else "%7D") if i in lone else c for i, c in enumerate(text))


def _bibtex_name(family: str, given: str) -> str:
    """"Family, Given" for a BibTeX author field.

    A part that holds the word "and" is braced: BibTeX would otherwise read it
    as the join between two authors.
    """
    parts = [_bibtex_escape(p) for p in (family, given) if p]
    return ", ".join(f"{{{p}}}" if re.search(r"(?:^|\s)and(?:\s|$)", p, re.IGNORECASE) else p for p in parts)


# Letters that do not decompose into a plain letter and an accent
_ASCII_LETTERS = str.maketrans({
    "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O",
    "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "ı": "i",
})


def _ascii_letters(text: str) -> str:
    """The plain letters and digits of a text, for a citation key."""
    decomposed = unicodedata.normalize("NFKD", text.translate(_ASCII_LETTERS))
    return re.sub(r"[^A-Za-z0-9]", "", decomposed)


def _key_suffix(n: int) -> str:
    """a, b, … z, aa, ab, …"""
    s = ""
    while n >= 0:
        s = chr(97 + n % 26) + s
        n = n // 26 - 1
    return s


def _bibtex_keys(records: list[dict]) -> list[str]:
    """A citation key for each record: first author's family name and year, "Piwowar2018".

    Only plain letters and digits go in, because a comma, a brace or a space in
    a key breaks the entry it heads. A record without a year gets "nd", and one
    without a usable name "unknown". No two keys are the same whatever their
    case (BibTeX does not tell "Lee2020" from "lee2020", and drops the second
    of a pair): one that is taken gets a, b, c… after it.
    """
    used: set[str] = set()
    keys = []
    for data in records:
        people = _export_authors(data)
        family = people[0][0] or people[0][1] if people else ""
        year = _ascii_letters(str(data.get("year") or ""))
        base = (_ascii_letters(family)[:40] or "unknown") + (year or "nd")
        key, n = base, 0
        while key.lower() in used:
            key = base + _key_suffix(n)
            n += 1
        used.add(key.lower())
        keys.append(key)
    return keys


def _result_to_bibtex(data: dict, key: Optional[str] = None) -> str:
    """Convert an Unpaywall record to BibTeX format.

    `key` is the entry's citation key; left out, it is the record's own (see
    _bibtex_keys). A file of several records passes each one's key, so that no
    two entries share one.
    """
    if key is None:
        key = _bibtex_keys([data])[0]
    genre = (data.get("genre") or "").lower()
    bib_type = "article" if "journal" in genre else "misc"

    authors = [_bibtex_name(family, given) for family, given in _export_authors(data)]
    fields = [
        ("title", _bibtex_escape(_plain_text(data.get("title")))),
        ("author", " and ".join(authors)),
        ("journal", _bibtex_escape(_plain_text(data.get("journal_name")))),
        ("year", _bibtex_escape(_plain_text(data.get("year")))),
        ("doi", _bibtex_verbatim(_plain_text(data.get("doi")))),
        ("publisher", _bibtex_escape(_plain_text(data.get("publisher")))),
    ]

    lines = [f"@{bib_type}{{{key},"]
    for name, value in fields:
        if value:
            lines.append(f"  {name} = {{{value}}},")
    lines.append("}")
    return "\n".join(lines)


# ── Store last results for export ─────────────────────────────────────────

_last_results: list = []


# ── Tools ─────────────────────────────────────────────────────────────────

@mcp.tool()
async def unpaywall_lookup(doi: str) -> str:
    """
    Look up open-access availability for a scholarly article by DOI.

    Returns OA status, best OA location (PDF/landing page URL, license),
    all OA locations, journal info, authors, and publication details.

    Args:
        doi: The DOI to look up (e.g. "10.1038/nature12373")
    """
    global _last_results
    try:
        data = await _get(f"{BASE_URL}/{doi}")
        _last_results = [data]
        return _format_lookup(data)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            return f"DOI not found: {doi}"
        return f"Unpaywall API error: {e.response.status_code} — {e.response.text}"
    except Exception as e:
        return f"Error: {str(e)}"


@mcp.tool()
async def unpaywall_search(
    query: str,
    is_oa: Optional[bool] = None,
    page: int = 1,
) -> str:
    """
    Search Unpaywall for scholarly articles by title.

    Searches across 120M+ article titles. Supports AND (default),
    quoted phrases, OR, and negation (-term). Returns up to 50 results per page.

    Args:
        query: Search terms for article titles (e.g. "machine learning")
        is_oa: Filter by open-access status (true = OA only, false = closed only, omit for all)
        page: Page number for pagination (50 results per page, default 1)
    """
    global _last_results
    params = {"query": query, "page": page}
    if is_oa is not None:
        params["is_oa"] = str(is_oa).lower()

    try:
        data = await _get(f"{BASE_URL}/search/", params)
        results = data.get("results", [])
        elapsed = data.get("elapsed_seconds", "")

        docs = [r.get("response", {}) for r in results]
        _last_results = docs

        if not docs:
            return f"No results found for: {query}"

        header = f"Unpaywall Search: {len(docs)} results (page {page})"
        if elapsed:
            header += f" in {elapsed:.2f}s"
        header += f"\nQuery: {query}\n"
        header += "=" * 60 + "\n\n"

        formatted = "\n\n".join(
            _format_result(i, doc) for i, doc in enumerate(docs, 1)
        )
        return header + formatted
    except httpx.HTTPStatusError as e:
        return f"Unpaywall API error: {e.response.status_code} — {e.response.text}"
    except Exception as e:
        return f"Error: {str(e)}"


@mcp.tool()
async def unpaywall_export_ris() -> str:
    """
    Export the most recent unpaywall_lookup or unpaywall_search results as RIS format.
    Save output as a .ris file and import into Zotero: File -> Import.

    Each value is written on one line, without HTML tags or entities.
    """
    if not _last_results:
        return "No results to export. Run unpaywall_lookup or unpaywall_search first."
    records = [_result_to_ris(doc) for doc in _last_results]
    count = len(records)
    return f"RIS Export ({count} records) — Save as .ris and import into Zotero:\n\n" + "\n\n".join(records)


@mcp.tool()
async def unpaywall_export_bibtex() -> str:
    """
    Export the most recent unpaywall_lookup or unpaywall_search results as BibTeX format.

    Characters LaTeX reads as commands (&, %, _, #, $ and braces) are escaped.
    Each entry has its own citation key: the first author's family name and
    the year ("Piwowar2018"), with a, b, c… added where two would be the same.
    """
    if not _last_results:
        return "No results to export. Run unpaywall_lookup or unpaywall_search first."
    # Each entry gets its own key: two with the same key and BibTeX keeps only the first
    keys = _bibtex_keys(_last_results)
    records = [_result_to_bibtex(doc, key) for doc, key in zip(_last_results, keys)]
    count = len(records)
    return f"BibTeX Export ({count} records):\n\n" + "\n\n".join(records)


# ── Run ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run()
