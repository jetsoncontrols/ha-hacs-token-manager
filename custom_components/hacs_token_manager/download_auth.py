"""Authenticate GitHub downloads so private-repo content can be fetched.

The token makes the GitHub *API* calls (metadata, releases, file tree)
authenticated, so private repositories become visible and updatable. But both
HACS and the Marketplace download the actual content (repository archives,
single files) from github.com / raw.githubusercontent.com WITHOUT sending the
token, so for a private repository every download 404s and the install or
update fails. GitHub honors ``Authorization: token <token>`` on those hosts, so
we add it there. Neither offers a setting for this, so it is a narrow,
defensive patch that fails SAFE (downloads behave exactly as before) and LOUD
(the caller raises a Repair) when the code it hooks has moved.

Only exact GitHub hostnames get the token: a mirror such as
``https://gh-proxy.org/https://github.com/...`` must never see it.

This module imports nothing from Home Assistant at import time, so its logic is
unit tested without Home Assistant (tests/test_download_auth.py).
"""

from __future__ import annotations

import inspect
import logging
from typing import Any
from urllib.parse import urlsplit

_LOGGER = logging.getLogger(__name__)

GITHUB_HOSTS = frozenset(
    {
        "github.com",
        "raw.githubusercontent.com",
        "codeload.github.com",
        "objects.githubusercontent.com",
    }
)
_PATCH_MARKER = "_jetson_hacs_auth"

_SKIP_MSG = (
    "%s download-auth patch could not be applied (%s); it may have changed. "
    "Public repositories are unaffected, but installing/updating PRIVATE "
    "repositories will fail until HACS Private Token Manager is updated."
)


def is_github_url(url: Any) -> bool:
    """Return True only for an https URL on one of GitHub's own hosts."""
    if not isinstance(url, str):
        url = str(url) if url is not None else ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and (parts.hostname or "") in GITHUB_HOSTS


# ---------------------------------------------------------------- Marketplace


def marketplace_auth_headers(manager: Any, url: Any) -> dict[str, str] | None:
    """Return the Authorization header for a Marketplace download, or None.

    Uses the Marketplace's OWN configured token (the one its GitHub API client
    already uses), and only on a profile that talks to GitHub itself.
    """
    configuration = getattr(manager, "configuration", None)
    token = getattr(configuration, "token", None)
    profile = getattr(configuration, "profile", None)
    if not token or not getattr(profile, "uses_github_account", False):
        return None
    if not is_github_url(url):
        return None
    return {"Authorization": f"token {token}"}


class AuthenticatedSession:
    """Stand-in for the Marketplace manager's ClientSession.

    Adds the token to ``get()`` requests for GitHub hosts and passes everything
    else straight through to the real session. Installed on the manager AFTER
    its constructor ran, so the GitHub API client and the catalog client keep
    the real session they were handed; after setup the manager's own
    ``session`` attribute is used only for downloads.
    """

    __slots__ = ("_jetson_manager", "_jetson_session")

    def __init__(self, session: Any, manager: Any) -> None:
        self._jetson_session = session
        self._jetson_manager = manager

    def get(self, *args: Any, **kwargs: Any) -> Any:
        url = kwargs.get("url", args[0] if args else None)
        if headers := marketplace_auth_headers(self._jetson_manager, url):
            kwargs["headers"] = {**(kwargs.get("headers") or {}), **headers}
        return self._jetson_session.get(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._jetson_session, name)


def wrap_marketplace_manager(manager: Any) -> bool:
    """Make one Marketplace manager authenticate its downloads. Idempotent."""
    session = getattr(manager, "session", None)
    if session is None:
        return False
    if not isinstance(session, AuthenticatedSession):
        manager.session = AuthenticatedSession(session, manager)
    return True


def marketplace_hook_usable(manager_cls: Any) -> str | None:
    """Return why the Marketplace can't be hooked, or None when it can.

    The hook point is ``_async_download_url`` reading ``self.session.get``. Its
    code object's names are checked rather than its source, which would be a
    blocking file read in the event loop.
    """
    method = getattr(manager_cls, "_async_download_url", None)
    code = getattr(method, "__code__", None)
    if code is None:
        return "_async_download_url missing"
    if not {"session", "get"} <= set(code.co_names):
        return "_async_download_url no longer downloads through self.session.get"
    if not callable(getattr(manager_cls, "__init__", None)):
        return "MarketplaceManager.__init__ missing"
    return None


def patch_marketplace(hass: Any) -> bool | None:
    """Authenticate the Marketplace's GitHub downloads.

    Wraps the manager's constructor (every reload builds a new manager) and the
    manager already running. Returns True when active, False when it had to be
    skipped, None when this Home Assistant has no Marketplace.
    """
    try:
        from homeassistant.components.marketplace import base
    except ImportError:
        return None
    except Exception:  # noqa: BLE001 - present but broken / moved
        _LOGGER.warning(_SKIP_MSG, "Marketplace", "marketplace.base not importable")
        return False

    manager_cls = getattr(base, "MarketplaceManager", None)
    if manager_cls is None:
        _LOGGER.warning(_SKIP_MSG, "Marketplace", "MarketplaceManager missing")
        return False
    if reason := marketplace_hook_usable(manager_cls):
        _LOGGER.warning(_SKIP_MSG, "Marketplace", reason)
        return False

    original_init = manager_cls.__init__
    if not getattr(original_init, _PATCH_MARKER, False):

        def __init__(self: Any, *args: Any, **kwargs: Any) -> None:
            original_init(self, *args, **kwargs)
            wrap_marketplace_manager(self)

        setattr(__init__, _PATCH_MARKER, True)
        manager_cls.__init__ = __init__

    for entry in hass.config_entries.async_entries("marketplace"):
        if (manager := getattr(entry, "runtime_data", None)) is not None:
            wrap_marketplace_manager(manager)

    _LOGGER.debug("Marketplace downloads from GitHub are authenticated")
    return True


def marketplace_manager_wrapped(manager: Any) -> bool:
    """Return True when a running manager authenticates its downloads."""
    return isinstance(getattr(manager, "session", None), AuthenticatedSession)


# ----------------------------------------------------------------------- HACS


def patch_hacs() -> bool | None:
    """Wrap HACS's ``HacsBase.async_download_file`` to authenticate downloads.

    For sites still on the HACS custom integration (Home Assistant < 2026.11).
    Returns True when active, False when skipped, None when HACS is absent.
    """
    try:
        from custom_components.hacs.base import HacsBase
    except ImportError:
        return None
    except Exception:  # noqa: BLE001 - present but broken / moved
        _LOGGER.warning(_SKIP_MSG, "HACS", "hacs.base not importable")
        return False

    original = getattr(HacsBase, "async_download_file", None)
    if original is None:
        _LOGGER.warning(_SKIP_MSG, "HACS", "async_download_file missing")
        return False
    if getattr(original, _PATCH_MARKER, False):
        return True

    # Only patch while the method still takes an explicit `headers` keyword.
    # Otherwise passing headers= could be dropped (auth lost) or raise
    # (breaking EVERY download, public ones included).
    try:
        if "headers" not in inspect.signature(original).parameters:
            _LOGGER.warning(_SKIP_MSG, "HACS", "async_download_file takes no headers")
            return False
    except (TypeError, ValueError):
        _LOGGER.warning(_SKIP_MSG, "HACS", "async_download_file not introspectable")
        return False

    async def _authenticated_download_file(self, url, *, headers=None, **kwargs):
        token = getattr(getattr(self, "configuration", None), "token", None)
        if token and is_github_url(url):
            headers = {**(headers or {}), "Authorization": f"token {token}"}
        return await original(self, url, headers=headers, **kwargs)

    setattr(_authenticated_download_file, _PATCH_MARKER, True)
    HacsBase.async_download_file = _authenticated_download_file
    _LOGGER.debug("HACS downloads from GitHub are authenticated")
    return True
