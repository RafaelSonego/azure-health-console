# Monitoring tools

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

Each connected tool gets its own page under **Tools ▾**, showing the connection picked in the Scope bar
(e.g. *NR Prod · US · account 1*). Read-only, cached for a minute. Two sub-tabs:

- **Alerts:** open issues (last 7 days) and alerting entities, each with the Azure resources it matches. Entities
  with the same name in one account (an AKS cluster seen by two integrations) are one row. **Logs** on a row opens
  that entity's logs right under it; **Query** opens the Query sub-tab with its resource picked.
- **Query:** **1 Resource or entity** (search the resources in scope; before you type it suggests the ones the
  tool is alerting on). The same search also lists the tool's own entities with that in their name (*In New Relic, by
  name*), for an app that matches no Azure resource: pick one and the plan, logs and reports read that entity, plus
  APM apps named like it. **2 What New Relic has for it**, before anything is read: the entities that are this resource and
  how each matched (APM apps marked), the name search, an attribute saved for the type, and the log partitions.
  **3 What to read**, then the panel: window, partition, text, and the query it **will send** (Copy, Open New
  Relic) until you run it:
  - *Logs:* lines from the matching entities, plus (ticked by default) lines mentioning the resource's name in any
    attribute, so AKS container logs that carry `cluster_name` but no entity ID show too; untick it to leave out
    lines that may come from other apps. Short or common names aren't searched; the plan says so. Also ticked by
    default: lines whose `resourceId` is the resource's Azure ID in any case, which is how Azure diagnostic logs
    sent by New Relic's Azure log forwarder arrive, with no entity linked. 100 lines a read, newest first;
    **Load older** reads the 100 before them in the same window.
  - *Errors:* `TransactionError` by app, transaction and error class, with the last message.
  - *Slow transactions:* `Transaction` by app and transaction, slowest p95 first. Both need an APM agent: when no
    matched entity is an APM app, the button says so (and still looks for apps named like the resource).
- **Logs** on an Alerts row and the **Logs** section of a resource's New Relic tab use the same panel. A row's
  **Logs** also reads the Azure IDs of the resources the row matched.
- **Cost** follows how much New Relic scans (the window × the log partitions), not how many lines are shown: a
  shorter window or one **Partition** keeps a query cheap.
- **Matching** assumes no tag names: *exact* (a tag holding an Azure resource ID), *name*, *possible* (dashed).
