"""Constants for HACS Private Token Manager."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "hacs_token_manager"
HACS_DOMAIN = "hacs"
# HACS moved into Home Assistant core as the Marketplace in 2026.11
MARKETPLACE_DOMAIN = "marketplace"

# Which integration holds the token (see store.py)
STORE_MARKETPLACE = "marketplace"
STORE_HACS = "hacs"

# Config entry keys. CONF_TOKEN deliberately matches the key the Marketplace
# (and HACS before it) stores its own token under, since injection writes
# straight into that entry's data.
CONF_TOKEN = "token"
CONF_TEST_REPO = "test_repo"

# How often to check that the Marketplace (or HACS) still holds our capable token and that the
# token is still valid. Drift is rare (only on HACS re-auth), so this is a
# safety poll, not a hot loop.
UPDATE_INTERVAL = timedelta(minutes=15)

GITHUB_API = "https://api.github.com"
GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

# Repair issue ids
ISSUE_PAT_INVALID = "pat_invalid"
# Kept "hacs_missing" so the issue raised by 0.2.x is cleared, not orphaned
ISSUE_HACS_MISSING = "hacs_missing"
ISSUE_RESTART_REQUIRED = "restart_required"
ISSUE_DOWNLOAD_AUTH = "download_auth_unavailable"

# Token check outcomes
TOKEN_VALID = "valid"
TOKEN_INVALID = "invalid"
TOKEN_UNKNOWN = "unknown"

# --- OAuth App device flow (browser login) ---
# Client ID of the GitHub OAuth App used for the device flow. This is a PUBLIC
# value and safe to commit (the device flow needs no client secret). Register
# an OAuth App under the org with "Enable Device Flow" checked, then paste its
# Client ID here. Empty string => the device-flow menu option aborts and only
# the manual-token path is available.
CLIENT_ID = "Ov23lifok77OAgPL1LUa"

# "repo" grants the token access to every private repository the authorizing
# user can reach (read + write) -- i.e. no per-repo restriction, by design.
GITHUB_SCOPE = "repo"

GITHUB_DEVICE_URL = "https://github.com/login/device"
GITHUB_DEVICE_CODE_URL = "https://github.com/login/device/code"
GITHUB_ACCESS_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
