"""The DOI of a lookup: how it is read, which texts are refused, and the address it is sent in.

Offline: the connection to Unpaywall is replaced, so nothing is sent.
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

SICI = "10.1002/(SICI)1097-0258(19980815)17:15<1661::AID-SIM968>3.0.CO;2-2"


def record(doi="10.1038/nature14539", title="Deep learning"):
    return {"doi": doi, "title": title, "genre": "journal-article", "journal_name": "Nature", "year": 2015, "is_oa": False, "z_authors": []}


class Unpaywall:
    """Stands in for Unpaywall and keeps the address of every request it is sent."""

    def __init__(self, status=200):
        self.status = status
        self.asked = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request.url.raw_path.decode("ascii"))
        if self.status != 200:
            return httpx.Response(self.status, json={"error": True})
        return httpx.Response(200, json=record())

    def lookup(self, doi):
        real = httpx.AsyncClient
        stand_in = self

        class Client(real):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, transport=httpx.MockTransport(stand_in), **kwargs)

        with mock.patch.object(server.httpx, "AsyncClient", Client), mock.patch.object(server, "EMAIL", "someone@example.org"):
            return asyncio.run(server.unpaywall_lookup(doi))

    def paths(self):
        """The path of each request, without the query."""
        return [asked.split("?", 1)[0] for asked in self.asked]


class NormalizeDoiTest(unittest.TestCase):
    def test_a_doi_is_read_however_it_was_pasted(self):
        for given in [
            "10.1038/nature14539", "  10.1038/nature14539\n", "https://doi.org/10.1038/nature14539",
            "http://dx.doi.org/10.1038/nature14539", "doi.org/10.1038/nature14539", "HTTPS://DOI.ORG/10.1038/nature14539",
            "doi:10.1038/nature14539", "DOI: 10.1038/nature14539", "<10.1038/nature14539>",
            "<https://doi.org/10.1038/nature14539>", "10.1038%2Fnature14539", "\ufeff10.1038/nature14539",
        ]:
            with self.subTest(given=given):
                self.assertEqual(server._normalize_doi(given), "10.1038/nature14539")

    def test_case_and_the_characters_of_older_dois_are_kept(self):
        self.assertEqual(server._normalize_doi("10.1016/S0140-6736(20)30183-5"), "10.1016/S0140-6736(20)30183-5")
        self.assertEqual(server._normalize_doi(SICI), SICI)
        self.assertEqual(server._normalize_doi("https://doi.org/10.1002/(SICI)1097-0258(19980815)17:15%3C1661::AID-SIM968%3E3.0.CO;2-2"), SICI)
        self.assertEqual(server._normalize_doi("10.1234/a?b=c#d"), "10.1234/a?b=c#d")

    def test_what_is_not_shaped_like_a_doi_is_refused(self):
        for not_a_doi in [
            "", " ", None, "nature14539", "10.12/short", "10.1234/", "10.1234", "10.1234567890/x", "search/",
            "https://example.org/10.1038/nature14539", "10.1038/nature 14539", "10.1038/nature14539\n10.1/x",
            "10.1234/%0Ax", "１０.1234/x",
        ]:
            with self.subTest(not_a_doi=not_a_doi):
                self.assertIsNone(server._normalize_doi(not_a_doi))

    def test_a_doi_that_points_to_another_address_is_refused(self):
        for not_a_doi in ["10.1234/../search/", "10.1234/..", "10.1234/./x", "10.1234/x/../../v2/search/", "10.1234/%2E%2E/search/"]:
            with self.subTest(not_a_doi=not_a_doi):
                self.assertIsNone(server._normalize_doi(not_a_doi))
        # Dots inside a name are a DOI's own
        self.assertEqual(server._normalize_doi("10.1234/a..b/.c"), "10.1234/a..b/.c")

    def test_encoding_that_does_not_decode_is_left_as_it_is(self):
        self.assertEqual(server._normalize_doi("10.1234/a%zz"), "10.1234/a%zz")
        self.assertEqual(server._normalize_doi("10.1234/a%3Fb%zz"), "10.1234/a%3Fb%zz")
        self.assertEqual(server._normalize_doi("10.1234/a%E9"), "10.1234/a%E9")
        self.assertEqual(server._normalize_doi("10.1234/a%C3%A9"), "10.1234/aé")


class DoiPathTest(unittest.TestCase):
    def test_what_would_end_the_path_is_encoded_and_the_slash_is_kept(self):
        self.assertEqual(server._doi_path("10.1038/nature14539"), "10.1038/nature14539")
        self.assertEqual(server._doi_path("10.1234/a?b=c#d"), "10.1234/a%3Fb=c%23d")
        self.assertEqual(server._doi_path("10.1234/a%zz"), "10.1234/a%25zz")
        self.assertEqual(server._doi_path("10.1234/aé"), "10.1234/a%C3%A9")
        self.assertEqual(server._doi_path(SICI), "10.1002/(SICI)1097-0258(19980815)17:15%3C1661::AID-SIM968%3E3.0.CO;2-2")


class LookupTest(unittest.TestCase):
    def setUp(self):
        self.held = server._last_results
        server._last_results = [record(doi="10.1/earlier", title="Earlier search")]

    def tearDown(self):
        server._last_results = self.held

    def test_the_request_goes_to_the_dois_own_address(self):
        for given, path in [
            ("10.1038/nature14539", "/v2/10.1038/nature14539"),
            ("https://doi.org/10.1038/nature14539", "/v2/10.1038/nature14539"),
            ("doi:10.1038/nature14539", "/v2/10.1038/nature14539"),
            ("10.1234/a?b=c", "/v2/10.1234/a%3Fb=c"),
            ("10.1234/a#frag", "/v2/10.1234/a%23frag"),
            ("10.1234/a?email=other@example.org", "/v2/10.1234/a%3Femail=other@example.org"),
            (SICI, "/v2/10.1002/(SICI)1097-0258(19980815)17:15%3C1661::AID-SIM968%3E3.0.CO;2-2"),
        ]:
            with self.subTest(given=given):
                unpaywall = Unpaywall()
                reply = unpaywall.lookup(given)
                self.assertIn("Title: Deep learning", reply)
                self.assertEqual(unpaywall.asked, [path + "?email=someone%40example.org"])

    def test_nothing_is_asked_of_unpaywall_for_what_is_not_a_doi(self):
        for given in ["", "   ", "nature14539", "search/", "10.1234/../search/?query=x", "../v2/search/?query=x", "https://example.org/x"]:
            with self.subTest(given=given):
                unpaywall = Unpaywall()
                reply = unpaywall.lookup(given)
                self.assertTrue(reply.startswith("Not a DOI: "), reply)
                self.assertIn("10.1038/nature12373", reply)
                self.assertEqual(unpaywall.asked, [])

    def test_a_refused_lookup_leaves_the_earlier_results_for_export(self):
        Unpaywall().lookup("not a doi")
        self.assertIn("TI  - Earlier search", asyncio.run(server.unpaywall_export_ris()))

    def test_the_refusal_shows_what_was_given_on_one_line(self):
        reply = Unpaywall().lookup("first line\nsecond   line")
        self.assertIn('Not a DOI: "first line second line".', reply)
        self.assertEqual(len(reply.splitlines()), 1)
        self.assertLess(len(Unpaywall().lookup("x" * 5000)), 400)

    def test_a_doi_unpaywall_does_not_have_is_named_in_its_bare_form(self):
        unpaywall = Unpaywall(status=404)
        self.assertEqual(unpaywall.lookup("https://doi.org/10.1234/missing"), "DOI not found: 10.1234/missing")
        self.assertEqual(unpaywall.paths(), ["/v2/10.1234/missing"])
        self.assertIn("No results to export", asyncio.run(server.unpaywall_export_ris()))


if __name__ == "__main__":
    unittest.main()
