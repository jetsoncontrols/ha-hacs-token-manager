"""Coordinator that keeps the Marketplace's (or HACS's) token capable."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_TEST_REPO,
    CONF_TOKEN,
    DOMAIN,
    ISSUE_DOWNLOAD_AUTH,
    ISSUE_HACS_MISSING,
    ISSUE_PAT_INVALID,
    ISSUE_RESTART_REQUIRED,
    STORE_HACS,
    STORE_MARKETPLACE,
    TOKEN_INVALID,
    TOKEN_UNKNOWN,
    UPDATE_INTERVAL,
)
from .download_auth import marketplace_manager_wrapped, wrap_marketplace_manager
from .github import async_check_token
from .store import Store, async_find_store, running_marketplace_token

_LOGGER = logging.getLogger(__name__)


class TokenManagerCoordinator(DataUpdateCoordinator[dict]):
    """Detect token drift/expiry and keep private repositories reachable.

    Each run:
      1. Is our managed token still valid at GitHub?  (else -> fixable repair)
      2. Is the Marketplace or HACS installed?        (else -> info repair)
      3. Does its stored token still equal ours?       (else -> inject)
      4. Is it RUNNING on our token?                   (else -> apply it)

    How a new token is applied differs:

    * Marketplace (HA 2026.11+): it has no update listener and reloads
      cleanly (its unload waits for running installs), so we write the token
      and reload it. Step 4 compares the token the running manager holds.
    * HACS (older HA): it reloads itself on any entry change, and that reload
      races its deferred platform setup into FAILED_UNLOAD. So we write the
      token with its update listeners detached and ask for a restart.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.entry = entry
        self.heal_count = 0
        # HACS only: set once we inject this session; only a restart clears it.
        self._restart_pending = False
        # Set by async_setup_entry: did the download-auth patch apply, per
        # store kind? None = that store is not on this Home Assistant.
        self.download_auth: dict[str, bool | None] = {}
        self._reload_scheduled = False

    # ------------------------------------------------------------------ helpers

    def _result(self, healthy: bool, reason: str, store: Store | None) -> dict:
        return {
            "healthy": healthy,
            "reason": reason,
            "heal_count": self.heal_count,
            "store": store.kind if store else None,
        }

    def _inject_hacs_token(self, hacs_entry: ConfigEntry, pat: str) -> None:
        """Write our token into HACS's entry WITHOUT triggering HACS's reload.

        Detach HACS's update listeners for the write (atomic, no awaits) and put
        the same listener objects back, so HACS's unlisten callbacks stay valid.
        """
        listeners = list(hacs_entry.update_listeners)
        hacs_entry.update_listeners.clear()
        try:
            self.hass.config_entries.async_update_entry(
                hacs_entry, data={**hacs_entry.data, CONF_TOKEN: pat}
            )
        finally:
            hacs_entry.update_listeners[:] = listeners

    @callback
    def _schedule_marketplace_reload(self, entry: ConfigEntry) -> None:
        """Reload the Marketplace so it reads the token, once HA has started.

        During startup the reload waits for EVENT_HOMEASSISTANT_STARTED: the
        Marketplace starts its own startup tasks then, and a reload in the
        middle of a boot only slows it down.
        """
        if self._reload_scheduled:
            return
        self._reload_scheduled = True

        @callback
        def _reload(_hass: HomeAssistant) -> None:
            self._reload_scheduled = False
            _LOGGER.info("Reloading the Marketplace so it uses the managed token")
            self.hass.config_entries.async_schedule_reload(entry.entry_id)

        self.entry.async_on_unload(async_at_started(self.hass, _reload))

    def _check_download_auth(self, store: Store) -> None:
        ok = self.download_auth.get(store.kind)
        if store.kind == STORE_MARKETPLACE and ok:
            # Belt and braces: the constructor hook wraps every new manager,
            # this catches one built before the hook (or by an unknown path).
            manager = getattr(store.entry, "runtime_data", None)
            if manager is not None and not marketplace_manager_wrapped(manager):
                ok = wrap_marketplace_manager(manager)
        if ok is False:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_DOWNLOAD_AUTH,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_DOWNLOAD_AUTH,
                learn_more_url="https://github.com/jetsoncontrols/ha-hacs-token-manager/issues",
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_DOWNLOAD_AUTH)

    # --------------------------------------------------------------- the check

    async def _async_update_data(self) -> dict:
        pat: str = self.entry.data[CONF_TOKEN]
        test_repo: str | None = self.entry.data.get(CONF_TEST_REPO)

        # 1. Is our managed token still good?
        result = await async_check_token(self.hass, pat, test_repo)
        if result == TOKEN_UNKNOWN:
            # Transient: keep the last known state, do not flip any repair.
            raise UpdateFailed("Could not reach GitHub to validate the token")
        if result == TOKEN_INVALID:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_PAT_INVALID,
                is_fixable=True,
                severity=ir.IssueSeverity.ERROR,
                translation_key=ISSUE_PAT_INVALID,
                data={"entry_id": self.entry.entry_id},
            )
            return self._result(False, "pat_invalid", None)
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_PAT_INVALID)

        # 2. Is the Marketplace or HACS present?
        store = async_find_store(self.hass)
        if store is None:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_HACS_MISSING,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_HACS_MISSING,
                learn_more_url="https://www.home-assistant.io/integrations/marketplace",
            )
            return self._result(False, "store_missing", None)
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_HACS_MISSING)

        # 2b. Are its GitHub downloads authenticated? Surface it if not, rather
        # than let the next private install fail silently.
        self._check_download_auth(store)

        if store.kind == STORE_MARKETPLACE:
            return self._update_marketplace(store, pat)
        return self._update_hacs(store, pat)

    def _update_marketplace(self, store: Store, pat: str) -> dict:
        entry = store.entry
        # A restart repair left from the HACS days no longer applies.
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_RESTART_REQUIRED)

        # 3. Stored token drifted (first run, a "Connect GitHub" in the
        # Marketplace, a re-authentication)?
        if entry.data.get(CONF_TOKEN) != pat:
            _LOGGER.info("Writing the private-repo-capable token into the Marketplace")
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_TOKEN: pat}
            )
            self.heal_count += 1
            self._schedule_marketplace_reload(entry)
            return self._result(False, "reload_pending", store)

        # 4. Is the running Marketplace on it? Only a loaded entry can tell. A
        # setup error or retry is the Marketplace's own (HA retries it), and the
        # next setup reads the token we stored.
        if entry.state is not ConfigEntryState.LOADED:
            return self._result(False, "marketplace_not_loaded", store)

        configuration = getattr(entry.runtime_data, "configuration", None)
        profile = getattr(configuration, "profile", None)
        if getattr(profile, "uses_github_account", True) is False:
            # A mirror profile never sends a GitHub token, by design, so
            # private repositories cannot work on it.
            return self._result(False, "mirror_profile", store)

        known, running = running_marketplace_token(entry)
        if known and running != pat:
            self._schedule_marketplace_reload(entry)
            return self._result(False, "reload_pending", store)

        if self.download_auth.get(STORE_MARKETPLACE) is False:
            return self._result(False, "download_auth_unavailable", store)
        return self._result(True, "ok", store)

    def _update_hacs(self, store: Store, pat: str) -> dict:
        # 3. Has HACS's token drifted away from ours? (first run, re-auth)
        if store.entry.data.get(CONF_TOKEN) != pat:
            _LOGGER.info(
                "Injecting the private-repo-capable token into HACS; a Home "
                "Assistant restart is required to apply it"
            )
            self._inject_hacs_token(store.entry, pat)
            self._restart_pending = True
            self.heal_count += 1

        if self._restart_pending:
            # Persisted in HACS's entry, but HACS runs on the old token until a
            # restart.
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_RESTART_REQUIRED,
                is_fixable=True,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_RESTART_REQUIRED,
            )
            return self._result(False, "restart_required", store)

        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_RESTART_REQUIRED)
        if self.download_auth.get(STORE_HACS) is False:
            return self._result(False, "download_auth_unavailable", store)
        return self._result(True, "ok", store)
