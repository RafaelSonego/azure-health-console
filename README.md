# Azure Health Console

> **Disclaimer:** Azure Health Console is an independent, MIT-licensed open-source project and is not affiliated with,
> endorsed by, or sponsored by Microsoft Corporation.

A local, **read-only** view of Azure health for incidents and busy periods. Open it in your browser and see:

- **what's wrong right now** across the subscriptions you care about,
- **any resource or resource group**, its health, what it depends on, and what happened to it lately,
- **what would stop you scaling** before a peak (quota, subnets, single points of failure, certificates),
- **ServiceNow incidents and New Relic alerts** matched to the Azure resources they name.

It runs on your machine with your own `az login` session, so it sees exactly what you can see (PIM roles
included) and **never changes anything**. Every request is a read: [`AZURE-CALLS.md`](AZURE-CALLS.md) lists each
one, and `--log-calls` prints them as they go out.

What changed in each version is in [`CHANGELOG.md`](CHANGELOG.md). MIT licensed ([`LICENSE`](LICENSE)).

## Contents

- [Requirements](#requirements): what it needs to run, and what each feature needs on top
- [Install](#install)
- [First run](#first-run)
- [Try it without Azure: the demo](#try-it-without-azure-the-demo): a local AKS-sized cluster behind a fake Azure, for development
- [Set up your saved scopes](#set-up-your-saved-scopes)
- [Using it](#using-it): one page per feature, in [docs/features](docs/features/README.md)
- [Connecting ServiceNow and monitoring tools](#connecting-servicenow-and-monitoring-tools)
- [Permissions](#permissions): what each feature needs, the recommended access, a custom role
- [How far back you can look](#how-far-back-you-can-look): each history source's limit, measured
- [Configuration reference](#configuration-reference)
- [How health is decided](#how-health-is-decided)
- [Commands](#commands)
- [Troubleshooting](#troubleshooting)
- [For maintainers](#for-maintainers): development, what it's built with, releasing

---

## Requirements

**To run it:**

- The **Azure CLI** (`az`): the [install line](#install) installs it on a Mac with Homebrew or on Windows with
  winget. You sign in from the console's page (**Sign in**), or with `az login` beforehand.
- **Python 3.11 or later** and **pipx**, unless you install with Homebrew, which brings its own Python. The
  [install line](#install) says what's missing; [Prerequisites](#prerequisites) has the commands per system.
- An Azure account with **Reader** on what you want to look at (see [Permissions](#permissions)). PIM roles work:
  activate them, then click **Refresh access** (in your account menu, top right).
- A browser. The console runs on `127.0.0.1` and sends nothing about you anywhere else; besides Azure and the tools
  you connect, it reads only public pages: Azure's status feed, this app's PyPI page (whether a newer version is
  out, every 6 hours, `updates.check`) and, when About opens, its PyPI and pypistats.org numbers; `azure-health-console upgrade` reads this
  app's GitHub release files when you run it.

That's enough for most of the console. **What each feature needs** (roles, the exact actions for custom roles, and
what the page shows without it) is in [Permissions](#permissions); **Access → What the console needs** checks your own
access against it, in the scope you picked. A personal tenant usually has none of the paid parts (Defender, Container
Insights, ServiceNow, New Relic); the console works there too, with the platform checks, health, timeline and the rest.

## Install

One line installs it, and the same line upgrades it later. It checks the release's signature before anything is
installed. On a Mac with Homebrew, and on Windows with winget, it also installs the Azure CLI if you don't have it;
anything else your computer is missing, it names with the command to run.

**It never installs into your own Python.** Homebrew and pipx each give the console a Python environment of its
own, with its dependencies inside it, and put only its command on your `PATH`: nothing is added to your user or
system Python, other tools can't break it, and uninstalling removes it all. The one exception is pipx itself on
Windows, which the line installs for your user (`pip install --user pipx`, as pipx's own guide does) when it's
missing. Don't `pip install` the console outside a virtual environment; see [pip, pipx or brew?](#install-by-hand).

**macOS or Linux** (Terminal):

```bash
curl -fsSL https://raw.githubusercontent.com/RafaelSonego/azure-health-console/main/install.sh | sh
```

**Windows** (PowerShell):

```powershell
irm https://raw.githubusercontent.com/RafaelSonego/azure-health-console/main/install.ps1 | iex
```

Then start it:

```bash
azure-health-console             # starts it and opens your browser
```

If you aren't signed in to Azure, the page's **Sign in** button does it for you (see [First run](#first-run)).
If the line says *Open a new terminal*, do that first: the command was just added to your `PATH`.

Tested on macOS and on Ubuntu 22.04 and 24.04. Windows hasn't been tested on a real machine yet; please
[open an issue](https://github.com/RafaelSonego/azure-health-console/issues) if something breaks.

**What the line does:** on a Mac with Homebrew it installs with Homebrew, then the Azure CLI (`brew install --cask
azure-cli`) if it's missing. Everywhere else it uses
[pipx](https://pipx.pypa.io): it finds Python 3.11 or later (on Windows it installs pipx for your user if it's
missing), downloads the release's signed list of files, checks the signature, then installs with pip refusing any
file whose SHA-256 isn't on that list. [Check what you install](#check-what-you-install) has the details. To install
a version other than the newest, set `AHC_VERSION` first: `curl … | AHC_VERSION=1.2.0 sh`, or
`$env:AHC_VERSION = "1.2.0"` in PowerShell.

**Would rather read it first?** Download it, read it, then run it:
`curl -fsSLO https://raw.githubusercontent.com/RafaelSonego/azure-health-console/main/install.sh`, then
`sh install.sh`. On Windows: `irm <the URL above> -OutFile install.ps1`, then
`powershell -ExecutionPolicy Bypass -File .\install.ps1` (Windows blocks a downloaded script otherwise).

### Prerequisites

Where it can, the line installs these too. Where it can't (it never runs `sudo`), it stops if Python or pipx is
missing, and ends with *Still needed: the Azure CLI* and the command, since the console installs and starts without it.

| | macOS | Windows (PowerShell) | Linux (Debian/Ubuntu) |
|---|---|---|---|
| Azure CLI | the line installs it with Homebrew; else `brew install --cask azure-cli` | the line installs it with winget; else `winget install --exact --id Microsoft.AzureCLI` | `curl -sL https://aka.ms/InstallAzureCLIDeb \| sudo bash` |
| Python 3.11+ | not needed with Homebrew; else `brew install python` | `winget install --exact --id Python.Python.3.14` | `sudo apt install python3` (22.04: `python3.11 python3.11-venv`) |
| pipx | not needed with Homebrew (for a chosen version, the line installs it with Homebrew); else `brew install pipx` | the line installs it | `sudo apt install pipx` |

The console signs in through the **Azure CLI** (`az`). Without it the console still starts, and its page says
*Install the Azure CLI to continue* with a link to Microsoft's instructions. Other Linux distributions: see
[Microsoft's Azure CLI instructions](https://learn.microsoft.com/cli/azure/install-azure-cli) and
[pipx's](https://pipx.pypa.io/stable/installation/).

Your settings, saved scopes and Watchlist live in `~/.config/azure-health-console/` (`%USERPROFILE%\.config\azure-health-console\`
on Windows), outside the install, so upgrades and an uninstall keep them; [Remove everything](#remove-everything)
clears them too.

### Upgrade

When a newer version is out, the console's account menu (top right) shows a dot, and the menu line gives the one
command for how you installed it.

| Installed with | Upgrade |
|---|---|
| Homebrew | `brew upgrade azure-health-console` |
| pipx on macOS or Linux | `azure-health-console upgrade`, then restart the console |
| pipx on Windows | stop the console (Ctrl+C in its window), then run the install line again |

`azure-health-console upgrade` checks the new release's signature with the key inside the version you already have,
so a key swapped on GitHub later wouldn't pass. The install line does the same when it finds the console installed.
`--dry-run` downloads and checks but installs nothing; `--to 1.2.0` installs that version instead of the newest.
Versions before 1.3.0 don't have `upgrade`: run the install line once. Don't use `pipx upgrade`: it doesn't check
the files.

**Try a pre-release.** Before a version is released, release candidates (`2.0.0rc1`, `2.0.0rc2`…) are published for
testing. Nothing installs them unless you name one: the install line, `upgrade` and the account menu's dot only ever
offer final releases, and Homebrew never gets them. To try one, with its files checked like any release:
`azure-health-console upgrade --to 2.0.0rc1` (a pipx install), or set `AHC_VERSION=2.0.0rc1` before the install line
(it then uses pipx, even on a Mac with Homebrew). **Installed with Homebrew?** The tap holds only the newest
release, so both stop and print the commands to run the candidate next to it instead (with `brew install pipx`
first if you don't have pipx): `pipx install --suffix=-rc "azure-health-console==2.0.0rc1"`, then
`azure-health-console-rc serve --port 8766` (pip checks no signature this way). When the final release is out,
`upgrade` offers it to a candidate as to any older version; an `-rc` copy
upgrades under its own name (`azure-health-console-rc upgrade`), leaving the Homebrew one alone.

### Install by hand

For a machine that won't run a downloaded script. The one line above is still the easiest way, and it does all of
this for you.

**Homebrew (macOS):**

```bash
brew install --cask azure-cli    # once, if you don't have az yet
brew install rafaelsonego/tools/azure-health-console
```

**Does a plain `pipx install azure-health-console` work?** Yes, the package is on PyPI as usual, but pip checks
nothing about where it came from: it installs whatever PyPI or a mirror serves. The steps below make sure it's the
file the release pipeline built, dependencies included. `brew install` checks the hashes in the tap's formula, not
the release's signature; [Check what you install](#check-what-you-install) shows how to compare the two.

<details>
<summary><strong>pipx with every check, step by step</strong> (what the line does, to run or read each check yourself)</summary>

**pipx, macOS or Linux** (Terminal), with the [prerequisites](#prerequisites) installed:

```bash
V=2.0.0   # the version to install: the newest is at the top of the Releases page
mkdir -p ~/Downloads/azure-health-console-$V && cd ~/Downloads/azure-health-console-$V
R=https://github.com/RafaelSonego/azure-health-console/releases/download/v$V
curl -fsSL -O $R/SHA256SUMS.txt -O $R/SHA256SUMS.txt.sig -O $R/constraints.txt
curl -fsSL -o release-signing.pem https://raw.githubusercontent.com/RafaelSonego/azure-health-console/v$V/healthconsole/release-signing.pem
openssl dgst -sha256 -verify release-signing.pem -signature SHA256SUMS.txt.sig SHA256SUMS.txt   # must say "Verified OK"
shasum -a 256 -c SHA256SUMS.txt --ignore-missing                                                # must say "constraints.txt: OK"
pipx upgrade-shared
pipx install --force "azure-health-console==$V" --pip-args="--require-hashes -c constraints.txt"
```

**pipx, Windows** (PowerShell; `openssl` comes with [Git for Windows](https://git-scm.com/download/win)):

```powershell
$V = "2.0.0"   # the version to install: the newest is at the top of the Releases page
New-Item -ItemType Directory -Force "$HOME\Downloads\azure-health-console-$V" | Set-Location
$R = "https://github.com/RafaelSonego/azure-health-console/releases/download/v$V"
foreach ($f in "SHA256SUMS.txt", "SHA256SUMS.txt.sig", "constraints.txt") { Invoke-WebRequest "$R/$f" -OutFile $f }
Invoke-WebRequest "https://raw.githubusercontent.com/RafaelSonego/azure-health-console/v$V/healthconsole/release-signing.pem" -OutFile release-signing.pem
& "$env:ProgramFiles\Git\usr\bin\openssl.exe" dgst -sha256 -verify release-signing.pem -signature SHA256SUMS.txt.sig SHA256SUMS.txt   # must say "Verified OK"
$listed = (Select-String '  constraints\.txt$' SHA256SUMS.txt).Line.Split(' ')[0]
if ((Get-FileHash constraints.txt).Hash.ToLower() -ne $listed) { throw "constraints.txt isn't the released file: stop here" }
pipx upgrade-shared
pipx install --force "azure-health-console==$V" --pip-args="--require-hashes -c constraints.txt"
```

If a check doesn't say what's shown, stop: don't install, and [open an issue](https://github.com/RafaelSonego/azure-health-console/issues).
To upgrade by hand, download into a new folder as above, but replace the `openssl`/`shasum` lines with
`azure-health-console verify` (it must end with "Verified": it checks with the key inside your installed version).

</details>

**pip, pipx or brew?** brew and pipx each give the console its own Python environment and put its command on your
`PATH`. pip is only for a virtual environment you made yourself, such as the one [from the source](#from-the-source)
uses: outside one, macOS has no `pip` command and Homebrew's Python refuses (`externally-managed-environment`).
Deactivate a virtual environment (`deactivate`) before installing with brew or pipx.

### Check what you install

The release pipeline lists every file of a release with its SHA-256 in `SHA256SUMS.txt` and signs that list with a key
that never leaves Azure Key Vault: `SHA256SUMS.txt.sig` on the
[GitHub release](https://github.com/RafaelSonego/azure-health-console/releases). `constraints.txt`, on that list,
names the exact version and SHA-256 of every package pip installs, the console's own wheel included, so
`--require-hashes -c constraints.txt` refuses anything else, from PyPI or a company mirror alike.

- **First install:** the public key comes from this repository. The install scripts carry the same key as
  `healthconsole/release-signing.pem` (the tests check it). Its fingerprint is
  `873cc6a6353d51196dfa4fcb6b87fed1556897ec2cc79be0477e33429a65e8ab`; check it with
  `openssl pkey -pubin -in release-signing.pem -outform DER | openssl dgst -sha256`.
- **Upgrades:** `azure-health-console upgrade`, `azure-health-console verify [folder]` and the install line on a
  machine that has the console check the signature with the key built into the version you already have, so a key
  swapped on GitHub later wouldn't pass, then each file against the list.
- **Homebrew** installs the dependencies from the release's `requirements-release.txt`, each one checked by its hash.
  To check the formula: download and verify `SHA256SUMS.txt` as above, then compare `grep tar.gz SHA256SUMS.txt` with
  `brew cat rafaelsonego/tools/azure-health-console | grep sha256`.

### From the source

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[test]"
.venv/bin/python -m healthconsole serve --open
```

Every dependency is plain Python (PDF export included), so nothing else needs installing. The version `pip show`
reports for this editable install is the one it was first installed with; the code is your working tree.

### Uninstall

Remove it the way you installed it:

| Installed with | Uninstall |
|---|---|
| Homebrew | `brew uninstall azure-health-console`, then `brew untap rafaelsonego/tools` if you don't use the tap for anything else |
| pipx | `pipx uninstall azure-health-console` |
| From the source | delete the repo folder (the `.venv` is inside it) |

This keeps your settings, cache and saved secrets, so a reinstall picks up where you left off. The Azure CLI, Python
and pipx stay too; remove them with the same tool you installed them with (for example `brew uninstall --cask
azure-cli`, `winget uninstall --exact --id Microsoft.AzureCLI`, `sudo apt remove azure-cli`) if nothing else uses
them.

### Remove everything

For a fresh start, uninstall it as above, then delete its settings, cache and the secrets it saved.

**macOS:**

```bash
brew uninstall azure-health-console 2>/dev/null
pipx uninstall azure-health-console 2>/dev/null
rm -rf ~/.config/azure-health-console ~/.cache/azure-health-console
security dump-keychain | grep -E '"svce"<blob>="(Azure Health Console|azure-health-console)' \
  | sed 's/.*="//; s/"$//' | sort -u \
  | while read -r s; do while security delete-generic-password -s "$s" >/dev/null 2>&1; do :; done; done
hash -r
```

**Windows (PowerShell):**

```powershell
pipx uninstall azure-health-console
Remove-Item -Recurse -Force "$HOME\.config\azure-health-console", "$HOME\.cache\azure-health-console" -ErrorAction SilentlyContinue
```

Then remove the secrets in **Credential Manager** → **Windows Credentials**: every entry named *Azure Health
Console - …* (or *azure-health-console*).

**Linux:**

```bash
pipx uninstall azure-health-console
rm -rf ~/.config/azure-health-console ~/.cache/azure-health-console
```

Then remove the secrets from your Secret Service (for example Seahorse, *Passwords and Keys*): every item named
*Azure Health Console - …*. Without a Secret Service the console keeps no secrets, only the `AHC_…` environment
variables you set yourself.

Exported reports stay in the `exports` folder wherever you ran the console.

---

## First run

1. **Sign in:** nothing to do beforehand (or run `az login`, or `az login --tenant <your-tenant-domain>`, first if
   you prefer). When you aren't signed in, the page shows a "Sign in to Azure" screen: **Sign in** runs `az login` for you (your browser opens), **Use a code instead** shows a
   code to enter at microsoft.com/devicelogin on any device, or run the command it shows yourself. Its **Tenant** box
   adds `--tenant`: a personal account, or a tenant that asks for multi-factor sign-in, needs it. It carries on by
   itself once you're signed in. Later, **Switch account or tenant** (in your account menu, top right) does the same
   to switch account or tenant (pick **another tenant** and type its ID or domain, e.g. a personal tenant on another
   account), or after activating a PIM group. **Sign out** (same menu, under your account's name) runs
   `az logout --username <account>` after asking: only that account is signed out, others stay. Both change the Azure CLI's sign-in on your machine, so terminals see it too. Only the
   local console has these buttons.
2. **Start it:** `azure-health-console` (or `python -m healthconsole serve --open`). It listens
   on `http://127.0.0.1:8765`, your machine only (another port if that one is busy). It prints (and with `--open`,
   opens) an address carrying your key: open it once per browser and `http://127.0.0.1:8765` keeps working there,
   restarts included. The page keeps the key for its own address and sends it with every request; another user,
   program or website (a page on another port included) can't use the console without it. The key travels after a
   `#` in that address, which the browser never sends anywhere. It's kept in `cache_dir/launch-key`, readable only by
   you; delete it to make a new one. A key file anyone else could read or change is replaced, never used.
3. **Pick a scope:** the page opens on **Triage** with nothing selected, so it hasn't queried anything yet.
   In the Scope bar, choose **Subscriptions ▾** (or a saved scope), then press **Apply**.
4. **Look around:** Triage fills in within seconds. Click anything listed to open it.

Before your first incident, take two minutes to [save a scope or two](#set-up-your-saved-scopes) and open with
one, so step 3 is done before you look.

---

## Try it without Azure: the demo

A source checkout can run the console against a local, AKS-sized Kubernetes cluster (39 fake nodes in 7 pools, real
problem pods) behind a fake Azure, with no tenant, `az login` or cost. It's for developing and trying the AKS views;
it isn't in the installed package. Needs Docker Desktop (running), `kind`, `kubectl` and Python 3.11+.

```bash
git clone <this repository> && cd azure-health-console
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
demo/cluster/up.sh                  # builds the cluster; ~3 min the first time
.venv/bin/python -m demo.run        # http://127.0.0.1:8799; then Browse → demo-shop-rg → demo-shop-aks
demo/cluster/down.sh && rm -rf demo/.state   # clean up when done
```

What's in it, and what it doesn't cover: [`demo/README.md`](demo/README.md). To use your real Azure resources from a
source checkout instead, see [From the source](#from-the-source) and [First run](#first-run).

---

## Set up your saved scopes

A **saved scope** is a name for a whole Scope bar: subscriptions, resource groups, tag filters and the ServiceNow
and New Relic connections, applied in one pick, e.g. *Prod* and *NonProd*. It's the one way to remember what you
look at: alert rules watch one, the `readiness` command takes one, and **Open with** picks what the page opens on.

1. Set up the Scope bar (subscriptions, tag filters, resource groups) and **Apply**.
2. **Saved scopes ▾ → Save current as…** and give it a name.
3. **Settings → General → Open with:** nothing (no queries until you pick), every subscription, or one of your
   saved scopes. It's saved as soon as you change it.

They're kept in a small file on your machine, never in the repo, so subscription names aren't committed anywhere.

**Coming from favourites (before 1.0.0)?** `favourite_subscriptions`, `favourite_resource_groups`, `tag_filters` and
`triage.scope` still work, as a saved scope called *Favourites* (and *Favourite groups* for the groups). Triage,
Settings and the Saved scopes menu say so, with **Move them into saved scopes**: one click writes them as saved
scopes and Open with under this tenant and removes the old keys (the previous file is kept as `config.yaml.bak`).

### Editing the file yourself

| System | File |
|---|---|
| macOS / Linux | `~/.config/azure-health-console/config.yaml` |
| Windows | `C:\Users\<you>\.config\azure-health-console\config.yaml` |

Create it if it doesn't exist. To keep it elsewhere, set `AHC_CONFIG` to its path, or pass `--config <path>`
before any command. The console uses settings, health profiles, the Watchlist and its own data only from files and
folders no other account can change (on macOS and Linux: yours or root's, without write access for others, folders
above included). Yours are tightened for you; anything else stops with the `chmod` to run. A settings or profile file
over 1 MB (256 KB for a profile) isn't read. Everything is per **tenant**, because the same person often works in more than one; name the
tenant whichever way is easiest:

| Key | Example | When to use |
|---|---|---|
| `"*"` | `"*":` | you use one tenant; applies to every tenant |
| the tenant's domain | `contoso.onmicrosoft.com:` | readable; `az account show --query tenantDefaultDomain -o tsv` |
| the tenant ID | `00000000-0000-0000-0000-000000000000:` | if you already have it |

```yaml
# ~/.config/azure-health-console/config.yaml
tenants:
  contoso.onmicrosoft.com:
    open_with: Prod              # none | all | a saved scope's name
    saved_scopes:
      - name: Prod
        subscriptions:
          - "app-*-002"          # app-dev-002, app-qa-002, app-stage-002, app-prod-002…
          - "app-*-003"
        resource_groups: ["*-checkout-*"]   # optional: only these groups
        tag_filters: {costcenter: "1234567"}  # optional: only groups with this tag
```

Saved scopes belong to one tenant (they name its connections), so they need its domain or ID, not `"*"`. No scope
can be called `none` or `all`.

| Pattern | Matches |
|---|---|
| `app-prod-002` | exactly that subscription |
| `app-*-002` | every environment of `app-…-002` |
| `*-002` | every subscription ending in `-002` |

Matching ignores case. Quote patterns that start with `*`, as YAML requires: `"*-002"`.

**Check it:** `azure-health-console config` (or `python -m healthconsole config`) prints the file in use, the
tenant entry that matched, each saved scope with how many subscriptions its patterns pick, and Open with. A typo in a setting name is rejected with
a clear message instead of being ignored. Then click **Reload from file** in Settings (or restart the console).

---

## Using it

Each feature has its own page in [docs/features](docs/features/README.md): what it shows, how you get there and back.

- [Getting around](docs/features/getting-around.md): the Scope bar, the tabs, personas, search and links
- [Summary](docs/features/summary.md): one page per audience, and the guides by role
- [Triage](docs/features/triage.md): what's wrong now, across the scope
- [Investigate](docs/features/investigate.md): what happened at a time: logs, changes, a pod at a minute
- [Security](docs/features/security.md): exposure, vulnerabilities and the access audit
- [Cost](docs/features/cost.md): what the scope costs and what changed
- [Readiness](docs/features/readiness.md): before a peak
- [Browse](docs/features/browse.md): resource groups, their resources and checking a group
- [A resource](docs/features/resource.md): a resource's page and its tabs, AKS clusters included
- [Secrets](docs/features/secrets.md): Key Vault and app registration expiry
- [Network](docs/features/network.md): the scope's networks
- [ServiceNow](docs/features/servicenow.md): incidents and changes for what you look at
- [Monitoring tools](docs/features/monitoring-tools.md): New Relic and other connected tools
- [Watchlist](docs/features/watchlist.md): what you keep an eye on
- [Alerts](docs/features/alerts.md): the console's own alerts, and Is this alert right?
- [Access](docs/features/access.md): your access and PIM
- [Settings](docs/features/settings.md): settings and the console's logs

## Connecting ServiceNow and monitoring tools

**Settings → Integrations.** Every connection is read-only and off until you turn it on, and each card says
what's still missing (a field, a password or key, or a sign-in).

**They belong to a tenant:** everything on the page (connections and their keys) is saved for the tenant you're
signed in to, under `tenants.<domain or ID>.integrations`. Switching tenant switches the tabs, the Scope bar's
connection pickers and the Triage cards. If two tenants use the same instance, add it in each.

**ServiceNow:** one card per connection (e.g. *SN Prod* and *SN NonProd*), each with:
- the instance URL and its sign-in, one of:
  - **Username and password** — e.g. a service account with read access to the tables below. Simple, but many
    SSO instances block basic auth over the REST API (the browser login works, yet the API returns 401), so use
    OAuth there.
  - **OAuth: sign in with your own ServiceNow login** — you authenticate in the browser (single sign-on and MFA
    included) and the console keeps a refresh token; reads run as you. An admin registers one OAuth app on the
    instance once, then every user self-serves — see [the setup below](#servicenow-oauth-setup).

  The account sees only what ServiceNow's read rules allow it: when it can't read a table's records, the tab says so;
- the tables to read (`incident`, `change_request`, `task_ci` (a change's affected CIs), `change_task`, `em_alert`,
  `em_event`; one the instance doesn't have, or you can't read, is reported and skipped), the **incident filter**
  (default `active=true`; Resolved, Closed and Canceled incidents are left out whatever it says unless **Also list
  resolved incidents** is ticked, `include_resolved`), the fields where Azure names are looked for, how many **days back and ahead**
  changes are listed (30 and 14), **how many at most** (incidents 2,000, highest priority first; changes 5,000 each for
  open and closed; read a page at a time, and the tab says when a cap is reached or ServiceNow hid some), and a change's extra fields to look in (`justification`, `implementation_plan`,
  `backout_plan`, `test_plan`, `business_service`).

<a id="servicenow-oauth-setup"></a>
**Setting up ServiceNow OAuth (one-time, by an admin).** Use this when basic auth is blocked, which is common on
SSO instances. One app registration covers every user; nobody needs a per-user key.

1. In ServiceNow: **System OAuth → Application Registry → New → Create an OAuth API endpoint for external
   clients**. On newer releases it's listed under **[Deprecated UI]** — that one is correct; the "New Inbound
   Integration Experience" wizard doesn't produce the right record.
2. **Name** it, and set the **Redirect URL** to the exact value the console shows on the ServiceNow card (use its
   Copy button). It includes the console's host and port, so start the console on a fixed port
   (`--port 8765`) and open it the same way each time — a mismatch gives `Invalid redirect_uri` at sign-in.
3. Set **Scope Restriction** to **Broadly scoped**. The default **Securely scoped** issues a token that can't read
   the tables, so every read returns **403 even as admin** — this is the easiest step to miss.
4. Turn on **PKCE** if the option is there (the console uses it).
5. **Submit**, then reopen the app and copy the **Client ID** and **Client Secret**.

Then in the console's ServiceNow card: choose **OAuth: sign in with your own ServiceNow login**, enter the
instance, Client ID and Client Secret, **Save** (stores the secret), then **Sign in with ServiceNow** and approve
in the browser. **Test connection** should now read. What's readable still depends on the signed-in user's roles
(e.g. `itil` for incidents and changes; the Event Management plugin and `evt_mgmt_operator` for `em_alert`/
`em_event`) — a table the account can't read, or the instance doesn't have, is reported and skipped.

**Monitoring tools:** one card per connection (e.g. *NR Prod* and *NR NonProd*). **New Relic** connects today:
region, account IDs and a **User API key** (`NRAK-…`; it sees what its user sees). Datadog and Grafana aren't offered
until they connect; one already in a config file still loads and shows its card.

**Test connection** checks exactly what's typed and saves nothing; it says who you're signed in as and what's
readable. **Save** keeps the fields in `config.yaml` and the secret in your keychain.

**Where secrets go:** passwords, client secrets, tokens and API keys go to your **OS keychain** (macOS Keychain,
Windows Credential Manager, Linux Secret Service), named for what they hold (e.g. *Azure Health Console - NR Prod
(API key)*). They're never written to `config.yaml`, shown again, or logged. Where the keychain is blocked, set the
environment variable each card names (e.g. `AHC_MONITOR_NR_PROD_API_KEY`) before starting the console. A ServiceNow
secret from the environment (`AHC_SERVICENOW_PASSWORD`, `AHC_SERVICENOW_CLIENT_SECRET`) is sent only to the instance
`AHC_SERVICENOW_INSTANCE` names (e.g. `AHC_SERVICENOW_INSTANCE=yourcompany.service-now.com`), so it never reaches
another connection or an instance changed in Settings; the card says when it's held back. The console never connects
ServiceNow to an address on your own machine or its link (`localhost`, `127.x`, `169.254.x`); an internal instance
over the VPN is fine.

**Connection names** are 1 to 40 characters (letters, digits, spaces and `. _ - ( )`) and unique, ignoring case
and punctuation ("NR Prod" and "nr-prod" clash, since they'd share an environment variable).

---

## How far back you can look

Each history read goes as far back as the console offers or Azure keeps, whichever is shorter. Measured on a large
tenant (2026-11-20):

| Source | Azure keeps | The console offers |
|---|---|---|
| Activity Log (Timeline: operations) | 90 days | 30 days |
| Alerts (Timeline, Triage) | 30 days | 30 days |
| Resource changes (Timeline, Investigate, Triage) | 14 days | up to 14 days, said when a longer window is picked |
| Platform metrics (Metrics tab) | 93 days | 90 days |
| Application Insights (Investigate, a resource's Application Insights tab) | 30 days by default, per component (90 or more on some) | 30 days |
| Container Insights (Workloads → Look back) | the Log Analytics workspace's retention, 30 days by default | 30 days |
| Kubernetes events (Workloads, the API) | about 1 hour (Kubernetes' own default) | what the cluster has |
| Monitoring tools' logs (New Relic) | the tool's plan | 7 days |
| OOM kills and warning events from a monitoring tool (Workloads, New Relic) | the tool's plan | 30 days (follows Look back) |
| The console's own alert history (Alerts bar) | in memory, `alerts.history_hours` (1 to 168), at most 500 per sign-in | 24 hours |

Long windows cost more: 30 days of a busy Application Insights component took about 14 s (590,000 requests) and 30
days of Container Insights about 10 s, against under a second for the last hour.

## Performance and scale

Measured on a large tenant (well over a hundred subscriptions, tens of thousands of resources), from an empty cache.
Anything read from Resource Graph costs about the same for 10 subscriptions as for a hundred, so the scope's size rarely
matters; what fans out (one call per subscription or resource) is read only where you open it, never behind Triage or a
timer.

| What | First read | How it scales |
|---|---|---|
| Triage (8 cards) | 3–4 s | one query per card, whatever the scope |
| Security, Network, Search, Billed while idle | 1–7 s | one or a few queries, whatever the scope |
| A resource's health | 4–8 s for most types, then Azure's detectors fill in (up to ~25 s more; 30 s for a slow Logic App detector) | per resource |
| A resource's tabs | 0.1–3 s each; Diagnostics shows each detector as it answers (Function Apps ~50 s for all of them) | per tab |
| A Key Vault's page | grows with the vault: Azure lists 25 secrets a page, so the page reads at most the first 1,000 secrets and 1,000 keys and says when there are more; **Secrets & certificates** reads them all | per vault |
| Activity Log (busy resource) | ~3 s | four time slices read at once |
| Access, first open | ~3 s, then cached | reads you, your groups and roles |
| Cost card (subscription or group) | milliseconds once stored; a subscription not stored yet 4–12 s (two queries side by side) | the cost store |
| Cost view | milliseconds once stored; the first read ~20 subscriptions a minute (Azure's throttle) | the cost store, filled in the background |
| Secrets | one read per vault, when you open it | per vault |
| Is this alert right? | 1–1.5 s for an Azure alert (7 days at the rule's own window in one read); about 2 s for a 5-minute New Relic condition (7 queries, 4 at a time); only when clicked, kept 15 minutes | per alert |

A refused read is answered from memory for 5 minutes (an unreachable private cluster for 2), and a read on screen
waits at most 20 s on Azure's throttling before it says so; background jobs wait it out.

## Permissions

The console only reads, and only what your account can already read. Nothing here is required up front: where
something is missing, the page says what and how to get it. **Access → What the console needs** checks each row below
against your own roles in the scope you picked (✓ what you have, *activate* what a PIM-eligible role would give, ✗ what
neither does), worked out from what your roles allow, so custom roles count.

**Recommended access** for everything: **Reader** on the subscriptions (Cost included), **Azure Kubernetes Service
Cluster User Role** and **Azure Kubernetes Service RBAC Reader** on the clusters, **AcrPull** on the registries.
Or one custom role that holds exactly that: **Access → What the console needs → Download the custom role**
(`azure-health-console-reader.json`: `*/read`, the AKS user credential, Kubernetes objects other than secrets, registry
images). Set its `AssignableScopes`, then `az role definition create --role-definition azure-health-console-reader.json`.
Plus the settings in the table that aren't roles (Defender plans, Container Insights).

| Feature | Needs | Exact actions (for a custom role) | Without it |
|---|---|---|---|
| Triage, Browse, health, metrics, timeline, Readiness, Search, Secrets (names and dates), Network | **Reader** on the subscriptions | `*/read` | Subscriptions you can't read aren't in the scope picker; resources you can't read show as not readable |
| Cost | **Cost Management Reader** or **Reader** on the subscriptions (a resource group's costs: on the group). Some offer types (sponsorships, some credit-based subscriptions) have no Cost Management at all | `Microsoft.CostManagement/*/read`, `Microsoft.Consumption/*/read` | The Cost card names the subscriptions it couldn't read and the role to ask for |
| Access audit, Check someone's access | **Reader** on the subscriptions (role assignments and PIM records) | `Microsoft.Authorization/*/read` | Those subscriptions are read resource group by resource group from Resource Graph; groups still refused can't be told from PIM activations |
| AKS Workloads, Nodes, pod logs, Running image | **AKS Cluster User Role** and a Kubernetes read role (**AKS RBAC Reader**, or a `view` binding), plus a network path to the API server (VPN for private clusters) | `Microsoft.ContainerService/managedClusters/listClusterUserCredential/action`; data `Microsoft.ContainerService/managedClusters/*/read` | Workloads and Nodes name the role, binding or network path that's missing; platform metrics and Container Insights still show |
| Vulnerabilities: find tags (registry images) | **AcrPull** on the registries (or *Container Registry Repository Reader* where it uses repository permissions), and a network its firewall allows (often VPN) | `Microsoft.ContainerRegistry/registries/pull/read`, or data `…/repositories/content/read` | The image's digest still shows; the page says what refused |
| Access audit (group members), Check someone's access | Your account can read groups' members and other users in **Microsoft Graph** (the default for members; some tenants restrict it) | none (directory setting) | The audit names the groups whose members couldn't be listed; the user search shows Graph's refusal |
| Apps & identities, Who can act on it, Secrets → app registrations, apps in the graph, Check someone's access for an app | Your account can read service principals and app registrations in **Microsoft Graph** (the default for members) | none (directory setting) | Apps show by object ID; an app registration Graph doesn't show is counted under *Not readable* |
| Vulnerabilities: findings, Recommendations from Defender | **Defender for Servers** and **Defender for Containers** turned on (paid plans, a setting, not a role); the free tier gives some recommendations | none (setting) | Only the platform checks show (AKS versions and node images, runtimes, TLS); Advisor's recommendations still show |
| AKS dependencies of a workload | **Reader** on the cluster's subscription (managed identities and their federated credentials, role assignments, Cosmos DB role assignments); for its configuration, the AKS roles and network path above | `*/read` | Without the Kubernetes API the list comes from the workload identity's roles alone, and says so |
| AKS workload details | As AKS Workloads (above); its CPU and memory history from **Container Insights** or a monitoring tool; the app's heap from the monitoring tool (New Relic's APM agents) | `*/read` | Each part says what it couldn't read |
| AKS logs and pod history (Container Insights) | **Container Insights** turned on for the cluster (a setting), and **Reader** on the cluster or **Log Analytics Reader** on its workspace | `*/read` | Workloads says Container Insights isn't available and shows the other layers |
| Key Vault expiry (Secrets, a vault's page) | **Reader** on the vault: names and dates only, never values. Data roles like *Key Vault Secrets User* aren't enough. A vault firewall that doesn't allow trusted Azure services blocks it | `*/read` | The page says the firewall or role refused it |
| vCPU quota (Readiness) | **Reader** on the subscription | `*/read` | That check is skipped and named |
| Investigate | **Reader** on the Application Insights components; on API Management for its loggers and gateway logs; on the AKS clusters for the pod's Container Insights rows | `*/read` | Each step names what it couldn't read |
| Resource Health | the `Microsoft.ResourceHealth` provider registered in the subscription | none (registration is a write, so the console never does it) | That signal is reported as not registered |
| Diagnostics | a resource type with detectors in Azure's read API: App Service, AKS, Redis, Logic Apps, Batch | `*/read` | The tab says the type has none (or that Azure refused it), links to the portal and shows Microsoft's troubleshooting guides |
| Application Insights tab | an Application Insights resource (for an app, linked to it) | `*/read` | The tab says no component is linked to the app, and how to find one |
| ServiceNow, monitoring tools (tabs, cards, alert signals) | a connection in Settings → Integrations (New Relic); the account rules below | none (their own accounts) | Their tabs and cards don't appear |
| PIM hints (Access tab, "activate" on refusals) | roles assigned through PIM | none | The tab shows your standing access only |
| Saving integration secrets | an OS keychain (macOS Keychain, Windows Credential Manager, or a Secret Service on Linux) | none | Set them as `AHC_…` environment variables instead |
| Browser notifications (Alerts) | notifications allowed for `127.0.0.1` in your browser | none | Alerts still show in the bar on every tab |

**ServiceNow:** the connection's account needs **read access to the records** of each table it reads: `incident`,
`change_request`, and when ticked `task_ci`, `change_task`, `em_alert`, `em_event`. Being allowed to call the API
isn't enough: ServiceNow counts the records a query matches, then removes every row its read rules (ACLs) keep from
that account, so an account without read access gets an empty answer, not an error. The console says so on the
ServiceNow tab, on Triage and in Test connection ("ServiceNow has 6,363 matching change_request records but shows none
to <account>"), and once for the whole connection when no table is readable. Commonly the **itil** role gives that
access, with **snc_read_only** to keep the account read-only; your ServiceNow admins know which role fits. A table
whose records are all hidden is skipped for 15 minutes (Refresh asks again).

**Which AKS credential is used:** first a local kubeconfig context for the cluster (`~/.kube/config`,
`$KUBECONFIG`, AKS desktop's folder, or `aks.kubeconfig_paths`), with the console's own Entra token; its sign-in
command is never run. Only when nothing matches does it fetch the user credential from Azure, kept in memory
(`aks.fetch_credentials: false` turns that off). PIM fixes the Azure roles; a Kubernetes binding or a network
path it doesn't.

---

## Configuration reference

All settings are optional; most are also editable in **Settings**. The annotated example is
[`config.example.yaml`](config.example.yaml). Unknown keys are rejected, so typos fail loudly.

| Setting | Default | Meaning |
|---|---|---|
| `default_tenant` | the `az` default | tenant ID to open with |
| `tenants.<key>.saved_scopes` | none | named Scope bar setups (Saved scopes ▾ writes these): `name`, `subscriptions`, `resource_groups`, `tag_filters`, `connections` |
| `tenants.<key>.open_with` | `none` | what the page opens with: `none`, `all` or a saved scope's name |
| `tenants.<key>.favourite_subscriptions`, `favourite_resource_groups`, `tag_filters` | none | before 1.0.0; read as the *Favourites* saved scope until moved |
| `path` (section), `tenants.<key>.workload_links` | none | retired in 1.5.0 with the workload Path view: still accepted so an older file loads, ignored, safe to delete |
| `tenants.<key>.alert_rules` | none | alert rules (Settings → Alerts writes these): `name`, `scope` (a saved scope) or `watchlist: true`, `signals`, `servicenow_priority`, `interval_minutes`, `notify`, `notify_recovered`, `enabled` |
| `tenants.<key>.integrations` | none | ServiceNow and monitoring connections (Settings → Integrations writes these) |
| `triage.scope` | `none` | before 1.0.0; read as Open with until a tenant has its own `open_with` |
| `triage.changes_hours` | `1` | how far back Triage looks for changes on the resources its cards list (shown under each one) |
| `triage.include_system_changes` | `false` | include changes made by Azure itself (noisy) |
| `triage.secret_scan_max_vaults` | `200` | Secrets scans automatically up to this many vaults; Readiness reads at most this many and names the rest |
| `triage.capacity_near_max_percent` | `80` | Triage lists autoscale at this share of its maximum or more (at the maximum is red) |
| `triage.resolved_hours` | `24` | resolved Service Health issues stay listed this long |
| `triage.aks_pod_check` | `false` | Triage checks AKS clusters' pods each time it reads its cards (opening, Refresh, auto-refresh), as the AKS card's button does; slower with many clusters. Off: the card is grey until you press the button |
| `triage.azure_status_feed` | `true` | the service status card reads the public Azure status feed (`azure.status.microsoft`, no token, nothing about you sent) |
| `page.remember_views` | `false` | open where you left off: the Workloads page and a workload's tab, the sections you folded, the Cost and Security pages, kept in this browser. Off: each opens on its first view, and a place is kept only while you stay on that resource (a jump such as Nodes → back to Workloads still works). Theme, layout, sorting and time windows are kept either way |
| `updates.check` | `true` | an installed copy (pip, pipx, brew) asks PyPI every 6 hours whether a newer version is out: a dot on the account button, a menu line, and About gives the upgrade command for how it was installed. Never from a checkout; nothing about you sent |
| `graph.auto` | `false` | draw dependencies on every click |
| `graph.refresh_minutes` | `5` | a graph on screen (a resource's dependencies, a group's Graph) checks again by itself this often, redrawing only the graph; 0, 2, 5, 10, 15 or 30 (0 is off) |
| `graph.depth` / `graph.max_nodes` | `2` / `60` | hops followed; stop drawing at this many resources |
| `graph.inbound` / `inbound_limit` / `inbound_scope` | `true` / `25` / `subscription` | also find what points at a resource, how many, and where to look |
| `health.window_minutes` | `15` | metric window for "now" (and for Against last week) |
| `health.compare_last_week` | `true` | read the same window a week earlier |
| `health.critical_max_severity` / `warning_max_severity` | `1` / `2` | alert severities counted as critical / warning |
| `health.alert_hours` | `24` | stateless alerts older than this are ignored |
| `health.changes_hours` | `24` | changes shown per resource |
| `health.expiry_warning_days` / `expiry_critical_days` | `30` / `7` | expiry turns yellow / red this many days before |
| `health.heuristic_limit` | `8` | metrics picked for types without a profile |
| `health.detectors` | `true` | run Azure's detectors in each check |
| `health.baseline_change_percent` | `200` | a group's metric "moved" against last week at this share or more (200 = doubled), or its inverse |
| `appinsights.failed_min` / `exceptions_min` | `5` / `10` | a component is failing now (Triage, Summary, Investigate) at this many failed requests or exceptions in the last hour, whatever last week did |
| `appinsights.critical_rate_percent` / `critical_failed_min` | `20` / `20` | it's red at this failure rate with at least this many failed |
| `appinsights.failed_rate_points` / `exceptions_percent` | `1` / `200` | it's also red when its failure rate is this many points above the same hour last week, or its exceptions reach this share of it (see [Settings](docs/features/settings.md#thresholds-app-insights-failing-now)) |
| `cost.spike_percent` | `200` | a day at this share of the usual day (median of the 7 before) is a spike |
| `security.risky_ports` | `22, 3389, 1433, 3306, 5432, 6379, 27017, 5985, 5986` | ports that are a warning when open to the internet |
| `vulnerabilities.eol_warning_days` | `90` | an App Service runtime turns yellow this many days before its end of support |
| `network.subnet_warning_percent` / `subnet_critical_percent` | `80` / `90` | subnet usage that turns yellow / red |
| `audit.keep_days` | `7` | Access audit: days its last result per scope is kept on this machine; 0 keeps nothing |
| `app_roles.refresh_hours` | `12` | every app's and managed identity's roles across the tenant (audit *Whole tenant*, Secrets, an app's check) are kept on this machine and read again in the background once this old (1–168) |
| `alerts.history_hours` | `24` | how long the Alerts bar keeps the console's own alerts (1 to 168), in memory: a restart clears them |
| `alert_check.days` | `7` | Is this alert right?: days of history read (1 to 30) |
| `alert_check.always_on_percent` / `rare_percent` | `50` / `5` | true in at least this share: *not new*; true now and in at most this share: *unusual* |
| `alert_check.change_percent` | `50` | now this much above (or below) last week counts as a change (50 = 1.5×) |
| `alert_check.min_buckets` | `24` | the fewest values before any verdict |
| `aks.kubeconfig_paths` | none | extra kubeconfig files or folders |
| `aks.fetch_credentials` | `true` | fetch the AKS user credential when no local context matches |
| `aks.memory_near_limit_percent` / `cpu_near_limit_percent` | `85` / `80` | a container near its memory limit (OOM) / CPU limit (throttled) |
| `aks.cpu_above_request_percent` / `cpu_idle_percent` | `90` / `30` | CPU above / below this share of its request |
| `aks.hpa_target_high_percent` / `hpa_near_max_percent` / `hpa_overshoot_percent` | `85` / `80` / `150` | an HPA target that's high; an HPA near its max; a metric this far past its target |
| `aks.pool_requests_percent` | `80` | past this share reserved, a node pool and its nodes are amber; a finding too when the pool can't grow |
| `aks.restarts_warning` | `5` | restarts from this many on are a warning |
| `aks.leftover_hours` / `rollout_hours` | `24` / `24` | a Failed pod older than this is left over; a rollout this recent shows |
| `aks.node_image_warning_days` / `node_image_critical_days` | `60` / `180` | node image age that turns yellow / red (Nodes and Security) |
| `aks.host_events_days` | `30` | days of Azure's own events about each node's VM on Nodes, and of a scale set's health on Instances (1 to 90; Azure keeps 90, and announces a failing host about 30 days ahead) |
| `aks.restarts_look_back_hours` / `oom_look_back_hours` / `events_look_back_hours` | `1` / `24` / `1` | Workloads' Look back on *default* |
| `aks.oom_near_limit_percent` / `oom_node_full_percent` | `90` / `95` | an OOM kill's probable cause without a kernel message: its own limit / the node |
| `watchlist_file` | `~/.config/azure-health-console/watchlist.yaml` | where the Watchlist is saved |
| `logs.dir` | `~/.local/state/azure-health-console/logs` | where this machine's log is kept (Settings → Logs) |
| `logs.keep_days` | `30` | days the log keeps, 1 to 365 |
| `profiles_dir` | `~/.config/azure-health-console/profiles` | your own health profiles |
| `exports_dir` | `exports` | where the commands write files |
| `cache_dir` | `~/.cache/azure-health-console` | where the cost store is kept (`costs-<tenant>-<account>.json.gz`, mode 600) |
| `pdf_font` | built-in | a `.ttf` for PDFs with non-Latin names |

---

## How health is decided

Nothing is hard-coded per resource type. Each resource gets:

1. **Generic signals:** provisioning state, Resource Health, fired alerts, recent changes and scaling headroom.
   Azure Service Health is not part of a resource's check: it sits in its own strip under the scope bar.
2. **Your metric alert rules:** the metric, threshold and severity your team already set, checked against now.
3. **Profiles** (`healthconsole/profiles/*.yaml`): curated metrics and thresholds for common types. Your team's own
   rule on the same metric wins.
4. **Fallback:** for other types, metrics whose names look like problems, compared with last week.
5. **Type extras** where Azure offers them: AKS pods and detectors, Key Vault expiry, App Service and Redis
   detectors.

A resource's colour is its worst signal; a group's or graph's is its worst resource.

**Your own profiles:** put a file in `~/.config/azure-health-console/profiles/`; it replaces the built-in profile
for the same `type`. Start from `azure-health-console profile-draft <resource-id>`:

```yaml
type: microsoft.cache/redis
metrics:
  - {name: serverLoad, aggregation: Maximum, operator: GreaterThan, warn: 80, crit: 90}
  - {name: cacheLatency, aggregation: Average}   # no thresholds: shown, not judged
  - {name: usedmemorypercentage, aggregation: Maximum, warn: 85, crit: 95, when_present: true}   # skipped where absent
```

A metric only some tiers have (a SQL database's DTU % exists on the DTU model, not vCore) takes `when_present: true`:
where the resource has no such metric it's left out, instead of listed as "Metric isn't available".

---

## Commands

`azure-health-console <command>` (from the source: `python -m healthconsole <command>`). Options that apply to
every command go **before** it.

| Command | What it does |
|---|---|
| `serve [--port 8765] [--open]` | the web page, on 127.0.0.1 only. No command at all does `serve --open` |
| `config` | what your config resolves to: file, tenant entry, saved scopes, Open with |
| `export <resource-id> [--format md\|pdf\|both] [--depth N]` | a resource's snapshot to `exports/` |
| `readiness --peak-end YYYY-MM-DD [--subscription <name or pattern>]… [--scope <saved scope>] [--no-deep] [--include-secrets] [--problems-only] [--format md\|pdf\|both]` | the pre-peak readiness report (default: what you open with) |
| `bench [--resource <id>] [--only a,b] [--secrets]` | times what the page does, read-only, and writes `exports/bench-*.md` |
| `profile-draft <resource-id>` | a starting health profile for that resource's type |
| `alert-check --azure <id>` or `--connection <name> --account <id> --condition "<name>" [--priority critical] [--json]` | [Is this alert right?](docs/features/alerts.md#is-this-alert-right) for one alert, as the page's button |
| `whoami` | the identity and tenant in use |

| Option | Effect |
|---|---|
| `--tenant <id>` | another tenant you're signed in to |
| `--config <path>` | another config file |
| `--log-calls` | print every request as it's sent (method and path, never tokens) |
| `-v`, `--verbose` | more detail in the terminal, including a line for every request the page makes; without it only the start-up lines, warnings and errors show |

**`bench`** runs Triage, search, a resource, its dependencies, its group, the AKS fleet and Network one after
another, each with an empty cache, and reports the wall time, the number of Azure calls, where the time goes by
kind of call, and the 15 slowest. `--secrets` adds the vault scan (opt-in: it lists secret names). Run it before
and after a change, on the same scope, to compare.

---

## Troubleshooting

| Symptom | What to do |
|---|---|
| "Something went wrong inside the console … Error ID …" | A bug in the console, not Azure. **Settings → Logs → Errors**: type the ID in the filter, open **Details**, and **Copy for a bug report** |
| "Sign in to Azure to continue" | Run the command it shows (`az login`, or `az login --tenant <id>`); the page carries on by itself. If the Azure CLI isn't installed, it links to the installer |
| "az login finished, but no account was saved: … needs a sign-in of its own" | `az login` without a tenant skipped that tenant (usually for multi-factor sign-in) and saved nothing. Press **Sign in to …** next to it, or run `az login --tenant <id>` |
| Triage is empty | No scope is applied yet: pick subscriptions in the Scope bar and press **Apply** |
| A saved scope picks the wrong subscriptions | `azure-health-console config` shows how many each scope's patterns match |
| A resource is grey with "No access to …" | The message names the role, and lists the PIM roles you could activate. Activate one, then **Refresh access**. A refused read is remembered for 5 minutes (an unreachable private cluster for 2), so reopening it answers at once; **Refresh access** or the view's **Refresh** asks Azure again |
| "This resource can't be read: it may no longer exist" | Resource Graph can list a deleted resource for a while (minutes to hours) after it's gone, so search and Browse can still show it. If **Your access here** says Azure answered 404, it was deleted; otherwise it's your access (see the row above) |
| A resource's **Cost** tab says Azure is throttling | The cost store is still reading other subscriptions in the background and uses the same allowance; try again in the time it gives, or once the first read is done |
| "Azure couldn't be reached … (the connection failed 3 times)" | The console already retried; your network or VPN dropped. Try again |
| "Azure didn't answer within …s" | One slow Azure API; only that check is affected. Try again later |
| AKS Workloads: API server not reachable | Private cluster: connect to VPN. The rest of the cluster's health still works |
| `ModuleNotFoundError` (`healthconsole`, `ruamel`, …) from a source checkout | Use `python -m healthconsole` from the repo folder. On macOS, if `~/Documents` syncs to iCloud Drive and the repo is there, iCloud damages a `.venv` inside it (files copied as `name 2.py`, packages missing, Python 3.13+ skipping files it marks hidden): make the venv outside it, `python3 -m venv ~/.venvs/azure-health-console`, and install into that |
| PDF shows `?` in names | Set `pdf_font` to a `.ttf` that covers the script |

---

## For maintainers

How the console is built (its seams, a check from click to page, the page's addresses and Back, adding a feature end
to end) is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
.venv/bin/pytest -q                                  # every test uses fakes: no Azure, keychain or ServiceNow
.venv/bin/python tools/mutation.py healthconsole/core/graph.py   # before a release: which breaks no test notices
.venv/bin/python -m flake8 . --select=E              # the pipeline's lint (errors only), with the repo's .flake8
.venv/bin/python -m healthconsole --log-calls serve  # see every request as it goes out
demo/cluster/up.sh && .venv/bin/python -m demo.run   # an AKS-sized local cluster behind a fake Azure: demo/README.md
```

```
healthconsole/
  core/            framework-free: the read-only Azure client (arm.py), discovery, health, triage, search,
                   readiness, baseline, PIM, the Graph groups read, checks, watchlist, alert rules, reports,
                   vulnerabilities; and what they share: guarded.py (every outbound client extends
                   GuardedClient), cache.py (TtlCache), cards.py (cards and items), scopes.py (naming scopes)
  core/explore/    a resource's tabs: metrics, details, scaling, diagnostics, timeline, App Insights,
                   AKS workloads (read-only Kubernetes client), Key Vault expiry
  core/integrations/  ServiceNow and monitoring tools, behind one provider interface, each with its own guard
  web/             Flask blueprint (mountable: `authorize=` is your sign-in check) and the local app with its key; static/js/ is the page
  profiles/        built-in per-type health profiles
  cli.py           the commands
packaging/         the Homebrew formula template
```

Rules worth knowing before changing anything:
- **Read-only by construction:** every Azure, Kubernetes, ServiceNow, New Relic and Graph request passes a guard
  that refuses anything but a read before it's sent. A new request is added to [`AZURE-CALLS.md`](AZURE-CALLS.md).
- **Generic:** no tenant, subscription, tag or instance names in code, defaults or tests.
- **Nothing silently missing:** a setting that isn't configured, or something that couldn't be read, is named on
  the page with its fix.

### Built with

| Layer | What it uses |
|---|---|
| Backend | Python 3.11+ and [Flask](https://flask.palletsprojects.com/) (the page template is Flask's Jinja). [requests](https://requests.readthedocs.io/) for every outbound call, behind the read-only guards; [azure-identity](https://pypi.org/project/azure-identity/) to use your `az login`; [ruamel.yaml](https://pypi.org/project/ruamel.yaml/) for the config file; [fpdf2](https://pypi.org/project/fpdf2/) for PDF exports; [keyring](https://pypi.org/project/keyring/) for secrets in the OS keychain; [truststore](https://pypi.org/project/truststore/) for the OS's certificate store (corporate proxies). |
| Frontend | Plain JavaScript, no framework and no build step: `web/static/js/` (the page: one file per area, loaded in order by `SCRIPTS` in `web/shared.py`) and `diagram.js` (the dependency diagrams). [Chart.js](https://www.chartjs.org/) 4.4.4, bundled under `web/static/vendor/`, draws the charts. Diagrams are SVG drawn on the server (`core/diagram.py`). |
| Style | Hand-written CSS (`web/static/style.css`), no CSS framework; light and dark themes from CSS variables. |
| Tests and lint | [pytest](https://pytest.org/), with fakes for Azure, Kubernetes, ServiceNow and the keychain; the page's own scripts run in V8 through [mini-racer](https://github.com/bpcreech/PyMiniRacer) behind a small fake browser (`tests/page.py`); `tools/mutation.py` checks that the tests notice a break; [flake8](https://flake8.pycqa.org/) for errors. |
| Packaging and release | PyPI, pipx and Homebrew (the formula template is in `packaging/`), released by an Azure DevOps pipeline (see [Releasing](#releasing)). |

The versions each needs are in [`pyproject.toml`](pyproject.toml).

### Releasing

Releases come from a private pipeline built on a shared release template:

1. Bump [`VERSION`](VERSION) (semver) and date the CHANGELOG's section for it.
2. The code is exported without private paths (`export-ignore` in `.gitattributes`) and checked: a list of what must
   never be published stops the release on any match.
3. The sdist and the wheel are built from that export.
4. After an approval they go to an Azure Artifacts feed and **PyPI**; this repository's `main` becomes the export as
   one commit, tagged `v<version>`, with a GitHub release holding the files and `SHA256SUMS.txt`; and the
   [Homebrew tap](https://github.com/RafaelSonego/homebrew-tools)'s formula is updated from `packaging/homebrew/`.
   The private commit is tagged last.

## Author

Built and maintained by **Rafael Sonego da Silva**: [rafaelsonego.com](https://rafaelsonego.com) · [LinkedIn](https://www.linkedin.com/in/rafaelsonego).
