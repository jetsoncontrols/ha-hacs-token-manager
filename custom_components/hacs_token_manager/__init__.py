"""HACS Private Token Manager.

Keeps the Marketplace (Home Assistant 2026.11+, HACS before it) authenticated
with a GitHub token that can read your private repositories, so private custom
repositories install and update through the normal UI. It writes the token into
the Marketplace's config entry and reloads it (HACS: writes it without
disturbing HACS and asks for a restart), and it authenticates the GitHub
downloads so private-repo content can actually be fetched. See coordinator.py
and download_auth.py for the why.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import TokenManagerCoordinator
from .const import HACS_DOMAIN, MARKETPLACE_DOMAIN, STORE_HACS, STORE_MARKETPLACE
from .download_auth import patch_hacs, patch_marketplace

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR]

type TokenManagerConfigEntry = ConfigEntry[TokenManagerCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: TokenManagerConfigEntry) -> bool:
    """Set up from a config entry."""
    coordinator = TokenManagerCoordinator(hass, entry)
    # Authenticate the GitHub downloads (private-repo content). Where a patch
    # can't apply (internals moved), the coordinator raises a Repair so a
    # private-download regression is visible, not silent.
    # Only a store that is loaded is patched (after_dependencies loads it
    # first), so an absent one costs no import attempt in the event loop.
    loaded = hass.config.components
    coordinator.download_auth = {
        STORE_MARKETPLACE: patch_marketplace(hass) if MARKETPLACE_DOMAIN in loaded else None,
        STORE_HACS: patch_hacs() if HACS_DOMAIN in loaded else None,
    }
    # First refresh: the token check, and injection where it drifted.
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TokenManagerConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
