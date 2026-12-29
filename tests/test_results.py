"""Which results an export hands over after a lookup or a search that failed or found nothing.

Offline: the request to Unpaywall is replaced, so nothing is sent.
"""

import asyncio
import pathlib
import sys
import unittest
from unittest import mock

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from unpaywall_mcp_server import server  # noqa: E402

NOTHING = "No results to export"


def record(doi="10.7717/peerj.4375", title="The state of OA", family="Piwowar"):
    return {
        "doi": doi, "title": title, "genre": "journal-article", "journal_name": "PeerJ", "year": 2018,
        "is_oa": True, "oa_status": "gold", "z_authors": [{"family": family, "given": "Heather"}],
    }


def found(*records):
    """What Unpaywall answers to a search."""
    return {"results": [{"response": r, "score": 1.0} for r in records], "elapsed_seconds": 0.01}


def refused(status, text="refused"):
    """What a request raises when Unpaywall answers with an error."""
    request = httpx.Request("GET", "https://api.unpaywall.org/v2/x")
    return httpx.HTTPStatusError(text, request=request, response=httpx.Response(status, text=text, request=request))


def run(tool, *args, answer):
    """Call a tool with Unpaywall's answer given: a value to return or an exception to raise."""
    with mock.patch.object(server, "_get", new=mock.AsyncMock(side_effect=[answer])):
        return asyncio.run(tool(*args))


def exports():
    return asyncio.run(server.unpaywall_export_ris()), asyncio.run(server.unpaywall_export_bibtex())


FAILURES = {
    "Unpaywall's server fails": refused(500),
    "Unpaywall refuses the request": refused(422, "invalid email"),
    "no connection": httpx.ConnectError("no route"),
    "a timeout": httpx.ReadTimeout("timed out"),
    "an answer that is not JSON": ValueError("Expecting value"),
}


class ResultsForExportTest(unittest.TestCase):
    def setUp(self):
        self.held = server._last_results
        server._last_results = []
        reply = run(server.unpaywall_search, "open access", answer=found(record(), record(doi="10.1/b", title="Second")))
        self.assertIn("2 results", reply)

    def tearDown(self):
        server._last_results = self.held

    def assert_nothing_to_export(self):
        for text in exports():
            self.assertIn(NOTHING, text)
            self.assertNotIn("The state of OA", text)

    def test_a_search_is_exported(self):
        ris, bibtex = exports()
        self.assertIn("RIS Export (2 records)", ris)
        self.assertIn("BibTeX Export (2 records)", bibtex)

    def test_a_failed_search_leaves_nothing_to_export(self):
        for name, failure in FAILURES.items():
            with self.subTest(failure=name):
                server._last_results = [record()]
                reply = run(server.unpaywall_search, "second search", answer=failure)
                self.assertRegex(reply, r"^(Unpaywall API error|Error)")
                self.assert_nothing_to_export()

    def test_a_failed_lookup_leaves_nothing_to_export(self):
        for name, failure in FAILURES.items():
            with self.subTest(failure=name):
                server._last_results = [record()]
                reply = run(server.unpaywall_lookup, "10.1234/x", answer=failure)
                self.assertRegex(reply, r"^(Unpaywall API error|Error)")
                self.assert_nothing_to_export()

    def test_a_doi_that_is_not_found_leaves_nothing_to_export(self):
        reply = run(server.unpaywall_lookup, "10.1234/missing", answer=refused(404))
        self.assertEqual(reply, "DOI not found: 10.1234/missing")
        self.assert_nothing_to_export()

    def test_a_search_that_finds_nothing_leaves_nothing_to_export(self):
        reply = run(server.unpaywall_search, "zzzz", answer=found())
        self.assertEqual(reply, "No results found for: zzzz")
        self.assert_nothing_to_export()

    def test_a_failed_search_after_a_lookup_leaves_nothing_to_export(self):
        run(server.unpaywall_lookup, "10.7717/peerj.4375", answer=record())
        self.assertIn("RIS Export (1 records)", exports()[0])
        run(server.unpaywall_search, "second search", answer=refused(500))
        self.assert_nothing_to_export()

    def test_a_lookup_replaces_the_search_before_it(self):
        run(server.unpaywall_lookup, "10.1234/c", answer=record(doi="10.1234/c", title="Looked up"))
        ris, bibtex = exports()
        self.assertIn("RIS Export (1 records)", ris)
        self.assertIn("TI  - Looked up", ris)
        self.assertNotIn("The state of OA", ris + bibtex)

    def test_the_next_good_search_is_exported_again(self):
        run(server.unpaywall_search, "second search", answer=refused(500))
        self.assert_nothing_to_export()
        run(server.unpaywall_search, "third search", answer=found(record(doi="10.1/d", title="Third")))
        ris, bibtex = exports()
        self.assertIn("RIS Export (1 records)", ris)
        self.assertIn("title = {Third}", bibtex)

    def test_a_reply_that_cannot_be_shown_leaves_nothing_to_export(self):
        # The search is answered, but the reply reports an error, so there must be nothing to export
        broken = dict(found(record(title="Not shown")), elapsed_seconds="soon")
        reply = run(server.unpaywall_search, "second search", answer=broken)
        self.assertTrue(reply.startswith("Error"))
        for text in exports():
            self.assertIn(NOTHING, text)


if __name__ == "__main__":
    unittest.main()
