# Unpaywall MCP Server

An MCP (Model Context Protocol) server for the [Unpaywall](https://unpaywall.org/) API — open-access availability for 120M+ scholarly articles.

Built with [FastMCP](https://github.com/modelcontextprotocol/python-sdk).

## Tools

| Tool | Description |
|------|-------------|
| `unpaywall_lookup` | Look up open-access availability by DOI — returns OA status, PDF/landing page URLs, license, all OA locations |
| `unpaywall_search` | Search 120M+ article titles with OA filtering and pagination |
| `unpaywall_export_ris` | Export results as RIS (for Zotero, EndNote, etc.) |
| `unpaywall_export_bibtex` | Export results as BibTeX |

### DOIs

`unpaywall_lookup` takes a DOI as people paste it: bare (`10.1038/nature12373`), as a doi.org address, or with `doi:` before it. Text that is not shaped like a DOI is refused, and nothing is asked of Unpaywall. A character such as `?` or `#` in a DOI is sent encoded, so it stays part of the DOI.

### Exports

- **BibTeX:** characters LaTeX reads as commands (`&`, `%`, `_`, `#`, `$` and braces) are escaped, so a journal such as "Science & Education" no longer stops a LaTeX run. A DOI is written as it stands.
- **Citation keys:** each entry has its own key, the first author's family name and the year in plain letters and digits (`Piwowar2018`). Entries that would share a key get `a`, `b`, `c`… after it, because BibTeX keeps only the first of two entries with the same key.
- **RIS and BibTeX:** every value is written on one line, without HTML tags (`<i>`) or entities (`&amp;`).
- **What is exported:** the results of the most recent lookup or search. If that one failed, or found nothing, there is nothing to export; the results before it are not handed over in its place.

### Authors' names

Unpaywall gives an author as one string, as the publisher wrote it (`Heather Piwowar`, `Groth P`, `van Vuuren, Mark`); older records give a family and a given name. Both are read.

- **Results** show a name as Unpaywall holds it.
- **Exports** write it family name first: `Piwowar, Heather`. Particles stay with the family name (`van der Waltman, Ludo`), a suffix is told apart (`King, Martin Luther, Jr.`), a group's name is kept whole, and `et al.` becomes BibTeX's `and others`.
- **Limits:** a family name of two words with nothing joining them (`Federico García Lorca`) is exported under its last word, and a group with no telltale word in its name is read as a person.
- Unpaywall no longer keeps its authors field up to date, so a record's authors can differ from the publisher's current list.

## What you get

- Open-access status and OA type (gold, green, hybrid, bronze)
- Best OA location with direct PDF link
- All OA locations across repositories and publishers
- Journal OA status, ISSN, publisher info
- Author lists, publication dates, DOIs
- License information per location

## Setup

### 1. Get your email ready

Unpaywall requires an email address as your API identifier (no API key needed). See the [Unpaywall API docs](https://unpaywall.org/products/api).

The address is sent to Unpaywall with each request and nowhere else. The server's log shows each request with `email=[removed]` in place of the address, and an error message shown to you has it taken out too.

### 2. Install

```bash
pip install unpaywall-mcp-server
```

Or install from source:

```bash
cd unpaywall-mcp-server
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Add to Claude Desktop

Add this to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "unpaywall": {
      "command": "uvx",
      "args": ["unpaywall-mcp-server"],
      "env": {
        "UNPAYWALL_EMAIL": "your-email@example.com"
      }
    }
  }
}
```

Or if using Claude Code CLI:

```bash
claude mcp add unpaywall \
  uvx unpaywall-mcp-server \
  -e UNPAYWALL_EMAIL=your-email@example.com
```

## Usage examples

- "Is there an open-access version of DOI 10.1038/nature12373?"
- "Search Unpaywall for open-access papers on CRISPR gene editing"
- "Export these results as RIS for Zotero"
- "Find OA articles about climate change mitigation"

## License

MIT

<!-- mcp-name: io.github.SMABoundless/unpaywall -->
