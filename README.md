# HACS Private Token Manager

A small Home Assistant integration that lets the **Marketplace** (built into
Home Assistant from 2026.11; **HACS** before that) **install and update your
private GitHub repositories**, through the normal UI, with no fork.

Install it from the Marketplace (or HACS), **authorize with GitHub in the
browser** (a device-flow login, no token to create by hand), and it keeps the
Marketplace authenticated with that token. The token can read **every private
repository the authorizing user has access to**. It also **self-heals** when the
Marketplace's own GitHub login (or a re-authentication) replaces it with a
public-only token, and raises a Home Assistant **Repair** when the token itself
expires.

---

## Why this exists

HACS officially [cannot use private repositories](https://www.hacs.xyz/docs/faq/private_repositories/).
Reading the HACS source shows *why*, and it is narrower than it sounds:

- HACS authenticates through its own GitHub device-OAuth flow, which mints a
  token with **zero scopes** — public data only.
- That token is stored in HACS's config entry and handed verbatim to HACS's
  GitHub clients.
- There is **no private-repo check anywhere in HACS's code.** The string
  `private` does not appear in the integration. A private repo fails simply
  because the public-only token gets a `404` from GitHub during validation.

So the block is entirely the **token's scope**, not HACS logic. Give HACS's
config entry a token that *can* read private repos and private custom
repositories just work — nothing in HACS objects.

The Marketplace (HACS moved into Home Assistant core in 2026.11) works the same
way: its token sits in its config entry's `data["token"]`, and the 2026.11
migration carries HACS's token over.

This integration automates exactly that:

1. You give it a capable GitHub token.
2. It writes that token into the Marketplace's config entry and reloads the
   Marketplace (on HACS: writes it without disturbing HACS and asks for a
   restart, see the caveats).
3. It authenticates the GitHub downloads, which neither sends a token for.
4. It watches for the token drifting back to a public-only one (a "Connect
   GitHub" in the Marketplace, a re-authentication) and re-injects
   automatically.
5. If your token expires or is revoked, it raises a fixable Repair so you can
   paste a new one.

---

## Requirements

- Home Assistant **2026.11** or newer with the Marketplace, or Home Assistant
  **2024.11** or newer with HACS installed and set up
- The Marketplace on its default (GitHub) download profile: the China mirror
  profile never sends a GitHub token, so private repositories cannot work on it

## Installation

1. In the Marketplace (or HACS) → **⋮** → **Custom repositories**, add
   `jetsoncontrols/ha-hacs-token-manager`, category **Integration**.
2. Install **HACS Private Token Manager** and restart Home Assistant.
3. **Settings → Devices & services → Add integration → HACS Private Token
   Manager**, then choose one of the two setup paths below.

## Setup

### Option 1 — Authorize with GitHub (browser login, recommended)

Pick **Authorize with GitHub**. You'll see a code and a link
(`github.com/login/device`); open it, enter the code, and approve. That's it —
the resulting token can read **any private repository your GitHub account has
access to**, and the integration injects it into the Marketplace for you. This is the
same kind of device-flow login the Marketplace uses; no personal access token to create or store.

> This path requires the maintainer to have configured an OAuth App Client ID
> in the build (see *Maintainer notes*). If it isn't configured, use Option 2.

### Option 2 — Enter a token manually (headless / automated setup)

Pick **Enter a token manually** and paste a token that can read your private
repos:

- a **classic PAT** with the `repo` scope (access to every private repo the
  account can reach), or
- a **fine-grained PAT** with Repository permissions → **Contents: Read-only**
  on the repos you want (least-privilege).

Use this path for scripted/Ansible deploys where a browser login isn't
practical. You can optionally provide a **Test repository** (`owner/name`) to
verify the token can actually read a private repo, not just authenticate.

## Maintainer notes — the OAuth App

Browser login uses a GitHub **OAuth App** owned by the org. To enable it:

1. Org → **Settings → Developer settings → OAuth Apps → New OAuth App**.
2. Name it (e.g. *Jetson HACS Private Token Manager*); Homepage URL = this repo;
   Authorization callback URL = this repo (unused by the device flow, but the
   field is required).
3. **Check “Enable Device Flow.”**
4. Copy the **Client ID** into `CLIENT_ID` in
   `custom_components/hacs_token_manager/const.py` and release. The Client ID is
   a public value; no client secret is needed for the device flow.

The `repo` scope is intentional: it gives the token access to every private
repository the authorizing user can reach, with no per-repo restriction.

---

## How it behaves

| Situation | What happens |
|-|-|
| First setup (Marketplace) | Token is validated, written into the Marketplace's entry, and the Marketplace is reloaded (once Home Assistant has started). Private custom repos resolve, no restart. |
| First setup (HACS) | Token is written into HACS's entry without disturbing HACS, then a Repair asks you to **restart Home Assistant** to apply it. |
| The token is replaced (a "Connect GitHub", a re-authentication) | Detected within ~15 min (and on restart); the capable token is re-injected and the Marketplace reloaded (HACS: a restart Repair). |
| Your token expires or is revoked | A **Repair** appears ("GitHub token for private repositories is invalid"): click *Fix* and paste a new token. |
| The download patch cannot apply (the Marketplace's code changed) | A **Repair** says private downloads will fail; public ones are unaffected. Update this integration. |
| Neither Marketplace nor HACS set up | An informational Repair. |

A `binary_sensor` (**Private repo access**, device class *connectivity*)
reflects current health, with `reason`, `heal_count` and `store` (`marketplace`
or `hacs`) attributes. `reason` is `ok` when healthy, else one of
`reload_pending`, `restart_required`, `pat_invalid`, `store_missing`,
`marketplace_not_loaded`, `mirror_profile`, `download_auth_unavailable`.

You can rotate the token proactively at any time via the integration's
**Reconfigure** option.

---

## Caveats & design notes

- **Downloads are not authenticated by the Marketplace or HACS, so this
  integration adds that.** The injected token makes the *API* calls (metadata,
  releases, file tree) authenticated, so private repos become visible and
  updatable. But the content itself (repository archives from `github.com`,
  single files from `raw.githubusercontent.com`) is fetched **without** the
  token, so a private-repo install or update 404s. Those hosts do honor
  `Authorization: token …`, so `download_auth.py` adds it, using the store's own
  configured token, and only for exact GitHub hostnames (never a mirror):
  - **Marketplace:** the manager's `session` is replaced, after its constructor,
    with a stand-in whose `get()` adds the header. After setup that attribute is
    used only for downloads; the GitHub API and catalog clients keep the real
    session. The constructor is wrapped too, since every reload builds a new
    manager. The hook checks that `_async_download_url` still downloads through
    `self.session.get`, and stands down (with a Repair) if it does not.
  - **HACS:** `HacsBase.async_download_file` is wrapped to pass `headers=`.
  The Marketplace backs up an integration before replacing it and restores it
  when a download fails, so a failed private download leaves the old version in
  place (HACS deletes it first, which is why that path mattered so much).
- **Marketplace: a reload applies a new token.** It reads its token once, at
  setup, has no update listener, and its unload waits for running installs, so
  the integration writes the token and reloads it (deferred until Home
  Assistant has started). Health compares the token the RUNNING manager holds.
- **HACS: a restart is required to apply a new token.** HACS reloads itself on
  any config-entry change, and that reload is unsafe (it forwards its
  `switch`/`update` platforms in a deferred startup stage, so an
  externally-triggered reload leaves HACS in `FAILED_UNLOAD`). So the token is
  written with HACS's update listener suppressed, and a Repair asks for a
  restart. Either way, a *static* long-lived token is the right fit; a rotating
  one is intentionally not used.
- **Re-auth reverts the token.** If the token ever goes invalid, the
  Marketplace's re-auth (and its "Connect GitHub") writes a fresh public-only
  device token over yours. This integration
  detects that drift and re-injects — but keep your token long-lived so
  re-auth isn't triggered in the first place.
- **The token lives in two places** once injected: this integration's config
  entry and the Marketplace's (or HACS's). Both are inside Home Assistant's `.storage`.
- **Officially unsupported, but not blocked.** Nothing in the Marketplace
  prohibits a capable token; you are simply supplying one it wasn't designed to
  be given. A future Home Assistant release *could* add a visibility or
  token-origin check, or move the download code: re-verify after every Home
  Assistant release (the download Repair is the early warning).
- Private repos still must be **valid HACS repositories** (correct structure /
  `hacs.json` / releases). Being private changes none of that.

## License

MIT © Jetson Controls
