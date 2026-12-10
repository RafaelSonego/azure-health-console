# Investigate

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

One failing request end to end, starting from the app that's failing. Nothing is picked for you; each step is a read
of its own, with its KQL under **Query sent**:

1. **Pick the app.** The Application Insights components that **need a look**: a red or amber status, or any server
   errors (5xx) in the last hour. The quiet ones are counted ("4 quiet, hidden") and **Show all** lists them; **Go to
   a component or app by name** searches every component and the apps that report to them. Each row has the Web and
   Function Apps that report to it (their `hidden-link` tag; AKS apps don't say; a long list shows three and "+N
   more"), its last hour (failed of all requests, exceptions) against the same hour last week, worst first: the same metrics read as Triage's *failing now* card, one GET per
   component for every one in scope. The list shows at once, A–Z; each component is then measured, 25 at a time, and
   the rows re-sort as their numbers arrive (a few hundred components take about 15 s). **Server errors (5xx)** also lists the top three 5xx codes (*502 7,938 · 500 6,968 ·
   503 2,392*) and, in amber, failures without a usable status: responses **not sent in full** (API Management couldn't
   send the whole response, usually because the caller hung up while the backend was slow) and **failed runs (no HTTP
   status)** (code 0: a function or job started by a queue or timer, not over HTTP). Neither is 5xx. Hovering **Last
   hour** lists the 4xx codes, mostly the caller's side. Always the last hour, whatever
   Look back says. **Last 24 h** is failed requests per
   hour, grey, with its peak beside it (each line is scaled to its own peak); the newest point is red only when the
   last hour had failures. **Investigate** on a row picks it ("Investigating shop-appi · pick another app").
   **Investigate** on a failing operation of a resource's App Insights tab jumps straight to step 3. An operation ID
   from a log or an alert can be pasted here once the app is picked.

   **What the status means**, written under it with one *change* link to the settings behind its reasons
   (*change these rules* when several decide it; *Settings → Thresholds → App Insights*). It's Triage's rule, so both
   pages list the same components:

   | Status | When (defaults) |
   |---|---|
   | **critical** | failing now and either failing a lot (20% or more, with 20 failed or more) or worse than the same hour last week (failure rate over 1 point up, or exceptions doubled) |
   | **warning** | failing now: 5 failed requests or more, or 10 exceptions or more, in the last hour |
   | quiet | under both; listed only with **Show all** |

   The full rule, with examples: [Settings → App Insights](settings.md#thresholds-app-insights-failing-now).
2. **By HTTP code:** every failed request in the window by its code: server errors (5xx), then not sent in full,
   then failed runs (code 0), then 4xx, with each code's count and share of the failures, how many endpoints return it
   and when it was last seen. Not sent in full and code 0 add **Why**: the exceptions logged on those requests, by
   reason (*ClientConnectionFailure*: the caller closed the connection; *Timeout*; a failed policy expression…) and
   where it broke (the API Management policy step, or the code location), with **Follow**. Opening a code lists its 5
   busiest endpoints; **Samples** there reads only that code's failures, and
   **Follow one** opens the latest request that failed with it end to end.
   **Its failing endpoints:** each endpoint (operation) and the service (cloud role) that answered, failed requests
   out of all, failure rate, HTTP status codes, last failure, over the **Look back** window (one picker at the top of
   Investigate for steps 2 to 4 and Search logs, with a *Showing:* line saying what each step covers; 1 hour to 30 days;
   Application Insights keeps 30 days by default, some components 90 or more, so a longer window finds nothing older;
   30 days of a busy app takes 10 to 15 seconds).
   In both lists an endpoint reads as its operation, a recent failed request's method and path (never its query
   string), and for API Management (which names operations `<api>;rev=<n> - <operation>`) its API and revision; the
   exceptions and search tables name operations the same way, and a service shows its name on one line with its
   region under it.
   **Backend** is what those failing requests called that failed too: each host with its status (*no response* for a
   timeout or a failed connection) and how many requests, the top 3 and how many more, and how many failed with no
   backend call failing, which broke in the service itself (an API Management policy, for example). **Called by**
   lists the API Management subscriptions that sent them. Both are read after the list draws (a code's when you open
   it), in one query for the endpoints shown: under a second for an hour, about 30 seconds for 30 days of a busy
   gateway.
   Step 2's five sections (By HTTP code, Its failing endpoints, Exceptions, Failing dependencies, Recent changes) each
   fold, with their count on the title; your open or closed choice is kept in this browser, **Expand all** and
   **Collapse all** act for this visit, and a closed section is read only when you open it.
3. **Its latest failures:** that endpoint's latest failed requests (tick *successful ones too* for the rest), with
   when, HTTP status, how long it took, the instance (pod or host) and URL. Samples you've followed are marked
   **✓ followed**.
4. **One request end to end** (**Follow** on a sample, or paste an operation ID at the top): every request,
   dependency, exception (click for the stack) and log line with that operation ID, in time order, indented under the
   span that made it. **API Management** services in scope that log to Application Insights are read too (ticked at
   the top; the gateway forwards the trace ID, so its span sits on top, marked *gateway*). A service whose gateway
   logs go to a workspace gets **Gateway logs**: rows within 2 minutes whose URL contains the request's path, marked
   probable, since they share no ID with it (gateway logs keep no trace header unless the service logs headers). The
   line at the top names which services offer which, and which offer neither.
5. **The pod that served it** (**Pod …**, from the request's role instance): the cluster in scope whose Container
   Insights saw that pod name, its state then, when it started, restarts, owner and node; its logs within 2 minutes of
   the request (the Kubernetes API when reachable, else Container Insights); warning events in its namespace 15
   minutes either side; and what changed on the cluster from 6 hours before. When no cluster knows the name, pick
   the cluster and namespace yourself.

**Finding your way.** A trail in the bar at the top says where you are (app › what you picked › latest 500s ›
request › pod); each part jumps back to its step. Going deeper folds the step above to one line saying what you picked
("you picked 500 · GetItem", "you're following 01:41 · 500 · 1.1 s"), so the next step opens right under it.
**Show all again** reopens step 2 at the row you came from; **Back to the samples** (on steps 3 and 4) reopens the
sample list to pick the next one. Each step is a page with its own address: the browser's Back closes the step you're
on without reading the ones above again, and a reload or bookmark reads them again in order. The pod step links to
the pod's **workload** and **node** pages on its cluster, and Back returns here.

**Counts** name their window ("500s in the last 30 days", "Failed in the last 7 days") and include sampling: where
Application Insights keeps one row for many requests, each row counts as the requests it stands for (`itemCount`), so
totals and failure rates match the component's own metrics.

**Recent changes** (in step 2) lists what Azure recorded changing on the component, its reporting apps and its
gateways in the window, each field before → after ("sku.capacity 3 → 4" is API Management scaling). An empty window
says when the last change was. Azure keeps 14 days; code deployments and API Management APIs and policies aren't
recorded there.

**Search logs** (sub-tab) searches the component's log lines and exceptions for text and a level; **Follow** on a
line opens its request. Nothing is read until you click, and each read is one query per component.
