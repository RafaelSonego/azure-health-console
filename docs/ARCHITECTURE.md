# How the console is built

For anyone changing the code. What each feature does for the person using it is in
[docs/features](features/README.md); every request it sends is in [AZURE-CALLS.md](../AZURE-CALLS.md).

## The stack

One Python process, started by `azure-health-console` (`healthconsole/cli.py`), serving one page on
`127.0.0.1`:

- **Flask** (`healthconsole/web/`): the page and a JSON API under `/api/`. `create_blueprint` (`__init__.py`) is
  the part a hosting app would mount: the request hooks and error handlers, then each feature's routes from
  `web/routes/<feature>.py`. Their `register(blueprint, shared)` gets `shared`, one `Console` (`web/console.py`):
  the helpers several features share (`client`, `required_scope`, `start_job`, `export_table`…), taken by name. `create_local_app` wraps it for a laptop with the
  Azure CLI's sign-in, the launch key and the loopback guard.
- **Core** (`healthconsole/core/`): plain Python that reads Azure, Microsoft Graph, Kubernetes and the connected
  tools and returns plain dicts. Nothing in core knows about Flask or the page.
- **The page** (`healthconsole/web/templates/index.html` and `static/js/*.js`): plain JavaScript, no build step,
  no framework. Chart.js is vendored under `static/vendor/`; the dependency diagram is the console's own
  (`core/diagram.py` lays it out, `static/diagram.js` draws it).
- **No database.** Settings are a YAML file (`config.yaml`); costs, summaries, the access audit's last result and the launch key
  are files in `cache_dir`, private to the user (`core/localfiles.py`); everything else is an in-memory cache.

```mermaid
flowchart LR
  B[Browser: index.html + static/js] -- "/api/… + launch key" --> F[Flask blueprint]
  F --> C[core: discovery, health, explore, cost…]
  C --> G[GuardedClient subclasses]
  G --> ARM[Azure Resource Manager / Resource Graph]
  G --> MG[Microsoft Graph]
  G --> K[Kubernetes API]
  G --> T[ServiceNow, New Relic…]
```

## The seams

These are the interfaces a change goes through; keep them the only way in.

- **Every outgoing request: `GuardedClient`** (`core/guarded.py`). ARM, Graph, a container registry, a Kubernetes
  API server, ServiceNow and New Relic each extend it and say only what they allow (`check`) and how to explain a
  failed connection (`unreachable`). Sending, the refusal before anything leaves the machine and the `--log-calls`
  line are shared. `ArmClient` (`core/arm.py`) allows GETs and Resource Graph queries only: the console is
  read-only by construction, not by convention.
- **Every Azure token: `get_token(scope)`** (`core/credentials.py`). Core calls only that and reads `identity`.
  Today `AzureCliTokenProvider` answers from `az login`; a hosted version passes its own provider.
- **Every reused read: `TtlCache`** (`core/cache.py`). One cache class with expiry and locking, so Refresh and
  "read it fresh" behave the same everywhere. Keys holding a person's results start with their tenant and object ID.
- **Long work: `JobRunner`** (`core/jobs.py`). A check of a resource or a group runs as a job (start, poll, result,
  cancel); the job's Azure client is bound to it, so cancelling stops its calls. Jobs are keyed by
  `tenant/object ID`.
- **Monitoring tools: one provider interface** (`core/integrations/provider.py`). Each tool says which questions it
  can answer (`capabilities`) and answers them in the same shapes; the page never needs to know which tool
  answered. App code never names a vendor.
- **Health for any type** (`core/health.py`): generic signals first, then the resource's own metric alert rules,
  then a curated profile (`healthconsole/profiles/*.yaml`, overridable by the user), then a name-based fallback. No type has to be
  listed in advance.
- **One text for a problem** (`Signal.why()`, `core/model.py`): a metric by its own name, its value and the line it
  crossed (`crossed`, set where `health._evaluate` decides the status); anything else as it says itself. Sent with each
  signal as `why` and used by a group check's table, its exports and the Watchlist, so they never word it differently.

## A check, from click to page

```mermaid
sequenceDiagram
  participant P as Page (browse.js)
  participant W as Flask
  participant J as JobRunner
  participant C as core.snapshot
  P->>W: POST /api/snapshots {resource_id}
  W->>J: start(owner, work)
  J->>C: build(client, root_id…)
  W-->>P: {job_id}
  loop every 0.9 s
    P->>W: GET /api/snapshots/<job>
    W-->>P: running + partial (health now), then done + snapshot
  end
  P->>P: renderSnapshot → showDetail(resource, tab)
```

A resource's tabs read more on demand: `exploreGet(view, node)` in the page calls `/api/explore/<view>?id=…`,
cached per resource and view until **Refresh**.

## The page

`SCRIPTS` in `web/shared.py` (re-exported by `healthconsole.web`) lists the page's scripts in load order; each is a plain script sharing one global
`state` object (`core.js`). Roughly:

- `core.js`, `views.js`, `router.js`, `boot.js`: the shell (state, the API helper, views, addresses, start-up).
- `browse.js`, `wiring.js`, `scope.js`: Browse, checks, the Scope bar.
- `explore.js`, `resource-tabs.js` and one file per tab family (`aks-nodes.js`, `aks-workloads.js`, `vmss.js`,
  `runs-on.js`, `metrics.js`…): a resource's page.
- One file per view: `triage.js`, `summary.js`, `cost.js`, `secrets.js`, `audit.js`, `settings.js`…

### Pages, addresses and Back

Every page has an address, kept by `router.js`:

| Page | Address |
|---|---|
| A view, and its sub-tab | `#/triage`, `#/settings`…; `#/security?part=audit` (`VIEW_PARTS`: Security, Cost, Access) |
| A resource, its tab and the tab's own page | `#/resource?id=/subscriptions/…&tab=nodes&pool=web` |
| A group's check, and a resource in it | `#/group?rg=<subscription>/<group>&open=/subscriptions/…&tab=…` |
| A group's or a subscription's page in Browse | `#/resource-group?rg=<subscription>/<group>`, `#/subscription?id=<subscription>` |
| Investigate's steps | `#/investigate?app=<component>&op={…}&req={…}&pod={…}` (each pick as small JSON) |

- `currentRoute()` reads the page from `state`; `routeHash` and `parseRoute` turn it into an address and back.
  `parseRoute` accepts only shapes the page can open (an ID must start with `/subscriptions/`).
- `navRecord(push)` writes the page into the browser's history: `push` for a step you took, a replace otherwise.
  Each entry keeps its title, its place (`placeOf`: a resource with all its tabs, a group's check, a view), the page
  before it (`back`, the browser's Back) and the last page outside its place with the steps to it (`away`). **← Back
  to …** (`backLinkHtml`, `#nav-back` at the start of Browse's breadcrumb) names `away` and calls `history.go(-steps)`.
- The resource checked is the page's header: `showDetail` hands it to `pageResource`, which fills `#res-title` and
  shows **Refresh this tab** and **Portal ↗** in Browse's one action row, and draws no header of its own in
  `#detail`. A resource opened inside a group's check keeps its own header there (`.explore-head`). `.pane-head` is
  two `.head-row`s (crumbs + `#summary`; `#res-title` + `.controls`). In Panes the tabs pin under it (`--tabs-h`,
  measured with `pinUnder`) and `#detail`'s table headers and `.tab-tools` pin under both.
- `popstate` and a reload go through `restoreRoute` → `openRoute`: the same resource is redrawn from the check on
  screen, another one is shown from its kept check (`showKeptCheck`, the last 10 checks, reused for 5 minutes) or
  checked again.
- A tab with pages of its own reads `state.subPage` (`{pool}`, `{node}`, `{list: "all"}`, `{wl}`), names the page
  with `setSubTitle`, and links to its pages with `subLinkHtml` or a `data-sub` attribute (`openSub`). Its trail is
  `trailHtml`.
- Where a click lands is outlined with `spotlight(el)` (`lists.js`). `landOnSub` puts a tab's newly opened page at
  its trail; `landOnTab` puts a resource opened from another view at its top (`openResource` sets the landing; nothing
  is outlined), or on Back outlines the link it was left by (`openResource` stores it on the history entry as `leftTo`); `spotInList` does it for a Browse list row,
  and `landInView` for the row a view (Triage, Cost…) was left by.
- Every link to a resource or group, from any view, goes through `openResource(target, {tab, sub})`; only Check again
  and the dependency toggles call `startSnapshot` directly (they mean a new check).
- Investigate records each step in `invStep`; `restoreInvestigate` keeps the steps already open with the same picks and
  reads only from the first that differs.

```mermaid
flowchart TD
  click[A click: a tab, a pool, a node, a resource] --> sd[showDetail / openSub / startSnapshot]
  sd --> nr[navRecord push]
  nr --> h[(browser history: route, title, back)]
  back[Back, Forward, ← Back to] --> ps[popstate]
  reload[Reload or bookmark] --> pr[parseRoute]
  ps --> rr[restoreRoute → openRoute]
  pr --> rr
  rr -->|same resource| sd2[showDetail with its sub-page]
  rr -->|checked in the last 5 min| kc[showKeptCheck]
  rr -->|else| ss[startSnapshot]
```

## Adding a feature end to end

1. **Core:** a module in `core/` (or `core/explore/` for a resource's tab) that takes a client and returns plain
   dicts. Every request goes through an existing client; a new request is added to [AZURE-CALLS.md](../AZURE-CALLS.md).
2. **Route:** an `/api/…` route in its feature's `web/routes/<feature>.py` (a new feature: a new module, added to
   `FEATURES` in `web/routes/__init__.py`), or a view of `/api/explore/<view>` for a resource's tab. A helper one
   feature uses lives in its module; one several use is a method of `Console` (`web/console.py`), or a module of
   its own when it needs nothing from the request (`web/audit_export.py`, `web/alert_records.py`). A tab's read is
   one line in `views` (`routes/explore.py`).
3. **Page:** a script in `static/js/`, added to `SCRIPTS`; a tab is a line in `TABS` (`explore.js`, with a
   condition on the resource's type) and a renderer in `renderTab`'s list (`resource-tabs.js`); a view is a
   `view-…` section in `index.html` and a case in `showView`. A page of its own inside a tab uses `state.subPage`
   (see above), so it gets an address and Back for free.
4. **Tests:** core with fake clients (`tests/test_*.py`); the page's own functions run in V8 with the real scripts
   (`tests/page.py`, `tests/test_page_logic.py`); `tests/test_demo.py` when the demo should show it.
5. **Docs:** the feature's page in [docs/features](features/README.md) (what it shows, how you get there and back),
   this file when a seam or the page's structure changes, and `CHANGELOG.md`.
6. **Check it in the demo** (`demo/README.md`): a local AKS-sized cluster behind a fake Azure.
