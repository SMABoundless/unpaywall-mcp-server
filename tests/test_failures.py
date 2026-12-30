"""What Unpaywall's tools say when Unpaywall does not answer or the connection drops. Offline: no request is sent."""

import pathlib
import sys
import unittest
from unittest import mock

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from unpaywall_mcp_server import server  # noqa: E402

TIMED_OUT = "Error: Unpaywall did not answer in time. Try again shortly."
TOOLS = {
    "unpaywall_lookup": ("10.1038/nature12373",),
    "unpaywall_search": ("open access",),
}


def failing(failure):
    """httpx.AsyncClient, with every request ending in the given failure."""
    real_client = httpx.AsyncClient

    def fail(request):
        raise failure

    return lambda **kwargs: real_client(transport=httpx.MockTransport(fail), **kwargs)


class FailuresTest(unittest.IsolatedAsyncioTestCase):
    async def replies(self, failure):
        """What each tool says when its request fails this way."""
        with mock.patch.object(server.httpx, "AsyncClient", failing(failure)):
            return {name: await getattr(server, name)(*args) for name, args in TOOLS.items()}

    async def test_a_timeout_is_explained(self):
        # httpx raises these without a message
        for failure in (httpx.ReadTimeout(""), httpx.ConnectTimeout("")):
            for name, reply in (await self.replies(failure)).items():
                with self.subTest(tool=name, failure=type(failure).__name__):
                    self.assertEqual(reply, TIMED_OUT)

    async def test_a_failure_without_a_message_is_named(self):
        for name, reply in (await self.replies(httpx.ReadError(""))).items():
            with self.subTest(tool=name):
                self.assertEqual(reply, "Error: ReadError")

    async def test_a_failure_with_a_message_keeps_it(self):
        for name, reply in (await self.replies(httpx.ConnectError("no route to host"))).items():
            with self.subTest(tool=name):
                self.assertEqual(reply, "Error: no route to host")


if __name__ == "__main__":
    unittest.main()
