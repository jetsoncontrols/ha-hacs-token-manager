"""Find the store whose GitHub token we manage: the Marketplace, else HACS.

Home Assistant 2026.11 moved HACS into core as the Marketplace (domain
``marketplace``). It keeps the GitHub token in the same place HACS did, its
config entry's ``data["token"]``, and the 2026.11 migration carries HACS's
token over. Sites on older Home Assistant still run the HACS custom
integration, so both are supported. The Marketplace wins when both exist (it
refuses to run next to HACS, so that only happens mid-migration).
"""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import HACS_DOMAIN, MARKETPLACE_DOMAIN, STORE_HACS, STORE_MARKETPLACE


@dataclass(frozen=True)
class Store:
    """The integration that holds the token, and its config entry."""

    kind: str  # STORE_MARKETPLACE or STORE_HACS
    entry: ConfigEntry


def async_find_store(hass: HomeAssistant) -> Store | None:
    """Return the Marketplace's entry, else HACS's, else None."""
    for kind, domain in (
        (STORE_MARKETPLACE, MARKETPLACE_DOMAIN),
        (STORE_HACS, HACS_DOMAIN),
    ):
        if entries := hass.config_entries.async_entries(domain):
            return Store(kind=kind, entry=entries[0])
    return None


def running_marketplace_token(entry: ConfigEntry) -> tuple[bool, str | None]:
    """Return (known, token) for the token the RUNNING Marketplace uses.

    The Marketplace reads its token once, at setup, into
    ``runtime_data.configuration.token``. Comparing that (not just the stored
    entry data) is what tells us a reload is still needed. ``known`` is False
    when the Marketplace is not loaded or its internals moved.
    """
    manager = getattr(entry, "runtime_data", None)
    configuration = getattr(manager, "configuration", None)
    if configuration is None or not hasattr(configuration, "token"):
        return False, None
    return True, configuration.token
