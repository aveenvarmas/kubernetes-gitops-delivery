# Rollout and rollback runbook

For the sample-app chart delivered by Argo CD. The short version: git is the
source of truth, so rollbacks are commits, not cluster surgery.

## Normal rollout

1. Change the image tag (or values) in a pull request. CI lints the chart and
   renders dev and prod, so a template error fails in the PR, not in Argo CD.
2. Merge. Dev syncs automatically with prune and self-heal on.
3. Watch dev: pods ready, no restart loop, error rate flat for a few minutes.
4. Prod is a manual sync. Open the Argo CD diff, read it properly (image tag,
   replica or resource changes you did not expect), then sync.
5. Watch the rollout: `kubectl -n sample-app-prod rollout status deployment/sample-app`.
   `maxUnavailable: 0` means old pods stay until new ones pass readiness.

## If the rollout stalls

- `kubectl -n sample-app-prod get pods` then `describe` the stuck pod.
- ImagePullBackOff: tag does not exist or the node identity lost registry
  access. Fix the tag in git; do not edit the Deployment by hand.
- Readiness never passes: check the probe path and port first, then app logs.
  A probe pointed at the wrong port looks exactly like a broken app.
- Pending pods: requests too big for the nodes, or the autoscaler hit its max.

## Rollback

Preferred: revert the commit that changed the tag or values, merge, sync.
That keeps git, Argo CD, and the cluster telling the same story.

Faster, when prod is actively hurting: in Argo CD, use History and Rollback
to the previous synced revision, then immediately open the revert PR so the
next sync does not re-apply the bad version. Note the revision you rolled
back to in the incident thread.

Last resort only, if Argo CD itself is down:
`kubectl -n sample-app-prod rollout undo deployment/sample-app`.
Self-heal will fight this in dev, and git will still be wrong. Treat it as
borrowing time, and fix git right after.

## After any rollback

Confirm pods are on the expected image
(`kubectl -n sample-app-prod get pods -o jsonpath='{.items[*].spec.containers[*].image}'`),
error rate is back to normal, and write down what the bad version did. That
note is the difference between a rollback and a repeat.
