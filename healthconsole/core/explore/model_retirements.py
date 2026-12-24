"""The Triage card: AI model deployments retired, or retiring soon with nothing to move them, across the scope, by
Details' own rules. Deployments aren't in Resource Graph: two reads an account, its calls only where something was found."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from ..arm import ArmError
from ..cards import card, item
from ..model import CRITICAL
from . import openai_details
from .details_parts import Reads, split_counts
from .scale_rules import plural

KEY, TITLE = "ai_models", "AI model retirements"
MAX_ACCOUNTS = 300
PARALLEL = 8  # measured: 55 accounts in 3.8 s


def retirements(client, subscriptions, rg_clause, retire_days):
    """The card: one row per account with a finding, red first; `checked`/`total` accounts as App Insights' card."""
    rows = client.query("Resources | where type =~ 'microsoft.cognitiveservices/accounts'"
                        f" and kind in~ ({', '.join(repr(k) for k in sorted(openai_details.KINDS))})"
                        f" | project id, name, type, kind, resourceGroup, subscriptionId{rg_clause} | order by name asc",
                        subscriptions=list(subscriptions) or None)
    checked = rows[:MAX_ACCOUNTS]
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        found = list(pool.map(lambda row: _account(client, row, retire_days), checked))
    items = sorted((i for i in found if i), key=lambda i: (i["status"] != CRITICAL, i["name"].lower()))
    notes = []
    if len(rows) > MAX_ACCOUNTS:
        notes.append(f"Checked {MAX_ACCOUNTS} of {len(rows)} accounts in scope (alphabetically); narrow the scope to check the rest.")
    if unread := found.count(None):
        notes.append(f"{unread} account(s) couldn't be read (no access to their deployments).")
    return card(KEY, TITLE, f"Deployments whose model retired (calls fail now), or that retire within {retire_days} days with "
                "nothing to move them; each with its calls in the last 24 h", items, " ".join(notes),
                checked=len(checked), total=len(rows))


def _account(client, row, retire_days):
    """Its row on the card, {} when nothing's wrong, None when its deployments couldn't be read."""
    refused = []

    def tolerant(read, empty):
        try:
            return read() or empty
        except ArmError:
            refused.append(True)
            return empty

    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    deployments, models = Reads.all(lambda: day.list(f"{row['id']}/deployments")[0], lambda: day.list(f"{row['id']}/models")[0])
    if refused:
        return None
    if not openai_details.findings(deployments, models, retire_days, None):
        return {}
    codes = day.series("ModelRequests", "Total", "PT5M", "ModelDeploymentName eq '*'", 100, refused=None)
    calls = None if codes is None else split_counts(codes, ("modeldeploymentname",), day.now)[0]
    facts = sorted(openai_details.findings(deployments, models, retire_days, calls), key=lambda f: f["status"] != CRITICAL)
    return item(row, facts[0]["status"], _summary(facts),
                lines=[{"status": f["status"], "text": f"{f['label'].removeprefix('Deployment ')}: {f['value']}"} for f in facts])


def _summary(facts):
    """"2 deployments failing now, 1 retiring by 2027-01-14": its lines, one per deployment, say which and why."""
    soon = sorted(f["retires"] for f in facts if f.get("retires"))
    now = len(facts) - len(soon)
    return ", ".join(filter(None, [f"{plural(now, 'deployment')} failing now" if now else "",
                                   f"{plural(len(soon), 'deployment')} retiring by {soon[0][:10]}" if soon else ""]))
