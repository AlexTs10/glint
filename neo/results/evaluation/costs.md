# What the evaluation cost

**$29.38 in metered Modal usage on 1 January 2027.** The approved evaluation budget was $60.00, leaving $30.62 unused. No evaluation workers remained active when the hourly export through 04:00 UTC was checked. The trials ended early when Modal disabled the workspace around 03:09 UTC. The API did not give a reason. We did not change billing, move to another workspace, or restart the personal desktop agent.

## By resource

| Resource in the provider export | USD |
| --- | ---: |
| H100 billing category | 25.10088707 |
| Memory | 3.05001998 |
| CPU | 1.22940372 |
| Network egress | 0.00019207 |
| **Total** | **29.38050284** |

The GPU category accounts for 85.43% of the total. The full grounding study received an [automatic H200 upgrade](https://modal.com/docs/guide/gpu#automatic-upgrades-to-h200s) at the H100 rate. Timings retain the actual hardware. The [hourly ledger](costs.json) sums 73 resource entries across three UTC hours, including failed launches. It excludes any shared storage outside the experiment apps and any separate personal app or training activity. It reports usage charges before credits, taxes or any account-level adjustments.

## By experiment

| Job or group of jobs | USD |
| --- | ---: |
| Main interactive job with speech, safety, Arena and the first nine document scores | 14.0530 |
| Full ScreenSpot-Pro inputs and hearing diagnostics | 6.1934 |
| Both paired precision and resolution jobs | 4.3640 |
| Stock and fused interactive repeats | 3.0648 |
| First interactive job that ran out of memory | 0.9853 |
| Arena retry interrupted before game start | 0.5491 |
| Passive games, scorer and app controls, setup and builds | 0.1709 |

The table groups by billed job and rounds to four decimal places. A shared job has one bill. For example, dividing the main job's charge by nine would greatly overstate the cost per document because most of that time went to Arena. A missing client return code indicates that the local run record did not capture a normal exit. The provider confirmed the jobs stopped.

An initial preflight stopped while copying changing source files, before its local run record had an application ID. Its private log matched the single unassigned charge, $0.00225584, already included under `unmatched_evaluation_charges`. Separate image preparation cost $0.00444647. Neither amount needs adding to the total.

## Price per hour

The isolated workers requested two H100s, eight CPU cores and 128 GiB of RAM in an unrestricted region. At [listed rates](https://modal.com/pricing), that is about $9.98 per hour at the requested allocation. The deployed service requests [Europe](https://modal.com/docs/guide/region-selection) and costs approximately $11.48 per occupied hour at the same allocation. Provisioning, idle retention, extra CPU or memory, transfer and storage can add expense. The model currently serves one active conversation. At this price, serving a user for under $0.50 an hour would require at least 23 simultaneous active users on one pair or a much smaller serving footprint. No such capacity was demonstrated.

[Accounting method](../../evals/README.md#reconcile-the-desktop-results-and-costs) · [Ledger code](../../evals/costs.py) · [Startup measurements](startup.md) · [Serving research](../../../docs/research/2027-01-01-neo-serving.md)
