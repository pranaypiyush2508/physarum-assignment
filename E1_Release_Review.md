# E1 release review

**Verdict — Approve the design for delivery. Hold production sign-off.** Both release paths have clear staging, approval, and recovery steps. The platform’s required CI is currently red, and both paths still need to prove they can recover from an interrupted release.

## Risks

- **Partial release.** If Alembic fails midway, the transaction must restore the original schema and revision. If the migration commits and Helm then rolls back, the previous workload must work against the expanded schema. A shared staging and production baseline can block a retry after staging advances.
- **Two merges close together.** Serialization prevents simultaneous releases within each repo. A queued candidate can still carry a stale database baseline or CloudFormation change set after the first release completes.
- **Production access.** Manual dispatch starts the workflow. Protected environments and cloud roles must enforce who can approve and deploy. Staging access must be limited to staging resources before any write.

## Required checks before production sign-off

- [ ] **Prove rollback and retry.** Fail Alembic midway and confirm the schema and revision are unchanged and Helm never starts. Then fail the authenticated smoke after a committed migration. Confirm the previous digest serves traffic, can read and write against the expanded schema, and the release can be retried safely. For ABCA, rehearse the reverse change set after a successful stack update followed by a failed task smoke.
- [ ] **Run two candidates back to back.** Let the first change live state while the second waits. Confirm the second rejects stale deployment state. If the plan changes, require fresh staging evidence and approval.
- [ ] **Verify approval and execution permissions.** Confirm an unprotected ref, self-approval, and CI, staging, or planning credentials cannot change production. Verify an independent owner can promote only the approved digest or change-set ARN to the intended target.

## Keep and change

**Keep** required PR checks, manual promotion from protected `main`, independent approval of the exact candidate, separate staging, expand-first migrations, and post-deploy smoke tests. Keep the release marked failed when rollback restores service.

**Change before enabling production promotion**

- [ ] Track the deployed image and live schema per environment. Support retries after staging-only success and after a committed migration followed by workload rollback.
- [ ] Enforce staging-only access before any write. Verify that the workload serving the smoke request runs the approved digest.
- [ ] Resolve the platform’s four unit-test collection errors and 119 lint findings. Run the required pipeline checks and attach evidence from the three sign-off checks to the release record.

**Delivery evidence** · [E1 design](E1_Safe_Shipping.md#e1--ship-an-agent-service-and-a-compute-change-in-the-same-week) · [ABCA patch](e1-release-changes/abca-release-gates.patch) · [Platform patch](e1-release-changes/platform-release-gates.patch) · [Recorded test results](e1-release-changes/results.txt)
