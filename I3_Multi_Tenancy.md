# I3 — Multi-tenancy

ABCA coding tasks and EKS chat already scope some data by user or task. The proposed design assigns one verified team per operation for admission, data access, and billing.

## I3.1 — Current tenancy inventory

| Control | ABCA | agentic-platform on EKS |
|---|---|---|
| **Concurrency** | **10 active tasks per user.** CDK sets the cap. The orchestrator enforces it with a conditional DynamoDB update keyed by `user_id`. Excess tasks queue on normal submission. Pickup retries oldest first per user every minute and fails queued tasks after **24 hours from creation**. Upload confirmation can return **429** at capacity. [Cap](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L666) · [Enforcement](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/orchestrator.ts#L191) · [Queue defaults](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/admission-queue-pickup.ts#L38) · [Queue handling](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L382) · [Upload path](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/confirm-uploads.ts#L467) | **No configured per-user or per-team cap** on the chat path. Helm sets **one chat replica** with **100m CPU and 256 MiB memory requested** and a **512 MiB memory limit** per pod. [Chat controller](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/agent/agentic_chat/controller/agentic_chat_controller.py#L12) · [Helm values](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/values/applications/agentic-chat-values.yaml#L6) · [LiteLLM config](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/litellm/templates/configmap.yaml#L59) |
| **IAM** | Cognito identifies the caller. Worker STS roles enforce `task_id` on DynamoDB keys, `user_id` on S3 trace writes and attachment reads, and `task_id` on artifact writes. The AgentCore runtime retains shared Memory and GitHub secret access. [Caller identity](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/gateway.ts#L39) · [Worker policy](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/agent-session-role.ts#L169) · [Runtime grants](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L936) | Cognito authenticates requests. IRSA grants AWS access by workload service account in `default`. Agent workloads share an IAM role and the LiteLLM master key. [Authentication](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/core/middleware/auth/auth_middleware.py#L56) · [Agent role](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/irsa/agent.tf#L5) · [Shared key](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/litellm/agent-secret.tf#L15) |
| **Data partitioning** | The shared task table is keyed by `task_id`. API handlers enforce user ownership on list and get. AgentCore Memory uses repo actors for coding tasks and user actors for repo-less tasks. [Task keys](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-table.ts#L122) · [List](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/list-tasks.ts#L250) · [Get](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/get-task.ts#L145) · [Memory actors](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/memory.py#L96) | Memory Gateway derives the owner from the verified caller. The Helm default uses **AgentCore Memory**, scoped by user actor and session. The PostgreSQL option enforces ownership in queries and a guarded upsert. The checked-in schema has no database row-level security (RLS). Retrieval uses one configured knowledge base without a caller-derived team filter. [Caller identity](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/service/memory_gateway/api/caller_identity.py#L7) · [Helm default](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/values/applications/memory-gateway-values.yaml#L52) · [Actor and session](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/service/memory_gateway/client/memory/bedrock_agentcore_memory_client.py#L67) · [Postgres ownership](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/service/memory_gateway/client/memory/pg_memory_client.py#L85) · [Memory schema](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/alembic/versions/ceb61c324258_create_memory_tables.py#L23) · [Retrieval](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/service/retrieval_gateway/client/kb_client.py#L68) |
| **Team budgets** | Optional monthly budgets apply to users and Cognito groups. Task creation returns **429** at **100%** of a configured hard-stop budget. Terminal task cost rolls up to the user and each recorded team. [Budget keys](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/budget-table.ts#L35) · [Threshold](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/contracts/constants.json#L24) · [Rejection](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L495) · [Rollup](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/budget-rollup.ts#L129) | The checked-in LiteLLM configuration uses the shared credential and disables spend logging. [Key source](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/litellm/agent-secret.tf#L15) · [Proxy config](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/litellm/templates/configmap.yaml#L59) |

**Documented limit.** The ABCA design lists **10 submissions per user per hour**. The current create path has no corresponding counter. The API Gateway stage is configured for **60 requests/s**, burst **100**, with a separate IP-based WAF rule. [Design](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/docs/design/ORCHESTRATOR.md#L183) · [Create path](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L397) · [Stage throttle](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-api.ts#L459) · [WAF rule](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-api.ts#L566)

**Scope.** Static review of ABCA `681770d` and agentic-platform `d94cc2f`. Live overrides and cloud quotas remain unverified.

## I3.2 — Noisy neighbors and cost attribution

- **ABCA queue.** The cap is per user. Twenty submitters from one team can collectively pass admission for up to **200 active tasks**, subject to downstream capacity. The shared pickup worker reads every queued task before grouping by user. [Cap](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L666) · [Admission](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/orchestrator.ts#L191) · [Queue sweep](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L123)
- **Chat capacity.** Teams share the chat and LiteLLM deployments, each with one replica by default. ABCA bursts can throttle chat if they share a Bedrock quota. [Chat replicas](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/values/applications/agentic-chat-values.yaml#L8) · [LiteLLM replicas](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/litellm/values.yaml#L8) · [ABCA model access](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L955) · [Chat model routes](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/litellm/templates/configmap.yaml#L10)
- **ABCA spend.** A **$5 task** for a user in two teams adds **$5 to each team's budget**. In-flight costs can exceed a hard stop because submission checks recorded spend and rollup happens after completion. [Rollup](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/budget-rollup.ts#L64) · [Team updates](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/budget-rollup.ts#L127) · [Hard stop](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/budgets.ts#L439)
- **Chat spend.** A shared LiteLLM key and disabled spend logs leave no per-team model cost record on this path. The stack defines no team allocation for EKS, Aurora, or Redis. [Key](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/litellm/agent-secret.tf#L15) · [Spend logs](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/litellm/templates/configmap.yaml#L64) · [Shared stack](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/stacks/platform-eks/main.tf)

Static review. Live contention and bills were not measured.

## I3.3 — Multi-team controls

Use one immutable `tenant_id` per task, chat request, and meter record. An authenticated user selects a team, and the API verifies membership against a tenant registry before routing or writing data. Webhooks resolve the tenant from their registered integration, and child tasks inherit their parent's tenant. This gives a multi-team user one billing owner per operation. [ABCA identity](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/gateway.ts#L39) · [Task record](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L771) · [Chat authentication](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/core/middleware/auth/auth_middleware.py#L56)

### Proposed request flow

```mermaid
flowchart TB
    Request["Task or chat request"] --> Tenant["Verify team membership and bind tenant_id"]

    subgraph ABCA["ABCA · Coding tasks"]
        Slots{"User, team and deployment<br/>slots available?"}
        Slots -->|No| Queue["Bounded team queue"]
        Queue -->|Round-robin retry| Slots
        Slots -->|Yes| Worker["Run task with tenant-scoped<br/>repo, state and storage access"]
        Worker --> Finish["Release slots once<br/>Record task usage"]
    end

    subgraph EKS["agentic-platform · Chat"]
        Chat["Route to team namespace<br/>Apply namespace quota to workloads"]
        Chat --> Data["Read team memory and knowledge base"]
        Chat --> ModelQuota{"Model gateway<br/>Within team request, token<br/>and concurrency limits?"}
        ModelQuota -->|No| Throttle["Return 429"]
        ModelQuota -->|Yes| Model["Call Bedrock<br/>Record billable attempt usage"]
    end

    Tenant -->|Task| Slots
    Tenant -->|Chat| Chat
    Finish -->|Deduplicate by task ID| Ledger[("Per-team usage ledger")]
    Model -->|Deduplicate by attempt ID| Ledger
```

| Control | ABCA changes | agentic-platform changes |
|---|---|---|
| **Quotas** | In CDK and the orchestrator, acquire the user, tenant and deployment slots in one DynamoDB transaction with a task-keyed lease. Release it once on completion, cancellation or reconciled failure. Keep upload confirmation on the same admission path. Bound backlog per tenant and change pickup to round-robin across tenant queues with FIFO within each tenant. [Admission](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/orchestrator.ts#L191) · [Upload confirmation](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/confirm-uploads.ts#L467) · [Queue pickup](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L123) | Apply namespace CPU, memory and pod quotas in Terraform and Helm. At the shared model gateway, use a tenant-scoped credential and enforce requests/minute, tokens/minute and in-flight limits before forwarding. Reserve estimated input plus maximum output tokens, then settle against provider usage. Give interactive chat a reserved share wherever chat and ABCA use the same Bedrock quota pool. [Helm resources](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/values/applications/agentic-chat-values.yaml#L28) · [LiteLLM router](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/litellm/templates/configmap.yaml#L73) · [Kubernetes quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/) |
| **Tenant boundaries** | In task APIs and CDK, authorize tenant and owner, scope the queue and list indexes by tenant, and bind worker access to tenant/task DynamoDB keys and tenant S3 prefixes. Authorize repo access through a tenant-to-repo mapping. Scope repo memory to tenant plus repo and repo-less memory to tenant plus user. [Task keys](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-table.ts#L122) · [Owner check](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/get-task.ts#L145) · [Worker policy](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/agent-session-role.ts#L169) · [Memory actors](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/memory.py#L96) | Deploy tenant workloads into separate namespaces. Bind Kubernetes RBAC and IRSA to each namespace and service account, and use default-deny network policies with explicit gateway access on an enforcing CNI. In the gateways, map the validated tenant to its own AgentCore memory and knowledge base. If PostgreSQL is used, add tenant keys and enforce RLS alongside user ownership. [Chart service account](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/agentic-service/templates/serviceaccount.yaml#L1) · [IRSA trust](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/irsa/agent.tf#L5) · [Memory routing](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/service/memory_gateway/client/memory/bedrock_agentcore_memory_client.py#L39) · [Retrieval routing](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/service/retrieval_gateway/client/kb_client.py#L68) · [Network policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/) |
| **Metering** | Replace Cognito-group fan-out in the rollup with one owning tenant per task. Reuse the task-keyed deduplication marker. Record model usage and worker duration separately, reconcile against provider billing, and reserve estimated budget at admission if the limit must cover in-flight work. [Current rollup](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/budget-rollup.ts#L127) · [Budget check](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/budgets.ts#L439) | Replace the shared master key on the chat path. Meter each billable attempt at the model gateway with tenant, request ID, attempt ID, model, tokens and cost. Deduplicate event delivery by attempt ID and include streams and provider retries. Track costs with missing usage as pending reconciliation. Allocate CPU and memory portions of EKS worker charges by namespace CPU-hours and GiB-hours of requested resources. Report idle capacity, the control plane, and shared Aurora and Redis as platform overhead until measured allocation is available. [Key source](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/litellm/agent-secret.tf#L15) · [Spend settings](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/litellm/templates/configmap.yaml#L59) · [Shared services](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/stacks/platform-eks/main.tf#L136) |

**Rollout.** Pilot two teams. Backfill existing resources from verified ownership mappings and keep ambiguous records out of tenant views. Before expanding, test that one team's exhausted quota leaves the other team's allowance available, cross-tenant reads fail, and retries neither leak slots nor duplicate charges.

**Example EKS quota.** Illustrative limits for an existing `team-a` namespace. The quota bounds pod resources at Kubernetes admission. [Kubernetes ResourceQuota](https://kubernetes.io/docs/concepts/policy/resource-quotas/) · [Kubernetes LimitRange](https://kubernetes.io/docs/concepts/policy/limit-range/)

```yaml
apiVersion: v1
kind: LimitRange
metadata:
  name: workload-defaults
  namespace: team-a
spec:
  limits:
    - type: Container
      defaultRequest:
        cpu: 100m
        memory: 256Mi
      default:
        cpu: 500m
        memory: 512Mi
---
apiVersion: v1
kind: ResourceQuota
metadata:
  name: workload-quota
  namespace: team-a
spec:
  hard:
    pods: "8"
    requests.cpu: "2"
    requests.memory: 4Gi
    limits.cpu: "4"
    limits.memory: 8Gi
```

## Local implementation and synthetic tests

The [SQLite reference implementation](i3-implementation/tenancy.py) runs tenant membership checks, bounded round-robin task dispatch, task and chat quota enforcement, owner-scoped session access, and transactional usage settlement. It accepts verified caller IDs at its boundary and injects the model provider for tests. The [Kubernetes quota manifest](i3-implementation/team-a-quota.yaml) targets an existing team namespace.

**23 synthetic tests passed in three consecutive runs.** The base suite checks quota isolation, ownership, and duplicate dispatch and settlement. The stress suite added:

- **Task contention.** Drained 192 tasks across eight teams with 24 concurrent workers, three submission attempts and three settlement attempts per task. Every task dispatched and charged once, and the deployment and user caps held.
- **Model contention.** A 128-attempt burst across four teams admitted two concurrent attempts per team. An ambiguous provider timeout kept its reservation across restart without blocking other teams. The request window reopened at 60 seconds.
- **Input and arithmetic failures.** The initial stress run exposed malformed usage accepted as settlement, missing or blank resource IDs, and SQLite integer overflow in totals. The fixes reject invalid input without freeing capacity and sum usage with exact arithmetic. Regression checks also cover worker settlement rollback and provider usage above the reservation.

[Base tests](i3-implementation/test_tenancy.py) · [Stress tests](i3-implementation/test_tenancy_stress.py)

```sh
python3 -m unittest discover -s i3-implementation -v
```

The prototype uses local SQLite and a synthetic provider. ABCA and agentic-platform integration, live namespace enforcement, and reconciliation with cloud bills remain open.

## Verification

- **Confirmed from source:** ABCA admission, ownership and budget rollup. EKS workload limits, memory ownership and LiteLLM configuration. Citations pin the reviewed revisions.
- **Inferred:** Queue delays and shared Bedrock contention. Live load, quota overlap and billing records were not measured.
- **Proposed:** Production wiring and the live two-team pilot. The example YAML parsed locally and its quota arithmetic was checked. The example was not applied to a cluster.

These checks were done with AI assistance. Personal verification by the submitter is unrecorded.

## AI prompts used (unedited)

```text
Use the flows and exploration that we  have explored in the understanding phase :/Users/swiggy/Documents/Physarum_Assignment/Understanding/updates \
and \
we will be working on :\
Topic : I3 — Multi-team / one platform&#x20;

TODOs :
1\. `Inventory the current tenancy model: per-user concurrency, IAM scoping, data partitioning. Cite the limits and where they're enforced.`\
2\. `Where do noisy-neighbor and cost-attribution problems appear when multiple teams share this?`\
3\. `Design multi-team controls: quotas, namespace/tenant boundaries, per-tenant metering. For each, what changes and where.`

lets start working on 1
```

```text
crisp , informative no fluff ?
```

```text
rest of all makes sense&#x20;
Data partitioning is RLS or org level partitioning + security ??
```

```text
lets go to 2 
```

```text
no fluff??
```

```text
- **ABCA spend:** A $5 task can count as $5 against each of two team budgets. how and why ??
```

```text
okay lets move onto 3 
```
