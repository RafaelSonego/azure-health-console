# Cost

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

From Azure Cost Management, with your own access, as **Actual** cost (as invoiced: a purchase on the day it's billed)
or **Amortized** (reservations and savings plans spread over their days and charged to the resources that use them),
picked at the top of the Cost view and remembered. Azure updates costs a few times a day and throttles cost reads hard
(about two dozen subscriptions a minute), so the console keeps a **cost store**: each subscription's cost by resource
group, charge type and day since the first of last month, and this month by resource and service, read once and kept
on disk in `cache_dir` (one file per tenant, account and cost type, readable only by you; Amortized is read the first
time you pick it). Browse's cards, Summary and the Cost view are answered from it in milliseconds.

- **This month against last month:** only days Azure has finished billing, against the same days of last month, e.g. on
  Nov 18, Nov 1–16 against Oct 1–16. Azure is still filling in the latest two days, so counting them would make a rise
  look like a fall. *This month* itself is everything billed so far. In a month's first two days there's nothing to
  compare yet.
- **Small amounts:** a real cost under half a cent reads *less than 0.01*; 0.00 means nothing was billed. When both
  amounts are under 1.00 there's no percentage (*too small to compare*), and a change is coloured only when it's more than
  10% and at least 1.00: yellow for a rise, green for a fall.
- **Purchases** (charge type Purchase or Refund: a reservation's monthly payment, billed on its purchase day, outside any
  resource group) count in This month but not in the 7-day figures, the spikes or the usage line, where one payment
  would read as a spike and then a fall. *Where this month is heading* is usage at the daily rate of
  the fully billed days (nothing in a month's first two), plus this
  month's purchases once, plus last month's purchases on later days expected again.

- **The first read** runs in the background once you open anything that shows cost: the scope in use first, whole
  (its last 30 days, then the rest of last month, which the month comparison needs), then every other subscription
  you can read, the last 30 days of each before the rest of last month, then this month by resource. Until a
  subscription's last month is in, its comparison says *reading…* rather than showing 0. A card you open for a subscription not stored yet is read at once (two queries side by side) and goes
  before the background read.
- **Keeping it current:** a subscription older than 6 hours is served as stored and has its last 3 days read again in
  the background (older days don't change). **Refresh** rereads now. A subscription whose costs are refused is asked
  again after 6 hours or **Refresh access**. **Clear cached data** (account menu) forgets everything kept.

- **Browse:** a subscription's **cost** link (beside its name in the tree, or the crumb above a group) opens its page
  with a **Cost** card: this month, the same full days of last month, all of last month, where this month is heading, its
  purchases, the last 30 days of usage by day, by service, its top resource groups and its budgets. A group's summary has the same card with
  its top resources. A resource has a **Cost** tab: 30 days by day and by meter. A few seconds each.
- **The Cost view** reads every subscription in scope (one query each, about two dozen a minute before Azure throttles, so a
  big scope takes a few minutes the first time; the page fills in as they're read, and **Stop** keeps what's read).
  **Read costs:** with more than 30 subscriptions in scope (`triage.big_scope_subscriptions`), costs saved in the
  last day still show at once; when some aren't saved yet, or were saved more than a day ago (they need their last
  days read again, which is quicker), it says how many of each and up to about how long, and waits for **Read
  costs**. What it reads is saved, and the background read then saves your other subscriptions too, so the next
  scope, or the next visit within the day, shows at once without asking.
  Group by subscription, resource group or any tag key on your resource groups (a tag's row counts every group with
  that value, e.g. "2 groups, 1 with costs"); with several subscriptions in scope, a **subscription filter** narrows the
  counters and the table to one. Columns this month, all of last month
  with this month's change against the same days of it, the last 30 days, and the last 7 days against the 7 before
  (purchases left out of those two). **Subscription-level charges** is what Azure bills to the subscription rather than
  to a resource group: reservations, savings plans, Defender plans, support, Marketplace; sort by any of them, including the biggest rise against last month; export Markdown or CSV. **Spikes** are
  resource groups whose latest full day of usage cost at least twice their usual day.
- **Billed while idle** lists resources billed while doing nothing (unattached disks and public IPs, empty App
  Service plans, VMs stopped but not deallocated, old snapshots, load balancers with nothing behind them), from one
  Resource Graph query.
- Nothing reads costs until you open one of these: Triage (which refreshes on a timer) has no cost card, so it never
  spends the cost quota a Browse card or the Cost view needs. A resource's Cost tab is the one cost page not kept in
  the store: one query of its own (kept an hour).
