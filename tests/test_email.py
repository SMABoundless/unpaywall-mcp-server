"""The email address of a request stays out of the server's log and out of its replies.

Offline: the connection to Unpaywall is replaced, so nothing is sent.
"""

import asyncio
import logging
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from unpaywall_mcp_server import server  # noqa: E402

EMAIL = "private.person@example.org"
# The address as it can be written: plain, and the two ways an address encodes it
FORMS = (EMAIL, "private.person%40example.org", "private.person")


def answers(request: httpx.Request) -> httpx.Response:
    """Stands in for Unpaywall."""
    if "refused" in request.url.path:
        return httpx.Response(422, text=f"The email {request.url.params['email']} is not accepted (asked: {request.url})")
    if "missing" in request.url.path:
        return httpx.Response(404, json={"error": True})
    if request.url.path.startswith("/v2/search"):
        return httpx.Response(200, json={"results": [], "elapsed_seconds": 0.01})
    return httpx.Response(200, json={"doi": "10.1038/nature14539", "title": "A paper", "z_authors": []})


def with_stand_in():
    """The server's connection replaced by the stand-in, and the email address set."""
    real = httpx.AsyncClient

    class Client(real):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, transport=httpx.MockTransport(answers), **kwargs)

    return mock.patch.multiple(server, EMAIL=EMAIL), mock.patch.object(server.httpx, "AsyncClient", Client)


class WithoutEmailTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(server, "EMAIL", EMAIL)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_email_of_an_address_is_taken_out(self):
        for text, wanted in [
            ("https://api.unpaywall.org/v2/10.1/x?email=private.person%40example.org", "https://api.unpaywall.org/v2/10.1/x?email=[removed]"),
            ("/v2/search/?query=a+b&page=1&email=private.person@example.org", "/v2/search/?query=a+b&page=1&email=[removed]"),
            ("/v2/search/?email=someone.else%40example.com&query=a", "/v2/search/?email=[removed]&query=a"),
            ('GET /v2/10.1/x?EMAIL=a%40b.org "HTTP/1.1 200 OK"', 'GET /v2/10.1/x?EMAIL=[removed] "HTTP/1.1 200 OK"'),
            ("for url 'https://x/v2/10.1/x?email=a%40b.org'", "for url 'https://x/v2/10.1/x?email=[removed]'"),
            ("/v2/10.1/x?email=", "/v2/10.1/x?email=[removed]"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(server._without_email(text), wanted)

    def test_the_address_on_its_own_is_taken_out(self):
        self.assertEqual(server._without_email(f"The email {EMAIL} is not accepted"), "The email [removed] is not accepted")
        self.assertEqual(server._without_email("sent as private.person%40example.org"), "sent as [removed]")

    def test_other_text_is_left_alone(self):
        for text in ["", "DOI not found: 10.1234/x", "No results found for: email marketing", "Search email=ing lists", "someone.else@example.com wrote"]:
            with self.subTest(text=text):
                self.assertEqual(server._without_email(text), text)

    def test_no_email_set(self):
        with mock.patch.object(server, "EMAIL", ""):
            self.assertEqual(server._without_email("/v2/10.1/x?email="), "/v2/10.1/x?email=[removed]")
            self.assertEqual(server._without_email("plain text"), "plain text")


class LogRecordTest(unittest.TestCase):
    def test_the_request_is_logged_without_the_email(self):
        email, client = with_stand_in()
        with email, client, self.assertLogs("httpx", level="INFO") as logged:
            asyncio.run(server.unpaywall_lookup("10.1038/nature14539"))
            asyncio.run(server.unpaywall_lookup("10.1234/missing"))
            asyncio.run(server.unpaywall_search("open access"))
        text = "\n".join(logged.output)
        self.assertEqual(len(logged.output), 3)
        for form in FORMS:
            self.assertNotIn(form, text)
        # The rest of the line is still there to read
        self.assertIn("https://api.unpaywall.org/v2/10.1038/nature14539?email=[removed]", text)
        self.assertIn("404 Not Found", text)
        self.assertIn("query=open+access&page=1&email=[removed]", text)

    def test_a_record_that_cannot_be_read_is_let_through(self):
        record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "%s %s", ("only one",), None)
        self.assertTrue(server._EmailFilter().filter(record))


class RepliesTest(unittest.TestCase):
    def setUp(self):
        self.held = server._last_results

    def tearDown(self):
        server._last_results = self.held

    def test_an_error_from_unpaywall_is_shown_without_the_email(self):
        email, client = with_stand_in()
        with email, client:
            reply = asyncio.run(server.unpaywall_lookup("10.1234/refused"))
        self.assertTrue(reply.startswith("Unpaywall API error: 422"), reply)
        self.assertIn("The email [removed] is not accepted", reply)
        for form in FORMS:
            self.assertNotIn(form, reply)

    def test_a_failure_that_names_the_address_is_shown_without_the_email(self):
        failure = httpx.ConnectError(f"cannot reach https://api.unpaywall.org/v2/search/?query=x&email={EMAIL}")
        with mock.patch.object(server, "EMAIL", EMAIL), mock.patch.object(server, "_get", new=mock.AsyncMock(side_effect=failure)):
            for reply in (asyncio.run(server.unpaywall_search("x")), asyncio.run(server.unpaywall_lookup("10.1234/x"))):
                self.assertEqual(reply, "Error: cannot reach https://api.unpaywall.org/v2/search/?query=x&email=[removed]")


SCRIPT = '''
import asyncio, httpx, sys
sys.path.insert(0, sys.argv[1])
from unpaywall_mcp_server import server

def answers(request):
    if request.url.path.startswith("/v2/search"):
        return httpx.Response(200, json={"results": [], "elapsed_seconds": 0.01})
    return httpx.Response(200, json={"doi": "10.1038/nature14539", "title": "A paper", "z_authors": []})

real = httpx.AsyncClient
class Client(real):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, transport=httpx.MockTransport(answers), **kwargs)
server.httpx.AsyncClient = Client

async def main():
    await server.unpaywall_lookup("10.1038/nature14539")
    await server.unpaywall_search("open access")
asyncio.run(main())
'''


class ServerProcessTest(unittest.TestCase):
    def test_the_servers_own_log_does_not_hold_the_email(self):
        # A wide terminal, so the logged line is not broken in the middle of the address
        env = dict(os.environ, UNPAYWALL_EMAIL=EMAIL, COLUMNS="1000")
        done = subprocess.run(
            [sys.executable, "-c", SCRIPT, str(ROOT / "src")], env=env, capture_output=True, text=True, timeout=60, check=True,
        )
        log = done.stderr
        # The requests are logged, or this test would prove nothing
        self.assertEqual(log.count("HTTP Request: GET"), 2, log)
        self.assertEqual(log.count("email=[removed]"), 2, log)
        for form in FORMS:
            self.assertNotIn(form, log)
            self.assertNotIn(form, done.stdout)


if __name__ == "__main__":
    unittest.main()
