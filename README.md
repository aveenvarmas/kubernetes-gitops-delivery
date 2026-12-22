# Kubernetes GitOps delivery

A portfolio / reference implementation of how I like a stateless service
delivered: one Helm chart, small per-environment values files, Argo CD doing
the syncing, and CI rendering every environment before anything merges.

The sample app is an unprivileged nginx image, because the point is the
delivery path, not the app. Swap the image and probe path and the same chart
carries a real service.

## Layout

```text
charts/sample-app/        Helm chart: Deployment, Service, Ingress, HPA,
                          PodDisruptionBudget, NetworkPolicy, ServiceAccount
environments/dev/         Dev values: small, autoscaling off
environments/prod/        Prod values: autoscaling on, PDB minAvailable 2
argocd/                   One Argo CD Application per environment
tools/                    Cross-field values checks + tests
docs/                     Rollout and rollback runbook
.github/workflows/        Helm lint + render + manifest checks
```

## How a change flows

```mermaid
flowchart LR
    pr["Pull request<br/>image tag / values"] --> ci["CI<br/>helm lint, render dev + prod"]
    ci --> main["main"]
    main --> dev["Argo CD dev<br/>auto-sync, self-heal"]
    main --> prod["Argo CD prod<br/>manual sync after diff review"]
```

Dev syncs automatically. Prod waits for a human to read the Argo CD diff.
That one manual step has caught more bad tags and accidental resource changes
than any amount of pipeline cleverness.

## Trying it

```bash
helm lint charts/sample-app
helm template sample-app charts/sample-app -f environments/prod/values.yaml

# Cross-field values checks (PDB vs replica floor, requests vs limits, ...):
python3 tools/validate_values.py
python3 -m unittest tools/test_validate_values.py

# Into a local cluster, if you have one:
helm upgrade --install sample-app charts/sample-app \
  -f environments/dev/values.yaml \
  --namespace sample-app-dev --create-namespace
```

With Argo CD installed, apply an Application instead:
`kubectl apply -f argocd/application-dev.yaml`. Update `repoURL` first if you
forked this.

## Decisions worth arguing about

- **Values overlays, not chart copies.** One chart, environments differ only
  in values. The moment dev and prod have different templates, dev stops
  proving anything.
- **Probes are separate for a reason.** Readiness decides whether a pod gets
  traffic; liveness decides whether it gets restarted. Same path here because
  nginx is simple, but the timings differ, and a real app should give liveness
  a cheaper, dumber endpoint than readiness.
- **`maxUnavailable: 0`.** Rollouts take slightly longer and need headroom for
  one extra pod. In exchange, a bad version never reduces serving capacity.
- **HPA and replicas do not fight.** When autoscaling is enabled the chart
  omits `replicas`, so a sync does not reset what the autoscaler decided.
- **PDB in prod only.** A disruption budget on a single dev replica just
  blocks node drains and teaches people to delete PDBs.
- **NetworkPolicy defaults to almost nothing.** Ingress only from the ingress
  controller namespace, egress only DNS. A service that calls a database
  should say so explicitly, in its own values or chart change.
- **Non-root, read-only root filesystem, all capabilities dropped, no service
  account token mounted.** Boring defaults, which is the point. The two
  emptyDir mounts are there because nginx still needs somewhere to write.
- **Bad values fail in CI, not in the cluster.** `values.schema.json` makes
  Helm reject typo'd keys, out-of-range ports and CPU targets, and unquoted
  numeric image tags (`tag: 1.10` quietly becoming `1.1` is a classic) on
  every lint/template. The rules a schema cannot express — a PDB
  `minAvailable` that meets the replica floor and blocks every node drain,
  HPA min above max, requests above limits, a floating `latest` tag — are
  checked by `tools/validate_values.py` against each environment's merged
  values, with tests.

## Rollbacks

Git first: revert the commit, sync. The full procedure, including when to use
Argo CD history and when `kubectl rollout undo` is acceptable borrowing of
time, is in [docs/rollout-rollback-runbook.md](docs/rollout-rollback-runbook.md).

## What this does not include

Image building and signing, secrets management, and progressive delivery
(canary analysis). Those belong in the pipeline that produces the image tag
this repo consumes, and bolting fake versions of them on here would not prove
much. TLS is also left to the ingress setup of the cluster it lands on.

## License

MIT
