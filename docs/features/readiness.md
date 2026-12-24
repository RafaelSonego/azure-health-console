# Readiness

Part of the [Azure Health Console](../../README.md) guide; every feature is listed in [the index](README.md).

Answers "if traffic doubles before the peak ends, what stops us?" for the whole scope. Pick the day the peak ends
and **Run**; it runs in the background with progress and **Cancel**. The peak end date is only used for expiry
(certificates, and secrets and keys if ticked): anything expiring before it is red. Every other section is the
headroom as it stands now. The page's *How Readiness works* panel says the same in more detail.

| Section | What it checks |
|---|---|
| Scaling headroom | autoscale settings, AKS node pools and App Service plans against their maximum; user pools with autoscaling off; (deep) Pending pods and pools near their allocatable |
| vCPU quota | free vCPUs per subscription, region and VM family (plus the regional total and Spot) against what the pools and scale sets in scope could add at their maximum |
| Subnet IPs | subnets running low, and whether each AKS subnet can hold its pools at their maximum (Azure CNI: maxPods + 1 IPs per node; overlay, kubenet or a pod subnet: 1) |
| Single points of failure | single-instance App Service plans, pools that can't go above 1 node; (deep) one-replica workloads, HPAs with minReplicas 1, PDBs that block drains |
| HPAs (deep) | every HPA's replicas against its maximum, and HPAs that can't scale |
| Certificates (deep) | red if it expires before the peak ends, yellow soon after; secrets and keys optional |

"Deep" is the Kubernetes and Key Vault part (one request per cluster and vault), on by default. Anything that
couldn't be checked is listed with the reason and the role it needs. Without it (or when you arrive from Summary, which
shows its quick checks), HPAs and Certificates are grey with "–" and say how to add them. A section lists its first
500 items, worst first; past that it says how many there are, and the counts and its colour still take in all of them.
**Export Markdown / PDF** writes the report
for the team; the `readiness` [command](../../README.md#commands) does the same from a terminal.
