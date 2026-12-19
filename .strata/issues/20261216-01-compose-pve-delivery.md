---
id: 20261216-01
type: initiative
status: open
severity: med
area: deploy
created: 2026-12-16
---

**What:** Move save-ma-money from the lab K8s chart (`deploy/helm/save-ma-money`) to the papita
Compose-on-Proxmox delivery target: a `.papita/compose.yaml` contract, `deploy/compose/*`
overlays, a gated `deploy.yml`, and the database on the shared Postgres guest. Plan:
[`docs/design/compose-pve-migration.md`](../../docs/design/compose-pve-migration.md).

**Why:** The repo has no continuous delivery today (tags only publish images), and the lab is
retiring K8s. save-ma-money is the first app in the cross-repo plan (phase P2) because it is
Compose-first, private and low-traffic. Blocked on the framework release (P0) and the hub guest
work (P1); file the `ops/PPT-NNN` GitHub issue before the first code PR.

**Resolution:**
