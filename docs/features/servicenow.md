# ServiceNow

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

Appears once this tenant has a turned-on ServiceNow connection ([setup](../../README.md#connecting-servicenow-and-monitoring-tools)),
showing the one picked in the Scope bar. Read-only, cached for a minute (**Refresh** reads again).

- **Incidents** (P1 first), **changes** and **Event Management** alerts and events when the instance has them, each
  with **the Azure resources it names**. Changes cover the last 30 days (closed, with their outcome), what's in
  progress or past its window, what's scheduled in the next 14 days, and open ones with no dates (both spans are
  per connection). A change names resources through its own fields, its **affected CIs** and its **change tasks**.
- **Only records naming Azure resources in scope** is on by default (a real instance holds every team's
  incidents); **Show them** lists the rest.
- **Matching needs no CMDB:** *exact* (an Azure resource ID on the configuration item or in the text, or a
  subscription ID), *name* (a distinctive resource, group or subscription name in the fields you choose; a
  hostname counts by its parts), *possible* (a short or plain name, shown dashed).
- **⚠ CMDB** marks a record that names an Azure resource while its configuration item doesn't: useful feedback
  for whoever owns the CMDB.
