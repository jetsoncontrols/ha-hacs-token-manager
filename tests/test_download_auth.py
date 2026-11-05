"""Tests for download_auth.py, run without Home Assistant.

    python3 -m unittest discover -s tests

download_auth.py imports nothing from Home Assistant at import time, so it is
loaded straight from its file (importing the package would pull in HA).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "hacs_token_manager"
    / "download_auth.py"
)
_SPEC = importlib.util.spec_from_file_location("download_auth", _PATH)
da = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(da)


def manager(token="gho_x", uses_github_account=True):
    profile = SimpleNamespace(uses_github_account=uses_github_account)
    return SimpleNamespace(
        configuration=SimpleNamespace(token=token, profile=profile),
        session=FakeSession(),
    )


class FakeSession:
    def __init__(self):
        self.calls = []
        self.closed = False

    def get(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return "ctx"


class IsGithubUrl(unittest.TestCase):
    def test_github_hosts(self):
        for url in (
            "https://github.com/o/r/archive/abc.zip",
            "https://raw.githubusercontent.com/o/r/main/hacs.json",
            "https://codeload.github.com/o/r/zip/abc",
            "https://objects.githubusercontent.com/x",
        ):
            self.assertTrue(da.is_github_url(url), url)

    def test_mirrors_and_lookalikes_never_match(self):
        for url in (
            "https://gh-proxy.org/https://github.com/o/r/archive/abc.zip",
            "https://gh-proxy.org/https://raw.githubusercontent.com/o/r/x",
            "https://ghrp2.hacs.vip/o/r/archive/abc.zip",
            "https://github.com.evil.example/o/r",
            "https://evilgithub.com/o/r",
            "https://data-v2.hacs.xyz/integration/data.json",
            "http://github.com/o/r",  # never over plain http
            "",
            None,
            "not a url",
        ):
            self.assertFalse(da.is_github_url(url), url)


class MarketplaceHeaders(unittest.TestCase):
    def test_token_on_github_profile(self):
        self.assertEqual(
            da.marketplace_auth_headers(manager(), "https://github.com/o/r/archive/a.zip"),
            {"Authorization": "token gho_x"},
        )

    def test_no_token_no_header(self):
        self.assertIsNone(
            da.marketplace_auth_headers(manager(token=None), "https://github.com/o/r")
        )

    def test_mirror_profile_never_gets_token(self):
        self.assertIsNone(
            da.marketplace_auth_headers(
                manager(uses_github_account=False), "https://github.com/o/r"
            )
        )

    def test_non_github_url(self):
        self.assertIsNone(
            da.marketplace_auth_headers(manager(), "https://data-v2.hacs.xyz/x.json")
        )


class AuthenticatedSessionTest(unittest.TestCase):
    def test_wrap_adds_header_for_url_keyword(self):
        m = manager()
        real = m.session
        self.assertTrue(da.wrap_marketplace_manager(m))
        # The Marketplace calls session.get(url=url, timeout=...)
        self.assertEqual(
            m.session.get(url="https://github.com/o/r/archive/a.zip", timeout=5), "ctx"
        )
        _, kwargs = real.calls[-1]
        self.assertEqual(kwargs["headers"], {"Authorization": "token gho_x"})
        self.assertEqual(kwargs["timeout"], 5)

    def test_positional_url_and_existing_headers_kept(self):
        m = manager()
        real = m.session
        da.wrap_marketplace_manager(m)
        m.session.get("https://raw.githubusercontent.com/o/r/x", headers={"A": "1"})
        _, kwargs = real.calls[-1]
        self.assertEqual(kwargs["headers"], {"A": "1", "Authorization": "token gho_x"})

    def test_other_hosts_untouched(self):
        m = manager()
        real = m.session
        da.wrap_marketplace_manager(m)
        m.session.get(url="https://gh-proxy.org/https://github.com/o/r")
        _, kwargs = real.calls[-1]
        self.assertNotIn("headers", kwargs)

    def test_token_read_at_call_time(self):
        m = manager(token=None)
        real = m.session
        da.wrap_marketplace_manager(m)
        m.configuration.token = "gho_new"
        m.session.get(url="https://github.com/o/r")
        self.assertEqual(real.calls[-1][1]["headers"], {"Authorization": "token gho_new"})

    def test_idempotent_and_delegates(self):
        m = manager()
        real = m.session
        da.wrap_marketplace_manager(m)
        wrapped = m.session
        da.wrap_marketplace_manager(m)
        self.assertIs(m.session, wrapped)
        self.assertTrue(da.marketplace_manager_wrapped(m))
        self.assertIs(m.session.closed, real.closed)

    def test_no_session(self):
        self.assertFalse(da.wrap_marketplace_manager(SimpleNamespace()))


class HookUsable(unittest.TestCase):
    def test_current_shape(self):
        class Manager:
            def __init__(self):
                self.session = None

            async def _async_download_url(self, url, *, final, nolog, handle_rate_limit, limit):
                async with self.session.get(url=url) as response:
                    return response

        self.assertIsNone(da.marketplace_hook_usable(Manager))

    def test_method_gone(self):
        class Manager:
            pass

        self.assertIn("missing", da.marketplace_hook_usable(Manager))

    def test_no_longer_uses_session_get(self):
        class Manager:
            async def _async_download_url(self, url):
                return await self.client.fetch(url)

        self.assertIn("self.session.get", da.marketplace_hook_usable(Manager))


if __name__ == "__main__":
    unittest.main()
