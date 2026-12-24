# Secrets

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

Every Key Vault secret, key and certificate in scope, plus App Service certificates and the **secrets and
certificates of app registrations** whose apps hold a role in the scope's subscriptions (inherited from a management
group too): **names and dates only; values are never read.** Microsoft Graph also sends a secret's first three
characters (its *hint*): the console drops them as they arrive and never keeps or shows them. An app registration's
row says which subscription it holds a role in (+N more) and opens its *Certificates & secrets* page in the portal; an
app from another tenant has no registration here and isn't listed. **Key Vaults | App registrations** switches
between the two lists (each says how many need action); counters, filter and export follow the list on screen.
The list also has **the app registrations you own**, wherever they're used: one only used with a client secret (an
APIM backend's, say) holds no Azure role, so it would be missed otherwise. They're marked *yours*; one with no role
in scope says so. **Show** picks *with a role in scope* (the default), *you own* or *all in the tenant*, with how many
apps each; the export holds exactly the rows the list shows (Show, the card, the search and the 90-days box). Apps
with no Azure role get one note above the list, not one per row: no role doesn't mean unused (an API Management
`validate-jwt` audience, a SQL server's Entra admin, App Service sign-in, code outside Azure). Secrets that expired more than 90 days ago stay hidden unless ticked, and an
empty list says how many are hidden. **All in the tenant** reads every app registration from Microsoft Graph on demand (names and dates only,
about 2 seconds per thousand, with progress; kept 10 minutes), still tagged *yours* and with the subscription where
one holds a role: with all in the tenant, anywhere in the tenant, with its widest access (from the same kept list as
the audit's *Whole tenant*). The table lists the 500 most urgent (filter by name or app ID to find one); the export
has them all. **Its roles** on an app's row opens Access audit → Apps & identities → *Whole tenant*, filtered to it;
for an app with no Azure role, that page lists its permissions outside Azure instead ([Security](security.md)).

**Who can rotate it:** an app registration's row that needs action (up to 90 days expired) says its owners under the
name, e.g. *owners: Ana Silva (ana@contoso.example), and 2 more*, *only disabled accounts: …*, or *no owner: nobody is
set to rotate it* (then only directory admins and Application Administrators can). It's a note, not a colour: many
tenants leave most registrations ownerless. The 200 most urgent apps are read; the export has an **Owners** column.

**Single sign-on certificates:** *you own* and *all in the tenant* also list the enterprise apps that sign people in
with SAML, marked *single sign-on*, with the certificate the app signs with now (Azure keeps the next one beside it;
only the one in use counts). When it expires, nobody can sign in to that app. An app that's turned off is grey (*the
app is turned off: nobody signs in with it*). *With a role in scope* doesn't list them: they hold no Azure role.

**Not shown: who signed in, and when.** Sign-in logs and an app's last sign-in need a directory role (Reports Reader
or Security Reader), more than Reader, so the console doesn't read them.

- **Counters:** **Needs action** (the default view) · Expired (red) · Critical, within 7 days (orange) ·
  Warning, within 30 days (yellow) · Healthy · No expiry date. Click one to list only those.
- **Table:** subscription, resource group, vault, type, name, expiry and when (*expired 12 days ago*, *in 30 days*),
  most urgent first. Click a header to sort, a row to open the vault. Items expired over 90 days ago are hidden unless you ask.
- **Export** as Markdown, CSV or PDF.
- The scan starts in the background with the page and when the scope changes (about 2 minutes for 150 vaults),
  and is reused for 10 minutes; **Refresh** forces a new one. It runs only when you open Secrets. Above 200 vaults
  (`triage.secret_scan_max_vaults`) it waits for you. Unreadable vaults are listed with the reason.
- **Each vault's list is kept on this machine** (names, expiry dates and content types; never values) in
  `cache_dir`, readable only by you, so Secrets opens from it at once, after a restart too, and only vaults not seen
  yet are read when the scope changes. Opening Secrets reads a vault again once its list is over
  `secrets.refresh_hours` old (3, Settings → General), busiest vaults first, with the kept list on screen meanwhile;
  **Read them again now** (or Refresh) reads every vault. Statuses and days are worked out from the kept dates each
  time, so a kept list never shows an old countdown; a secret added since the last read shows after the next one.
  Clear cached data removes the file. Without it, Secrets is slow because Azure Resource Manager lists a vault's
  secrets 2 or 3 a page whatever page size is asked: a vault with 300 secrets is over 100 requests in a row.
