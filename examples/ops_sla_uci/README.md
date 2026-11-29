# ops_sla on real data: UCI incident log

**Source:** UCI Machine Learning Repository #498, *Incident management process enriched event log*
(Amako et al.), <https://archive.ics.uci.edu/dataset/498>. Licence: **CC BY 4.0** (attribution required; checked
2026-11-29). The data comes from the ServiceNow instance of an IT company. Names in it are already anonymised by the
source (for example "Group 48" or "Category 37").

**Extract:** `input/support_tickets.csv` holds 2,258 incidents, which is every incident opened 2016-03-01 to
2016-03-07. `scripts/make_incident_sample.py` builds it from the raw event log (141,712 events for 24,918 incidents;
the raw file is not committed). Each incident keeps its final event, and the source's day-first dates are converted
to ISO in that script, explicitly. Column `made_sla` is the source system's own SLA result. The contract
`datasets/uci_incidents.yaml` maps it to the `sla_met` role, so the breach rate is the source's figure. It is not
recomputed from fixed hours per priority.

**Why the role exists:** with fixed targets per priority, the default of 24 h covered the source's `moderate`
priority (93% of incidents), which the contract had no target for. On the full log that gave a 51.6% breach rate.
The source's own flag says 36.6% of incidents end with `made_sla = false`. Comparing against "6.5%" is misleading:
that is the share of **event rows** with `false`, and the first event of almost every incident still says `true`.
