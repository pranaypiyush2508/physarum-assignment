# E1 — Ship an agent service and a compute change in the same week

Neither repository promotes a merge to production. ABCA has substantial PR validation, but its compute build matrix contains only AgentCore. The platform’s only GitHub workflow is a manually dispatched image publisher. A successful merge, ECR push or infrastructure plan therefore cannot authorize either production rollout.

## CI/CD inventory at the checked-out revisions

**ABCA · 681770d.** All times below are UTC. “Manual” means GitHub Actions workflow dispatch.

| Workflow | Active trigger | What runs and where it ends |
|---|---|---|
| [build.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/build.yml) | PR, merge group, manual | Installs pinned tools and dependencies, starts DynamoDB Local, checks lockfiles, runs the mise monorepo build including CDK tests and synthesis, uploads reports and optional coverage, and fails on build-generated tracked changes with a patch for diagnosis. The matrix emits `build (agentcore)`. |
| [security-pr.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/security-pr.yml) | PR, merge group, manual | Resolves a comparison range, scans secrets, new SAST findings, silent-success masking, dependencies and Actions definitions. Builds the agent image when selected build inputs change or copied paths disappear. Scanner failures fail the job. Image vulnerability scanning is in the full suite. |
| [emulator.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/emulator.yml) | PR, merge group, manual | Installs dependencies, runs `mise run test:integration` against the AWS emulator and prints logs on failure. The file describes this check as advisory. It exercises handlers without deploying AWS resources. |
| [security.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/security.yml) | Monday 12:00, manual | Runs the full mise security suite, including image scanning, checks for expiring scan exceptions, opens or updates a rolling issue when attention is needed, and fails on a failed suite. A Monday result covers the revision it scanned. |
| [pull-request-lint.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/pull-request-lint.yml) | PR target opened, edited, labeled, synchronized, reopened or ready for review. Also merge group | Validates the semantic PR title. The job skips on merge groups by its own condition. |
| [upgrade-main.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/upgrade-main.yml) | Daily 00:00, manual, upstream repository only | Installs and upgrades dependencies on main, captures the resulting patch and, when there is a patch, creates or updates a signed-off dependency PR using the automation token and attaches `auto-approve`. |
| [auto-approve.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/auto-approve.yml) | PR target labeled | When the added label is `auto-approve` and the head is in the same repository, submits a bot approval through the review API. The predicate checks the label and repository, not the upgrade contents. A push does not automatically reapprove. |
| [docs.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/docs.yml) | Push to main touching `docs/**`, the workflow itself or `CONTRIBUTING.md`, plus manual | Builds the Astro site, uploads the artifact and deploys it to GitHub Pages. This deployment publishes documentation. |
| [monthly-repo-metrics.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/monthly-repo-metrics.yml) | First day of month 02:00, manual, upstream repository only | Queries the prior month’s issues and PRs and publishes two report issues. |

Two other files control what can reach main. [dependabot.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/dependabot.yml) schedules grouped Actions, Docker, uv and npm upgrade PRs on Saturdays with cooldowns and explicit exclusions. [.mergify.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.mergify.yml) dismisses stale approvals on main and queues squash merges with one approval, successful status `build` and no `do-not-merge` label. That literal status differs from the matrix check name. The workflow comments describe `build (agentcore)` and `Secrets, deps, and workflow scan` as required. Verify the effective ruleset and queue integration against a real PR before relying on those descriptions. [CODEOWNERS](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/CODEOWNERS) identifies reviewers for sensitive paths. The operator’s AWS deploy entry point is the [CDK mise deploy task](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/mise.toml), which runs bootstrap and log-delivery preflights before CDK deploy.

**Agentic platform · d94cc2f.** The bootstrap templates contain inline buildspecs and are part of the inventory even though they live outside GitHub Actions.

| Workflow or pipeline definition | Active trigger | What runs and where it ends |
|---|---|---|
| [ecr-push.yml](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/.github/workflows/ecr-push.yml) | Manual only. Push, tag, PR and service inputs are commented out | Assumes an AWS role via OIDC, discovers services, checks for missing ECR repos, builds a matrix, invokes the build/push script per service, then always writes a summary. The intended output is ECR images. It runs no tests, migrations or Helm upgrade. |
| [infra-bootstrap.yaml](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/bootstrap/infra-bootstrap.yaml) | Operator starts the CodeBuild project provisioned by CloudFormation | Clones a configured branch, selects the EKS Terraform stack, writes S3 backend and variable files, initializes, saves a plan, immediately applies it and prints outputs. There is no reviewer between plan and apply. |
| [agentcore-platform-bootstrap.yaml](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/bootstrap/agentcore-platform-bootstrap.yaml) | Operator starts its separately provisioned CodeBuild project | Same sequence against the AgentCore Terraform stack. This is a second infrastructure deployment path with the same approval gap. |

The platform’s actual operator path is `make deploy-eks <agent>` → multi-architecture ECR build tagged `latest` → `helm upgrade --install` with the application values. Gateway, MCP, LiteLLM and migration scripts are separate operator entry points. The Makefile also exposes an AgentCore Terraform apply path. [Makefile](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/Makefile) · [deploy scripts](https://github.com/aws-samples/sample-agentic-platform/tree/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy)

**Where a green result can mislead.** The ECR workflow discovers `docker/*/Dockerfile`, but this revision carries agent Dockerfiles under `src/agentic_platform/agent/`. Manual dispatch also lacks a push event’s `before` SHA. An empty matrix skips the publisher. A populated matrix calls a two-argument script with only the service name, and the always-run summary reports selected services without checking job success. Separately, the operator Helm wrapper ends with a successful echo even if Helm exits nonzero. Fix discovery, use an explicit base/head or selected service and type, propagate command failures, and verify each expected digest in ECR before marking publication successful. [ECR workflow](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/.github/workflows/ecr-push.yml) · [build script](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/build-container.sh) · [Helm wrapper](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/deploy-application.sh)

## Proposed release gates

| Stage | Kubernetes agent service | ABCA compute layer |
|---|---|---|
| Pull request | Add read-only PR CI for lint, unit tests, secret scan, container build, chart validation and a real PostgreSQL migration rehearsal. Resolve every affected service, including shared-code changes. Render against a staging-like ConfigMap because the chart looks up account, region and role information. | Keep build and PR security checks required. Require emulator success for compute promotion and exercise the selected backend explicitly. Review the target-specific synthesized diff, IAM grants, replacements and retained state. |
| Staging | Build once from the reviewed merge SHA, publish the digest and bind it to chart and values revisions. Apply an additive migration once with a serialized job. Deploy that digest to staging. Exercise authenticated chat and a gateway read/write across a pod restart. | Use an isolated AWS account. Run existing deploy preflights, inspect their side effects and deploy the candidate there. Submit one task to the changed compute backend, verify it completes once, writes its terminal status and releases capacity. Check errors and queue age during the rollout. |
| Production review | A service owner approves the exact digest, chart, values, migration revision and staging evidence. A database owner must review destructive DDL, long locks or a change incompatible with the running version. | Prepare a production CloudFormation change set from the reviewed source and pinned assets using production context. Record account, region, stack, change-set ARN, replacements and IAM changes. Require an infrastructure owner to approve that exact change set before execution. Review any preflight that mutates resources before it runs in production. |
| Rollout and recovery | Record the last healthy Helm revision and digest. Apply the same migration and artifact, wait for readiness, then repeat the authenticated smoke. On upgrade failure use atomic rollback. On a later smoke failure restore the recorded revision, verify traffic and keep promotion failed. | Execute the approved change set, wait for stack completion and rerun the task smoke. On failure stop further promotion, observe CloudFormation rollback and verify the previous compute path. For an application-level regression after stack success, prepare a reverse change set from the last healthy assembly. Replaced state can require backup restoration. |

**ABCA release workflow (proposed).** Keep PR validation in the existing workflows. Add trusted staging, production planning and protected execution jobs in `repos/abca/.github/workflows/release.yml`. The commands below target an update to an existing application stack. The release configuration supplies the account, region, stack name, approved deployment profile and complete backend list for each environment. Preserve existing backends unless removing one is part of the reviewed change.

1. **PR and merge queue.** Run from the ABCA root. In CI, build, security and emulator are independent required jobs. The first two commands reproduce the build locally. The focused Jest run is a developer shortcut.

```bash
mise run install
mise run build
mise run test:integration
(cd cdk && yarn jest --runInBand --runTestsByPath \
  test/stacks/compute-selection.test.ts \
  test/constructs/ecs-agent-cluster.test.ts \
  test/handlers/orchestrate-task.test.ts)
```

| CDK test scope | Release evidence |
|---|---|
| [stacks/compute-selection.test.ts](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/test/stacks/compute-selection.test.ts), [stacks/agent.test.ts](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/test/stacks/agent.test.ts) | Which backends get provisioned, which is selected by default, and how the stack is wired. |
| [constructs](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/tree/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/test/constructs) | ECS sizing and task definition in `ecs-agent-cluster.test.ts`. For AgentCore, cover runtime wiring, AZ selection and session role. For MicroVM, run `lambda-microvm-compute.test.ts` and `lambda-microvm-stack.test.ts`. Add assertions for the exact resource or IAM grant changed. |
| [handlers](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/tree/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/test/handlers), [synthesis](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/tree/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/test/synthesis) | Routing, retries, cancellation and concurrency release, plus synthesis across profiles and stability of stateful logical IDs. |
| [emulator](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/tree/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/test/emulator) | Exercise task API and seat accounting through `mise run test:integration`. The repo describes this check as advisory. Require it for compute changes in the hosted ruleset. |

Require `build (agentcore)`, `Secrets, deps, and workflow scan` and `Emulator integration tests` on the candidate merge SHA. Keep deployment credentials out of PR jobs. A new commit dismisses review. Require a human owner for compute, upgrade and release-control changes.

2. **Staging.** A trusted job checks out the merged SHA, installs dependencies and builds. Use a separately bootstrapped staging account. In each environment, run the following from `cdk/` with its own AWS role. Set `AWS_REGION` explicitly. Supply the same reviewed deployment context to each command, including MicroVM image identifiers when applicable.

```bash
set -euo pipefail
test "$(aws sts get-caller-identity --query Account --output text)" = "${EXPECTED_ACCOUNT:?}"
: "${AWS_REGION:?}" "${STACK:?}" "${COMPUTE_TYPES:?}"
ctx=(-c "stackName=$STACK" -c "compute_types=$COMPUTE_TYPES")
unset ABCA_SKIP_BOOTSTRAP_PREFLIGHT ABCA_SKIP_LOG_DELIVERY_PREFLIGHT
npx tsx scripts/preflight-bootstrap.ts "${ctx[@]}"
node --experimental-strip-types scripts/preflight-log-delivery.ts --check-only "${ctx[@]}"
yarn cdk synth "$STACK" "${ctx[@]}" --output cdk.out
yarn cdk diff "$STACK" --app cdk.out --method change-set --exclusively
```

A log-delivery preflight exit of 2 means a migration would delete legacy delivery resources. Hold for a reviewed maintenance window and rerun the checks afterward. Fail on a missing deploy profile, account or region mismatch, failed diff, or unexpected dependent-stack change. For a multi-stack release, prepare and review every affected stack in dependency order.

Staging prepares a change set, executes its ARN and runs `scripts/release-compute-smoke.sh`. The smoke requires the selected backend, a completed task and released capacity. The release dispatch reruns build, emulator and full security before staging. The same planning script runs with production context after staging passes.

3. **Production plan.** From the same merged SHA, repeat the account checks, check-only preflights, synthesis and diff under the production profile. Use the production assembly for both planning and promotion. The planning role may publish assets and prepare a change set. Restrict execution to the protected job.

```bash
name="release-${GITHUB_RUN_ID:?}-${GITHUB_RUN_ATTEMPT:?}"
yarn cdk deploy "$STACK" --app cdk.out --exclusively \
  --method prepare-change-set --change-set-name "$name" --require-approval never
aws cloudformation describe-change-set --stack-name "$STACK" \
  --change-set-name "$name" > change-set.json
jq -er 'select(.Status == "CREATE_COMPLETE" and .ExecutionStatus == "AVAILABLE") | .ChangeSetId' change-set.json
```

Attach the resulting ARN, commit, asset identifiers, account, region, stack, full diff and staging task ID to the review. Hold IAM or network expansion, conditional or definite replacement, deletes and backend removal for explicit owner review. Require a recovery plan for stateful changes. Treat a verified empty plan as a no-op.

4. **Production execution.** The protected environment requires an independent reviewer. Serialize updates per account/region/stack. Load the ARN and stack ID from the approved plan record and recheck target identity and executability before assuming or using execution permissions. An expired, superseded or regenerated plan requires fresh approval.

```bash
set -euo pipefail
test "$(aws sts get-caller-identity --query Account --output text)" = "$EXPECTED_ACCOUNT"
aws cloudformation describe-change-set --change-set-name "$APPROVED_CHANGE_SET_ARN" |
  jq -e --arg stack "$APPROVED_STACK_ID" \
    '.StackId == $stack and .Status == "CREATE_COMPLETE" and .ExecutionStatus == "AVAILABLE"'
aws cloudformation execute-change-set --change-set-name "$APPROVED_CHANGE_SET_ARN"
aws cloudformation wait stack-update-complete --stack-name "$APPROVED_STACK_ID"
```

Repeat the bounded task smoke against production. On stack failure, stop and verify CloudFormation rollback. If the stack update succeeds but the task fails, prepare a reverse change set from the last healthy release and review it before execution. Restore replaced data from its tested backup when required. [CDK diff options](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-diff.html) · [CDK change-set options](https://docs.aws.amazon.com/cdk/v2/guide/ref-cli-cmd-deploy.html)

For a change to ECS container privileges, extend the existing construct fixture with a synthesis assertion, for example:

```ts
const { template } = createStack();
const tasks = Object.values(template.findResources('AWS::ECS::TaskDefinition'));
expect(tasks.length).toBeGreaterThan(0);
for (const task of tasks) {
  for (const container of task.Properties.ContainerDefinitions) {
    expect(container.Privileged).not.toBe(true);
  }
}
```

## Implemented release paths

Highlighted nodes show steps added or strengthened by the patches. Both releases start with a manual dispatch on main after merge.

```mermaid
flowchart LR
  subgraph ABCA
    A[PR and merge queue] --> B[Require build, PR security and emulator]
    B --> C[Dispatch and rerun build, full security and emulator]
    C --> D[Stage change set and smoke selected backend]
    D --> E[Production synth, diff and change-set ARN]
    E --> F[Independent approval of ARN]
    F --> G[Execute ARN and smoke]
  end
  subgraph Platform
    H[PR and merge queue] --> I[App checks and Alembic rehearsal]
    I --> J[Dispatch, revalidate and publish digest]
    J --> K[Separate staging EKS and DB]
    K --> L[Migration, Helm, smoke and rollback drill]
    L --> M[Independent approval of candidate]
    M --> N[Production migration, Helm and smoke]
    N -->|Rollout or smoke fails| O[Restore healthy workload and verify]
  end
  classDef added fill:#d9f7de,stroke:#18713a,color:#102819,stroke-width:2px;
  class B,C,D,E,F,G,I,J,K,L,M,N,O added;
```

| Platform step | Implementation | Release condition |
|---|---|---|
| Validate PR | `.github/workflows/platform-pr.yml` | Run gate tests, lint, unit tests, secret scan, Helm lint/render and agent image builds. |
| Rehearse Alembic | `migration-compatibility` → `deploy/rehearse-migration.sh` | Upgrade a disposable PostgreSQL database from the deployed revision. Preserve seeded data and pass old and new application probes. |
| Publish once | `.github/workflows/release.yml` → `ecr-push.yml` → candidate job | Rerun validation, compare the build digest with ECR and record the commit, repository, digest and Alembic baseline/head. The commit identifies chart and values. |
| Migrate and deploy staging | `helm-environment.yml` → `deploy/release-environment.sh` | On the private runner verify target identity and the healthy previous release. Run `deploy/migrate-reviewed.py` under a transactional advisory lock. Upgrade the digest-pinned workload. Use a separate cluster and database for staging. |
| Prove recovery | Staging runs `deploy/upgrade-reviewed.sh` and `deploy/smoke-agent.sh` | Verify authenticated invocation and memory persistence, roll back to the previous revision against the expanded schema, smoke it and redeploy the candidate. |
| Approve and release | Production needs successful staging and the candidate record | Match independent approval to this run and candidate. Recheck target, previous digest and schema, apply the expansion and deploy the same candidate. |
| Recover automatically | `deploy/upgrade-reviewed.sh` | Helm 3 uses `--atomic`, Helm 4 uses `--rollback-on-failure`. After a bad manifest or failed post-upgrade smoke, explicitly restore the saved revision. Verify restored images and smoke. The run stays failed. |

The workflow updates an existing healthy, digest-pinned release. Establish that baseline before onboarding a service. Keep the expanded schema during workload rollback. Remove old schema in a later reviewed release after the rollback window closes.

## Required release gates

Each required check must report success for the candidate being promoted. Failure, cancellation, an unexpected skip or missing evidence blocks the next stage. Only the protected production job can deploy. Approval expires when the reviewed candidate or target changes.

| Gate | ABCA compute (CDK) must block when… | Platform agent (Helm) must block when… |
|---|---|---|
| PR and merge queue | Build, CDK tests/synth, PR security scan or emulator fails. The changed backend lacks coverage. An upgrade or change to release controls has only bot approval. | Lint, tests, secret scan, container build or chart validation fails. Service discovery omits an affected agent. An upgrade or change to release controls lacks independent owner review. |
| Target and release identity | Account, region, stack or configured backends differ from the approved target. Bootstrap or log-delivery preflight fails. The production diff or executable change set is missing or stale. | Cluster, namespace, database or Alembic baseline differs from the release record. The image digest is missing, or chart, image, migration or values differ from the approved record. |
| State and compatibility | A stateful deletion or replacement lacks owner review and a tested recovery path. A required log-delivery migration has no approved maintenance plan. | Migration rehearsal fails, candidate head is ambiguous, a lock times out, or either app version fails read/write checks on the expanded schema. Destructive DDL must wait for a separate release after the rollback window. |
| Staging and recovery readiness | The staging stack fails, the smoke task runs on the wrong backend, times out, fails to complete or leaves a concurrency seat occupied. | Migration, Helm readiness, authenticated invocation, memory read/write or rollback drill fails. An upgrade has no recoverable healthy revision with a retained image digest. |
| Production authorization | An independent infrastructure owner has not approved this production change-set ARN, including IAM expansion, public exposure and replacements. A regenerated ARN needs fresh review. | An independent service owner has not approved the staged digest, chart, production values and migration revision. A changed database baseline requires a new compatibility check and approval. |
| After production starts | Stop promotion on stack failure, verify CloudFormation rollback and check the previous compute path. A failed task smoke after stack success requires a reviewed recovery change set. | Migration failure stops before Helm. Rollout failure triggers atomic workload rollback. A failed authenticated smoke triggers rollback to the recorded healthy revision. Failed recovery verification freezes promotion and alerts the operator. |

## Implementation plan

| Order | Change and location | Acceptance test |
|---|---|---|
| 1. Enforce merge gates | ABCA: align hosted required checks with the emitted job names in [build.yml](e1-release-changes/abca/.github/workflows/build.yml), [security-pr.yml](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/.github/workflows/security-pr.yml) and [emulator.yml](e1-release-changes/abca/.github/workflows/emulator.yml). Update Mergify and upgrade approval rules. Platform: add `.github/workflows/platform-pr.yml` with real-PostgreSQL migration compatibility checks. | A failing emulator run blocks an ABCA compute PR, a bot-only upgrade waits for a human, and an incompatible schema change blocks the platform PR. |
| 2. Produce reviewable candidates | Add a trusted `.github/workflows/release.yml` in each repo. ABCA records the assembly, assets and target context. Platform fixes [ECR publication](e1-release-changes/agentic-platform/.github/workflows/ecr-push.yml) and pins digests in the [Helm image helper](e1-release-changes/agentic-platform/k8s/helm/charts/agentic-service/templates/_helpers.tpl). | Wrong-account CDK planning and a missing platform image digest each stop the release before staging deployment. |
| 3. Exercise staging and recovery | ABCA deploys to staging and exercises the selected compute path. Platform uses the separate staging EKS cluster and database, serialized migration and [Helm deploy wrapper](e1-release-changes/agentic-platform/deploy/deploy-application.sh). | An incomplete task or leaked seat blocks ABCA. In platform staging, inject a readiness failure and, separately, an authenticated smoke failure. In both cases the healthy workload must serve against the expanded database and the failed release must stay red. |
| 4. Protect production execution | Configure environment reviewers, target-scoped roles and deployment serialization. ABCA executes the approved change-set ARN. Platform rechecks the approved release record and database revision under lock. | Withhold approval, substitute an ARN or digest, and change the baseline in separate staging-equivalent runs. Each case must prevent execution. Verify ordinary CI and operator paths cannot bypass the protected role. |
| 5. Enable the first production promotions | Release one repo at a time with its owner. Record candidate, approval, deployment result, smoke result and recovery evidence. | Enable routine promotion only after both staging recovery drills and the gate tests pass. Close each release only after its production smoke passes. |

- **Coordinate the two releases.** For independent changes, finish one production rollout and observe its smoke and service metrics before starting the other. For a shared contract, stage both combinations that will coexist, release the backward-compatible provider first and keep the previous consumer working through its rollback window. GitHub concurrency groups are repository-scoped, so use a shared release window or external lock if the workflows must exclude each other.

## Implemented gates and test evidence

The inventory above describes the original revisions. The [platform patch](e1-release-changes/platform-release-gates.patch) applies to `d94cc2f`. Its entry points are the [release workflow](e1-release-changes/agentic-platform/.github/workflows/release.yml), [environment promotion workflow](e1-release-changes/agentic-platform/.github/workflows/helm-environment.yml) and [PR validation workflow](e1-release-changes/agentic-platform/.github/workflows/platform-pr.yml). ABCA’s [release patch](e1-release-changes/abca-release-gates.patch) applies to `681770d`. It was applied and tested in a separate local clone to preserve the upstream checkout and its contribution workflow.

| Proposed gate | Implemented and verified locally | Remaining production evidence |
|---|---|---|
| ABCA merge, plan, review and execute | Merge queue requires the actual build, security and emulator check names and a maintainer/admin team approval. Bot approval removed. A DynamoDB table or S3 bucket removal or possible replacement requires a successful AWS Backup validation tied to the original physical resource. Workflow prepares a single-stack change set, checks sibling-stack diffs and executes the approved ARN only. Synthetic AWS responses exercised wrong account, wrong stack, replaced or obsolete plan, failed stack update, wrong backend and unreleased capacity. | Confirm hosted branch rules, team membership, restore-drill freshness and separate recovery evidence for other stateful or nested resources. Prove the staging and planning identities cannot execute a production change set, including through CDK bootstrap roles. Run the full release against an isolated AWS account. |
| Platform publish and deploy | Publisher enumerates all eight source Dockerfiles at this revision and compares the build digest to ECR’s digest. Real Helm lint and client rendering passed. Synthetic upgrade tests exercised readiness failure, incorrect deployed image, unauthenticated access, stale memory, failed authenticated invocation and failed rollback. Recovery checks the stored image manifest and reruns ingress and memory probes. | Confirm registry access from both clusters and demonstrate recovery with real pods, EKS admission, ingress routing, IRSA and the target values. Client rendering uses a synthetic account and region. |
| Expand-first database migration | On local PostgreSQL 18 with pgvector, both checkouts passed all eight real PostgreSQL memory/session probes on the current schema and again with a synthetic additive migration. A migration that removed seeded data was rejected by the rehearsal. The actual transactional migration runner rejected stale baseline, changed head and a concurrent lock. Dropping a column failed and PostgreSQL preserved both the column and original revision. | The migration runs from the environment’s private release runner under a PostgreSQL advisory lock and transaction. CI is configured for PostgreSQL 16. Verify the actual production version, deployed commit, data volume and lock contention in staging. The catalog guard covers public table columns. Constraints, triggers, functions and application semantics still need owner review. |
| Independent approval for both repos | Both workflow paths check GitHub’s production reviewer rule and reject missing, stale, bot or self approvals. The review comment binds the run attempt to the candidate printed in the workflow summary. ABCA binds the change-set ARN. The platform binds the candidate commit, previous deployed commit, repository digest and Alembic revisions. It checks the previous image against the ECR commit tag before migrating. | Configure required owners and protected refs in GitHub, verify that admin bypass and direct deployment permissions are restricted, and exercise the real approval with a different person. |

## Local verification

**Local verdict.** All 14 release-gate test methods passed (6 ABCA, 8 platform), including negative scenarios. ABCA’s native CDK Jest suite passed 9,808 tests with 42 skipped and its coverage thresholds active. ECS synthesis succeeded with a synthetic account and AZ context, yielding one ECS cluster and no unresolved lookups. The Docker-backed emulator suite and a live target diff remain unverified. The platform’s full `make test` is **red**: four tests fail collection because this checkout lacks `diy_agent` and `pydanticai_agent`. The same four collection errors reproduce at untouched revision `d94cc2f`. The platform linter reports the same 119 findings in the original and modified trees. These checks remain enabled and block promotion. No GitHub approval, AWS stack update or EKS rollout was performed. [Test results](e1-release-changes/results.txt)

**Reproduce.** From the assignment root, with Helm, Bash, jq and Python with PyYAML available, run `repos/agentic-platform/.venv/bin/python e1-release-changes/test_release.py` after the platform’s locked uv install. It applies both patches to clean temporary clones of the pinned revisions and runs both gate suites. With uv and PostgreSQL tools on PATH and pgvector and uuid-ossp available, apply the platform patch to the local agentic-platform checkout with `git -C repos/agentic-platform apply ../../e1-release-changes/platform-release-gates.patch` before running `e1-release-changes/rehearse-local.sh`. This starts and stops a disposable loopback database and injects migration variants only in a temporary checkout. [Gate suite](e1-release-changes/test_release.py) · [Database rehearsal](e1-release-changes/rehearse-local.sh)

## Where the gates can give false confidence

| Repo | Failure mode | Control and how to verify it |
|---|---|---|
| ABCA | A planning or operator identity still has production execution permissions. A green review in GitHub then covers only deployments that use that workflow. | Scope OIDC and CDK bootstrap trust separately for planning and execution. Verify the effective policies with the account owner and exercise a denied execution in staging. |
| ABCA | An emulator passes while real IAM, capacity, networking or backend selection differs. A smoke test of the default backend can miss the change. | Compare the actual task ID, compute backend, heartbeat and owner to the staging task and check its concurrency seat. Exercise each changed backend; one smoke covers only the selected path. |
| Platform | The correct digest appears in Helm history while ingress still serves an old pod, or the smoke reaches another healthy endpoint. | Bind endpoint and target values to the environment. The smoke checks anonymous rejection, a fresh session nonce and memory persistence. Correlate its request with the serving pod’s image before live sign-off. |
| Platform | A small rehearsal passes but production data contains uncovered rows, longer transactions or schema dependencies. Workload rollback cannot recover lost data. | Rehearse with representative sanitized data and both app versions. Inspect migration SQL, monitor lock duration, and verify backup restore separately for stateful changes. |
| Both | A change edits its own gate, or administrators can deploy outside the protected job. Static YAML and synthetic reviewers cannot establish effective permissions. | Require independent review for workflow, gate script and ownership changes. Inspect hosted rules, runner isolation and cloud permissions. Verify direct deployments are denied outside the authorized role. |

Production approvals use the exact comment printed in the run summary. After a verified release, update the protected deployed-SHA and Alembic-baseline records for the next run. The review check reads GitHub’s recorded environment approvals. [GitHub workflow review history](https://docs.github.com/en/rest/actions/workflow-runs#get-the-review-history-for-a-workflow-run)

Production requires the actual protected environments, reviewers and OIDC roles. Platform also needs separate release runners with private network access to staging and production, the environment-specific DB/cluster identifiers, a dedicated smoke identity, the current production SHA/Alembic revision and a prior healthy digest-pinned release. ABCA needs protected staging, production-plan and production environments, a deployment profile per target and a dedicated smoke identity for the selected backend. The workflow files list the exact variables and secrets. No hosted settings were changed.

## AI prompts

[E1 prompts](e1-release-changes/E1-prompts.md)
