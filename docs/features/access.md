# Access

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

**On a resource, a resource group or a subscription** (click the subscription's name above a group in Browse), a
**Your access here** card answers first what your roles add up to there: *You can read everything · change some
things · can't manage access* (hover a part for the roles giving it; control plane only, from each role's
permissions, so custom roles count too). Then PIM activations with the time left, and **Activate <role> to change**
for an eligible role that would give you more. Your standing roles, where each comes from and whether directly or
through a group, fold away underneath. One read at that scope, so you needn't open this tab to check.

What you can see, and what you could activate. Two tabs: **My access** (yours) and **Check someone's access** (another
user's), so one is never mistaken for the other. The tab's label shows how many PIM roles are active.

On **My access**, *Azure roles you have now*, *Azure roles you can activate* and *Groups* open folded, one row
each with its count in a blue badge; click a row to open it (it stays open while the page is). Every subscription
heading shows its count the same way.

- **Active now:** each activated role, the group it came through, and the time left (yellow under an hour).
- **Refused in this session:** what a read refused since the page opened, and the eligible role that would open it.
- **Azure roles you have now:** your standing assignments and the PIM roles you've activated (with the time left),
  given to you directly or through a group, by subscription, with the same filter and scope tick as below.
- **Azure roles you can activate:** across the whole tenant, so no scope is needed (with one applied, ticked
  *only roles that cover the scope in use* narrows them), readers first, with the
  group each comes through and what it covers. One you already hold through a standing role, yours or a group's,
  at that scope or above, reads **already yours** and sorts last, under one heading per subscription (management groups and the tenant
  root last; the first three open, ten headings at a time with **show more**). A filter searches roles, scopes and
  groups and opens every heading.
- **Check someone's access** (its own tab): type a name, sign-in name, mail, app ID or object ID (2 characters or more)
  and pick a person, or an app or managed identity (listed under their own heading). For an app: its Azure roles
  anywhere in the tenant (from the kept list, no scope needed, with its age), directly or through a group, each with
  **Can**, the same level as the access audit, and its groups; apps have no PIM roles. For a person:
  The page is laid out like **My access**: counts first (roles now, roles they can activate, groups), one filter, then
  their roles now and the roles they can activate in the subscriptions in scope, grouped by subscription with the same
  Role, Scope, Type and Via group columns (**Order**: by subscription name, or most roles first; remembered in this
  browser), including roles held at management groups, and their groups, the ones
  that give them a role in scope first. Groups and active roles show first; eligible roles take
  one read per subscription (8 at a time) and follow, and above 100 subscriptions the page asks before reading them.
  It shows only what your own access can read, and says what it couldn't. Roles from a PIM group the user is only
  *eligible* to join aren't shown: Azure lists those only to the user themselves.
- **Groups you're in now,** from Microsoft Graph. PIM groups you've activated appear here (they look the same as
  permanent ones). The PIM groups you *could* activate can't be read with the Azure CLI's sign-in (Microsoft only
  lets its own apps read them), so there's a link to the portal's PIM groups page instead.

The console never activates anything: activate in the portal, then click **Refresh access** (account menu, top right).
**Refresh access** drops cached tokens and results, keeps the scope you're using (Settings → *Open with* only applies
when the page opens) and reloads the page you're on. **What the console needs** (a sub-tab here) lists what each
feature needs and checks it against your roles in the scope: what you have, what a PIM-eligible role would give
(with *activate*), and what neither does; see [Permissions](../../README.md#permissions). Azure
roles take effect without signing in again; a **PIM group** changes your sign-in, so run `az login` again.
