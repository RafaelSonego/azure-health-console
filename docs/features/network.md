# Network

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

Address space and subnet IP usage for every VNet in scope, worst first; a VNet without subnets (info) comes last.

- **The list:** each VNet's address space, how much is allocated, and its three fullest subnets, or every one
  that's yellow or red when there are more. Yellow at 80%,
  red at 90% (`network.subnet_warning_percent` / `subnet_critical_percent`).
- **Click a VNet** for a usage bar per address space, every subnet (usage, NSG, route table, delegations), the
  free ranges, and which subnet sizes still fit. Export as Markdown, CSV or PDF.
- Azure reserves 5 addresses in every IPv4 subnet; "usable" already excludes them. Delegated subnets don't report
  usage and show grey.
