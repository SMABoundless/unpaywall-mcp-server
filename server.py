#!/usr/bin/env python3
"""
Unpaywall MCP Server for Claude Desktop

Provides Claude Desktop with tools to look up open-access availability
for scholarly articles, search by title, and export citations.

Unpaywall API docs: https://unpaywall.org/products/api
"""

import html
import logging
import os
import pathlib
import re
import unicodedata
import urllib.parse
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


# ── The email address stays out of what the server writes ─────────────────
#
# Unpaywall takes the email address in the address of every request. httpx
# logs that address, the MCP SDK sends the log to stderr, and Claude Desktop
# keeps stderr in a log file, so the email address was written there with
# every lookup and search. The request is still logged, without it.

_EMAIL_IN_ADDRESS = re.compile(r"([?&]email=)[^&\s\"'<>]*", re.IGNORECASE)
_EMAIL_REMOVED = "[removed]"


def _without_email(text: str) -> str:
    """The text without the email address of a request, in the address or on its own."""
    text = _EMAIL_IN_ADDRESS.sub(rf"\1{_EMAIL_REMOVED}", text)
    if "@" in EMAIL:
        for written in (EMAIL, urllib.parse.quote(EMAIL, safe=""), urllib.parse.quote_plus(EMAIL)):
            text = text.replace(written, _EMAIL_REMOVED)
    return text


class _EmailFilter(logging.Filter):
    """Takes the email address out of a log record before it is written."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            # Not a record this can read: written as it is
            return True
        cleaned = _without_email(message)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        return True


# httpx is what writes the request line
logging.getLogger("httpx").addFilter(_EmailFilter())


# ── Helpers ────────────────────────────────────────────────────────────────

async def _get(url: str, params: dict = None) -> dict:
    """Make a GET request to the Unpaywall API."""
    p = params or {}
    p["email"] = EMAIL
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(url, params=p)
        resp.raise_for_status()
        return resp.json()


def _failure(e: Exception) -> str:
    """What to tell the user when a request failed for a reason other than an HTTP error status."""
    if isinstance(e, httpx.TimeoutException):
        # httpx gives a timeout no message of its own
        return "Error: Unpaywall did not answer in time. Try again shortly."
    # A dropped connection can come without a message too
    return f"Error: {str(e) or type(e).__name__}"


# ── DOIs ───────────────────────────────────────────────────────────────────
#
# A DOI goes into the address of the request, so it is read and checked first.
# Left as typed, "?" would start a query, "#" would cut the DOI short, ".."
# would lead to another address of the API, and nothing at all would ask for
# the API's front page and show it as a record.
# Read the way the Crossref MCP App reads a DOI (server/services/dois.ts there).

# A DOI: "10.", a registrant code, a slash, then anything
_DOI_SHAPE = re.compile(r"10\.[0-9]{4,9}/\S+")
_DOI_ADDRESS = re.compile(r"^(?:https?://)?(?:dx\.)?doi\.org/", re.IGNORECASE)
_DOI_LABEL = re.compile(r"^doi:\s*", re.IGNORECASE)
_PERCENT_CODE = re.compile(r"%[0-9a-f]{2}", re.IGNORECASE)
_PERCENT_ALONE = re.compile(r"%(?![0-9a-f]{2})", re.IGNORECASE)
# Characters a path may hold as they are. The rest ("?", "#", "%", and those
# no address can hold) are sent as codes; the slash is kept.
_PATH_SAFE = "/!$&'()*+,;=:@"


def _trimmed(value: str) -> str:
    """Without the space around it, or the byte-order mark a copied text can start with."""
    return value.strip().strip("\ufeff").strip()


def _percent_decoded(value: str) -> str:
    """A URL-encoded value decoded, or left as it is when it does not decode cleanly."""
    if _PERCENT_ALONE.search(value):
        return value
    try:
        return urllib.parse.unquote(value, errors="strict")
    except UnicodeDecodeError:
        return value


def _normalize_doi(text) -> Optional[str]:
    """A DOI in its bare form, or None when the text is not shaped like a DOI.

    Accepts a doi.org or dx.doi.org address, "doi:" before it, angle brackets
    around it, URL-encoding and surrounding space.
    """
    value = _trimmed(str(text if text is not None else ""))
    value = re.sub(r"^<|>$", "", value)
    value = _DOI_ADDRESS.sub("", value)
    value = _DOI_LABEL.sub("", value)
    if _PERCENT_CODE.search(value):
        value = _percent_decoded(value)
    value = _trimmed(value)
    if not _DOI_SHAPE.fullmatch(value):
        return None
    # "." and ".." between slashes point to another address, not to a DOI
    if any(part in (".", "..") for part in value.split("/")):
        return None
    return value


def _doi_path(doi: str) -> str:
    """A DOI as it goes in the address: whatever could end the path or start a query is encoded."""
    return urllib.parse.quote(doi, safe=_PATH_SAFE)


def _not_a_doi(text) -> str:
    """The reply to a lookup whose DOI is not shaped like one."""
    shown = " ".join(str(text if text is not None else "").split())[:200]
    return (
        f'Not a DOI: "{shown}". A DOI starts with "10." and has a slash, as in 10.1038/nature12373; '
        'a doi.org address or "doi:" before it is fine.'
    )


def _get_authors(data: dict) -> str:
    """The authors of an Unpaywall record, for showing with a result.

    Older records give a family and a given name; newer ones give the name as
    one string ("raw_author_name"), which is shown as it is written.
    """
    authors = data.get("z_authors") or []
    names = []
    for a in authors:
        if not isinstance(a, dict):
            continue
        given = a.get("given") or ""
        family = a.get("family") or ""
        name = f"{family}, {given}".strip(", ") if family else given
        if not name:
            name = " ".join(str(a.get("raw_author_name") or "").split())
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


# ── Authors' names ─────────────────────────────────────────────────────────
#
# Unpaywall now gives an author as one string, as the publisher wrote it
# ("raw_author_name"): "Heather Piwowar", "Groth P", "van Vuuren, Mark" and
# whole group names all occur. Older records give a family and a given name.
# RIS and BibTeX want the family name first, and a group kept whole.
# Splitting a name is a judgement, and it is wrong for some names: a family
# name of two words with no comma ("Federico García Lorca"), and a group whose
# name has none of the words below.
# The same rules as the OpenAlex MCP App (server/services/names.ts there),
# which reads the same strings.

# A letter or a digit, as a character class without its brackets
_WORD_CHAR = r"[^\W_]"
# Words that mark a group. Whole words only: "Studyvin" is a person.
_GROUP_WORDS = re.compile(
    rf"(?<!{_WORD_CHAR})(?:groups?|grp|consorti(?:um|a)|collaborat(?:ions?|ives?|ors)|investigators|network|committee"
    r"|council|teams?|task ?force|working party|initiative|alliance|societ(?:y|ies)|association|foundation|federation"
    r"|organi[sz]ations?|commission|agency|ministry|department|division|institut(?:e|es|ion)?|universit(?:y|ies)"
    r"|hospitals?|cent(?:er|re|ers|res)|program(?:me)?|project|registry|library|libraries|research|declaration"
    rf"|inc|ltd|llc|gmbh)(?!{_WORD_CHAR})|[&@]|[0-9]{{2}}|\)$",
    re.IGNORECASE,
)
# "Declaration on Open Science": no person's name has these words in lower
# case. "in" is left to the Dutch: "Jan in 't Veld" is a person.
_GROUP_LINK = re.compile(
    r"\s(?:of|on|for|the|and)\s|\sin\s(?!['’]t\s|de[nr]?\s|het\s)|^(?:[Oo]n [Bb]ehalf [Oo]f|[Ff]or [Tt]he)\s"
)
_SUFFIX_WORDS = r"Jr\.?|Sr\.?|2nd|3rd|4th|II|III|IV"
_SUFFIX_LAST = re.compile(rf"(.+ .+?),? ({_SUFFIX_WORDS})")
_SUFFIX_ONLY = re.compile(_SUFFIX_WORDS)
# Words that belong with the family name that follows them: "van Gogh", "De La Cruz", "Al Rawahi"
_PARTICLES = {
    "van", "von", "der", "den", "de", "del", "della", "di", "da", "dos", "du", "la", "le",
    "ter", "ten", "ibn", "al", "el", "st", "st.",
}
# Particles only in lower case. With a capital they are as often a name: "Wen Bin Wei", "Jong Do Seo".
_LOWER_PARTICLES = {"bin", "do", "das"}
# "Ortega y Gasset", "Costa e Silva", "Puig i Cadafalch": two family names joined
_JOINS = {"y", "e", "i"}
# In a Vietnamese name "Van" and "Le" are names, not particles: "Hung Van Nguyen"
_VIETNAMESE = {
    "nguyen", "tran", "le", "pham", "hoang", "huynh", "phan", "vu", "vo", "dang", "bui", "do", "ho", "ngo",
    "duong", "ly", "dinh", "truong", "trinh", "doan", "luong", "dao", "cao", "lai", "lam", "mai", "thai",
    "chu", "luu", "phung", "quach", "kieu", "trieu", "giang", "vuong", "chau", "thi",
}
# Family names of two letters that are often written in capitals: "Xiaopeng LI"
_SHORT_FAMILY = frozenset(
    "AI AN AO BA BI BO BU DO DU FU GE GO GU HA HE HO HU IM JI JO JU KE KI KO KU LA LE LI LO LU LV LY MA MI MO MU"
    " NA NG NI NO OH OU PI PU QI QU RA RI RO RU SO SU TA TO TU UM VO VU WI WU XI XU YE YI YO YU ZU".split()
)
# The years a library adds after a name: "Martin, Gunther 1976-", "Austen, Jane, 1775-1817"
_LIFE_DATES = re.compile(r",?\s*[0-9]{4}\s*[-–]\s*(?:[0-9]{4})?\.?$")


def _fold(word: str) -> str:
    """A word without its accents, in lower case."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.category(c).startswith("M"))
    return plain.replace("đ", "d").replace("Đ", "d").lower()


def _capitals(word: str, least: int, most: int) -> bool:
    """Whether a word is nothing but `least` to `most` capital letters."""
    return least <= len(word) <= most and all(unicodedata.category(c) == "Lu" for c in word)


def _is_initials(word: str) -> bool:
    """"P", "P.T." or "P.-T." as the first word of a name."""
    return _capitals(re.sub(r"[.\-]", "", word), 1, 3)


def _is_one_initial(word: str) -> bool:
    """"K" or "K." """
    return _capitals(word[:-1] if len(word) > 1 and word.endswith(".") else word, 1, 1)


def _is_last_initials(word: str) -> bool:
    """Initials as the last word: "P" in "Groth P", "JA" in "Smith JA", "E.A.".

    Three capitals with no dots are read as a family name ("Eun Young LEE"),
    and so are two that make a common one ("Xiaopeng LI").
    """
    if "." in word:
        return _is_initials(word)
    return _capitals(word, 1, 1) or (_capitals(word, 2, 2) and word not in _SHORT_FAMILY)


def _is_particle(words: list, index: int) -> bool:
    """Whether the word at `index` is a particle of the family name after it."""
    word = words[index]
    if word in _LOWER_PARTICLES:
        return True
    if word.lower() not in _PARTICLES:
        return False
    if word == word.lower():
        return True
    return not any(_fold(other) in _VIETNAMESE for i, other in enumerate(words) if i != index)


def _is_et_al(name: str) -> bool:
    """"et al.", which stands for the authors a record left out."""
    return re.fullmatch(r"et\.? al\.?", name.strip(), re.IGNORECASE) is not None


def _split_name(name: str) -> tuple[str, str, str]:
    """(family, given, suffix) of a name as written. "Ludwig van Beethoven" is van Beethoven, Ludwig.

    The whole name of a group, or of someone with one name, is the family part.
    """
    rest = " ".join(name.split())
    if _GROUP_WORDS.search(rest) or _GROUP_LINK.search(rest):
        return rest, "", ""
    suffix = ""
    jr = _SUFFIX_LAST.fullmatch(rest)
    if jr:
        rest, suffix = jr.groups()
    if "," in rest:
        family, *others = [part for part in (p.strip() for p in rest.split(",")) if part] or [""]
        # BibTeX's order: "Jack, Jr., Clifford"
        if len(others) > 1 and _SUFFIX_ONLY.fullmatch(others[0]):
            suffix = others.pop(0)
        return family, " ".join(others), suffix
    words = rest.split(" ")
    if len(words) == 1:
        return rest, "", ""
    # "Groth P" is family name first; in "J. K. LEE" the initials already came first
    if _is_last_initials(words[-1]) and not _is_initials(words[0]):
        # "Lakshmi K R": every initial at the end goes with the given names
        first = len(words) - 1
        while first > 1 and _is_one_initial(words[first - 1]):
            first -= 1
        return " ".join(words[:first]), " ".join(words[first:]), suffix
    start = len(words) - 1
    while start > 1:
        if _is_particle(words, start - 1):
            start -= 1
        elif start > 2 and words[start - 1] in _JOINS:
            start -= 2
        else:
            break
    return " ".join(words[start:]), " ".join(words[:start]), suffix


def _raw_name(author: dict) -> str:
    """An author's name as Unpaywall holds it in one string, without a library's dates after it."""
    return _LIFE_DATES.sub("", _plain_text(author.get("raw_author_name"))).strip(", ")


def _export_authors(data: dict) -> list[tuple[str, str, str]]:
    """The authors of a record as (family name, given name, suffix), in plain text.

    A record gives an author either as a family and a given name (older
    records) or as one string (see _split_name). A group, or someone with one
    name, has only the first part. "et al." is not an author: see _authors_left_out.
    A comma at either end of a part is dropped: the exports put their own
    between the parts, and BibTeX refuses a name that ends in one.
    """
    people = []
    for a in (data.get("z_authors") or []):
        if not isinstance(a, dict):
            continue
        family, given = (_plain_text(a.get(part)).strip(", ") for part in ("family", "given"))
        if family or given:
            people.append((family or given, given if family else "", ""))
            continue
        raw = _raw_name(a)
        if raw and not _is_et_al(raw):
            parts = _split_name(raw)
            if parts[0]:
                people.append(parts)
    return people


def _authors_left_out(data: dict) -> bool:
    """Whether the record's list of authors ends in "et al." """
    return any(isinstance(a, dict) and _is_et_al(_raw_name(a)) for a in (data.get("z_authors") or []))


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
    for parts in _export_authors(data):
        # "Jack, Clifford, Jr.": the order RIS asks for
        add("AU", ", ".join(p for p in parts if p))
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


def _bibtex_name(family: str, given: str, suffix: str = "") -> str:
    """"Family, Suffix, Given", the order BibTeX asks for.

    A group, or anyone whose one name has several words, is braced: BibTeX
    would otherwise split the name into first and last names, and into two
    authors at any "and". A part of a person's name that holds the word "and"
    is braced for the same reason.
    """
    if not given:
        text = _bibtex_escape(family)
        return f"{{{text}}}" if re.search(r"[\s,]", family) else text
    parts = [_bibtex_escape(p) for p in (family, suffix, given) if p]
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
        family = people[0][0] if people else ""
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

    authors = [_bibtex_name(*parts) for parts in _export_authors(data)]
    if authors and _authors_left_out(data):
        authors.append("others")  # BibTeX's own word for "et al."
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


def _forget_results() -> None:
    """Forget the most recent results, after a lookup or a search that failed.

    An export then has nothing to hand over, where it would have passed off
    the records of an earlier lookup or search as this one's.
    """
    global _last_results
    _last_results = []


# ── Tools ─────────────────────────────────────────────────────────────────

@mcp.tool()
async def unpaywall_lookup(doi: str) -> str:
    """
    Look up open-access availability for a scholarly article by DOI.

    Returns OA status, best OA location (PDF/landing page URL, license),
    all OA locations, journal info, authors, and publication details.

    Args:
        doi: The DOI to look up (e.g. "10.1038/nature12373"). A doi.org
            address or "doi:" before it is fine.
    """
    global _last_results
    found = _normalize_doi(doi)
    if found is None:
        # Refused before anything is asked of Unpaywall, so the results stay as they were
        return _not_a_doi(doi)
    doi = found
    try:
        data = await _get(f"{BASE_URL}/{_doi_path(doi)}")
        _last_results = [data]
        return _format_lookup(data)
    except httpx.HTTPStatusError as e:
        # Without a record, "export it" must not hand over the lookup or search before this one
        _forget_results()
        if e.response.status_code == 404:
            return f"DOI not found: {doi}"
        return _without_email(f"Unpaywall API error: {e.response.status_code} — {e.response.text}")
    except Exception as e:
        _forget_results()
        return _without_email(_failure(e))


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
        # A search that finds nothing leaves nothing to export either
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
        # The search failed, so "export those" must not hand over the results before it
        _forget_results()
        return _without_email(f"Unpaywall API error: {e.response.status_code} — {e.response.text}")
    except Exception as e:
        _forget_results()
        return _without_email(_failure(e))


@mcp.tool()
async def unpaywall_export_ris() -> str:
    """
    Export the most recent unpaywall_lookup or unpaywall_search results as RIS format.
    Save output as a .ris file and import into Zotero: File -> Import.

    Each value is written on one line, without HTML tags or entities.
    After a lookup or a search that failed or found nothing, there is nothing
    to export: earlier results are not kept.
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
    After a lookup or a search that failed or found nothing, there is nothing
    to export: earlier results are not kept.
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
