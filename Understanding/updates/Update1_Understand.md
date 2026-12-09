## Update 1 — Understand

This update covers ABCA task execution, the agentic-platform deployment path, and a production design for running both.

### U1 — Trace “add a health-check endpoint” from submission to PR

**CONFIRMED** from the ABCA code. This example assumes an onboarded `owner/repo`, no attachments, and the default AgentCore backend. [Repo validation](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts) (`repos/abca/cdk/src/handlers/shared/create-task-core.ts`) · [Compute defaults](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/compute-backend.ts) (`repos/abca/cdk/src/handlers/shared/compute-backend.ts`)

1. **Enter at `POST /v1/tasks`.** `CreateTaskFn.handler` receives `repo: "owner/repo"`, `workflow_ref: "coding/new-task-v1"`, and `task_description: "Add a health-check endpoint"`. [API route](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-api.ts#L934) (`repos/abca/cdk/src/constructs/task-api.ts`) · [Handler](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/create-task.ts#L32) (`repos/abca/cdk/src/handlers/create-task.ts`)
2. **Persist.** `createTaskCore` confirms the repo is onboarded, writes a `SUBMITTED` row to DynamoDB, and invokes the orchestrator asynchronously. [Submission](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts) (`repos/abca/cdk/src/handlers/shared/create-task-core.ts`) · [TaskTable](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-table.ts) (`repos/abca/cdk/src/constructs/task-table.ts`)
3. **Admit or queue.** `durableHandler` parks the task as `QUEUED` if the user is at capacity, and the scheduled pickup handler retries admission or fails an expired queue entry. [Admission](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/orchestrate-task.ts#L109) (`repos/abca/cdk/src/handlers/orchestrate-task.ts`) · [Queue pickup and expiry](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L356) (`repos/abca/cdk/src/handlers/reconcile-admission-queue.ts`)
4. **Start the worker.** After preflight and hydration, `AgentCoreComputeStrategy.startSession` sends the prompt to `invoke_agent` at `/invocations`, while a separate reconciler fails stale startup or approval rows. [Orchestrator](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/orchestrate-task.ts#L156) (`repos/abca/cdk/src/handlers/orchestrate-task.ts`) · [Session start](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/strategies/agentcore-strategy.ts#L38) (`repos/abca/cdk/src/handlers/shared/strategies/agentcore-strategy.ts`) · [Worker handler](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/server.py#L749) (`repos/abca/agent/src/server.py`) · [Reconciler](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-stranded-tasks.ts#L323) (`repos/abca/cdk/src/handlers/reconcile-stranded-tasks.ts`)
5. **Implement and verify.** `run_task` follows `coding/new-task-v1` to clone the repo, implement the endpoint, and verify the change, with an `AWAITING_APPROVAL` pause if Cedar gates an action. [Pipeline](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/pipeline.py#L1060) (`repos/abca/agent/src/pipeline.py`) · [Workflow](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/workflows/coding/new-task-v1.yaml#L41) (`repos/abca/agent/workflows/coding/new-task-v1.yaml`) · [Approval write](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/task_state.py#L648) (`repos/abca/agent/src/task_state.py`)
6. **Exit at GitHub.** `ensure_pr` reuses the task branch’s PR or opens one with `gh pr create`, and the worker stores the URL in `pr_url`. [PR post-hook](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/post_hooks.py#L658) (`repos/abca/agent/src/post_hooks.py`) · [URL write](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/task_state.py#L259) (`repos/abca/agent/src/task_state.py`)

```mermaid
flowchart LR
    A["POST /v1/tasks"] --> B["DynamoDB: SUBMITTED"] --> C["Admission"]
    C -->|"At capacity"| Q["QUEUED"]
    Q -->|"Pickup"| C
    Q -->|"Expired"| F["FAILED"]
    C -->|"Admitted"| D["Preflight → AgentCore"]
    D -.->|"Stale startup sweep"| F
    D --> E["Implement → verify"]
    E -->|"Policy gate"| H["AWAITING_APPROVAL"]
    H -->|"Resume"| E
    H -.->|"Stranded approval sweep"| F
    E --> P["GitHub PR → pr_url"]
```

---

### U2 — Trace a change from git push to a serving pod

**CONFIRMED at `d94cc2f`.** A push to GitHub does not trigger CI. The path to a serving pod starts with a manual deploy. [Workflow trigger](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/.github/workflows/ecr-push.yml#L1) (`repos/agentic-platform/.github/workflows/ecr-push.yml`)

| Stage | What actually happens |
| --- | --- |
| **1. CI** | **CONFIRMED.** **Build and Push Services** enables only `workflow_dispatch`. The `push` and `pull_request` triggers are commented out. Jobs `detect-changes`, `build-and-push`, and `summary` contain **Auto-discover services and detect changes**, **Build and push ${{ matrix.service }}**, and **Generate summary**. Discovery scans `docker/`, and the build step passes only the service name. [Workflow](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/.github/workflows/ecr-push.yml) (`repos/agentic-platform/.github/workflows/ecr-push.yml`) |
| **2. Image** | **CONFIRMED.** `./deploy/build-container.sh agentic-chat agent` pushes amd64 and arm64 images to ECR as `<account>.dkr.ecr.<region>.amazonaws.com/agentic-platform-agentic-chat:latest`. **INFERRED.** The CI build step would exit if reached because the script requires both service name and type. [Build script](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/build-container.sh) (`repos/agentic-platform/deploy/build-container.sh`) |
| **3. Helm** | **CONFIRMED.** `./deploy/deploy-application.sh agentic-chat agent --build` builds the image and installs or upgrades release `agentic-chat` with chart `k8s/helm/charts/agentic-service` and overlay `k8s/helm/values/applications/agentic-chat-values.yaml`. [Deploy script](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/deploy-application.sh#L32) (`repos/agentic-platform/deploy/deploy-application.sh`) |
| **4. Migrations** | **CONFIRMED.** After infrastructure setup and cluster access, an operator runs `./deploy/run-migrations.sh`, which executes `alembic upgrade head`. The app rollout has no migration hook or enforced ordering. [Deployment instructions](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/DEPLOYMENT.md#L145) (`repos/agentic-platform/DEPLOYMENT.md`) · [Migration script](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/run-migrations.sh#L112) (`repos/agentic-platform/deploy/run-migrations.sh`) · [App rollout](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/deploy-application.sh#L44) (`repos/agentic-platform/deploy/deploy-application.sh`) |
| **5. Secrets** | **CONFIRMED.** External Secrets uses `agentic-chat-secretstore` to fetch `LITELLM_KEY` from AWS Secrets Manager into Kubernetes Secret `agentic-chat-agent-secret`. The pod imports it via `envFrom.secretRef`. [ExternalSecret](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/agentic-service/templates/externalsecrets.yaml) (`repos/agentic-platform/k8s/helm/charts/agentic-service/templates/externalsecrets.yaml`) · [SecretStore](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/agentic-service/templates/secretstore.yaml) (`repos/agentic-platform/k8s/helm/charts/agentic-service/templates/secretstore.yaml`) · [Deployment](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/agentic-service/templates/deployment.yaml#L27) (`repos/agentic-platform/k8s/helm/charts/agentic-service/templates/deployment.yaml`) |
| **6. Rollback** | **CONFIRMED.** The script has no automatic rollback. In the target cluster, use `helm history agentic-chat -n default`, then `helm rollback agentic-chat <good-revision> -n default --wait`. **INFERRED.** An older release can still pull the bad `:latest` image. Terraform resources, database migrations and writes, and Secrets Manager values have separate lifecycles. [Deploy script](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/deploy-application.sh#L44) (`repos/agentic-platform/deploy/deploy-application.sh`) · [Helm rollback](https://helm.sh/docs/helm/helm_rollback/) · [Image values](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/values/applications/agentic-chat-values.yaml#L11) (`repos/agentic-platform/k8s/helm/values/applications/agentic-chat-values.yaml`) · [Terraform stack](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/stacks/platform-eks/main.tf) (`repos/agentic-platform/infrastructure/stacks/platform-eks/main.tf`) · [Migration script](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/run-migrations.sh#L112) (`repos/agentic-platform/deploy/run-migrations.sh`) · [Secret source](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/agentic-service/templates/externalsecrets.yaml#L16) (`repos/agentic-platform/k8s/helm/charts/agentic-service/templates/externalsecrets.yaml`) |

## Concrete change · agentic_chat_controller.py

**CONFIRMED.** The pushed commit stops at GitHub. A manual build from that checkout copies the controller into the **container image**, pushes the **ECR image**, and Helm references it in the **Deployment pod template**. In the serving pod, FastAPI's `/invoke` calls `agentic_chat_controller.invoke`. [Push trigger](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/.github/workflows/ecr-push.yml#L4) (`repos/agentic-platform/.github/workflows/ecr-push.yml`) · [Dockerfile](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/agent/agentic_chat/Dockerfile#L28) (`repos/agentic-platform/src/agentic_platform/agent/agentic_chat/Dockerfile`) · [ECR push](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/build-container.sh#L114) (`repos/agentic-platform/deploy/build-container.sh`) · [Pod template](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/agentic-service/templates/deployment.yaml#L14) (`repos/agentic-platform/k8s/helm/charts/agentic-service/templates/deployment.yaml`) · [FastAPI route](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/agent/agentic_chat/server.py#L26) (`repos/agentic-platform/src/agentic_platform/agent/agentic_chat/server.py`)

```mermaid
sequenceDiagram
    Developer->>GitHub: git push
    Note over GitHub: No CI trigger
    Developer->>Registry: Manual build and push to ECR
    Developer->>Cluster: Helm upgrade agentic-chat
    Cluster->>Registry: Pull image
    User->>Cluster: POST /api/agentic-chat/invoke
```

---

### U3 — Shared platform and workload boundaries

**Share observability first.** Put ABCA queue age and task failures next to chat latency, errors, and Bedrock throttling in one dashboard. Keep local telemetry and alerts so the dashboard stays outside both request paths. [ABCA dashboard](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-dashboard.ts) (`repos/abca/cdk/src/constructs/task-dashboard.ts`) · [Chat OTel collectors](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/kubernetes/otel-collectors.tf#L26) (`repos/agentic-platform/infrastructure/modules/kubernetes/otel-collectors.tf`)

## Share or separate

The split is a recommendation. The linked files show the current implementation.

| Layer | Recommended split | Where it lives today |
| --- | --- | --- |
| Identity | Share upstream human sign-in. Keep app clients and workload IAM separate. | [ABCA Cognito pool](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-api.ts#L425) (`repos/abca/cdk/src/constructs/task-api.ts`) · [Chat Cognito pool](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/cognito/user_pool.tf#L5) (`repos/agentic-platform/infrastructure/modules/cognito/user_pool.tf`) |
| Model access | Share Bedrock governance and capacity planning. Keep invocation roles and chat/batch quotas separate. | [ABCA direct Bedrock grants](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L964) (`repos/abca/cdk/src/stacks/agent.ts`) · [Chat LiteLLM model routes](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/litellm/templates/configmap.yaml#L10) (`repos/agentic-platform/k8s/helm/charts/litellm/templates/configmap.yaml`) |
| Secrets | Share Secrets Manager conventions. Keep values, reader permissions, and rotation separate. | [ABCA GitHub credential](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L437) (`repos/abca/cdk/src/stacks/agent.ts`) · [Chat LiteLLM key](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/litellm/agent-secret.tf#L15) (`repos/agentic-platform/infrastructure/modules/litellm/agent-secret.tf`) · [EKS secret sync](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/agentic-service/templates/externalsecrets.yaml) (`repos/agentic-platform/k8s/helm/charts/agentic-service/templates/externalsecrets.yaml`) |
| Observability | Share dashboards and cost reporting. Keep telemetry collection and log access per system. | [ABCA task dashboard](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-dashboard.ts) (`repos/abca/cdk/src/constructs/task-dashboard.ts`) · [Chat CloudWatch export](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/otel/templates/collector-logs.yaml#L75) (`repos/agentic-platform/k8s/helm/charts/otel/templates/collector-logs.yaml`) · [Chat X-Ray export](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/otel/templates/collector-traces.yaml#L28) (`repos/agentic-platform/k8s/helm/charts/otel/templates/collector-traces.yaml`) |

## Workload placement

- **ABCA CDK** owns Lambda for intake, orchestration, and queue pickup. Select the existing ECS Fargate backend for coding workers. Keep task state and budgets with ABCA. [Intake](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-api.ts#L666) (`repos/abca/cdk/src/constructs/task-api.ts`) · [Orchestrator](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-orchestrator.ts#L449) (`repos/abca/cdk/src/constructs/task-orchestrator.ts`) · [Queue pickup](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/admission-queue-pickup.ts#L107) (`repos/abca/cdk/src/constructs/admission-queue-pickup.ts`) · [Fargate task definition](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/ecs-agent-cluster.ts#L477) (`repos/abca/cdk/src/constructs/ecs-agent-cluster.ts`) · [State and budgets](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L341) (`repos/abca/cdk/src/stacks/agent.ts`)
- **agentic-platform** Terraform owns EKS and its data services. Helm owns chat agents, LiteLLM, and memory and retrieval gateways. Give the two systems separate VPCs and egress rules. [EKS stack](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/stacks/platform-eks/main.tf) (`repos/agentic-platform/infrastructure/stacks/platform-eks/main.tf`) · [Chat deploy](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/deploy-application.sh#L44) (`repos/agentic-platform/deploy/deploy-application.sh`) · [LiteLLM deploy](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/deploy-litellm.sh#L11) (`repos/agentic-platform/deploy/deploy-litellm.sh`) · [Gateway deploy](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/deploy-gateways.sh) (`repos/agentic-platform/deploy/deploy-gateways.sh`) · [ABCA egress](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/agent-vpc.ts#L216) (`repos/abca/cdk/src/constructs/agent-vpc.ts`)

## Top two shared-ops risks

1. **Bedrock contention and cost attribution.** ABCA caps concurrency at 10 tasks per user. Chat agents share a LiteLLM key and spend logging is disabled. **INFERRED:** Batch bursts can throttle chat on a shared quota, and the shared key makes per-user chat spend hard to attribute. [ABCA cap](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L666) (`repos/abca/cdk/src/stacks/agent.ts`) · [Shared key](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/litellm/agent-secret.tf) (`repos/agentic-platform/infrastructure/modules/litellm/agent-secret.tf`) · [Spend logging](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/litellm/templates/configmap.yaml#L64) (`repos/agentic-platform/k8s/helm/charts/litellm/templates/configmap.yaml`)
2. **Shared control-plane failure.** **INFERRED:** A broken identity issuer can disrupt both APIs. A broad secret-access failure can block ABCA startup checks and chat secret sync. [ABCA authorizer](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-api.ts#L593) (`repos/abca/cdk/src/constructs/task-api.ts`) · [Chat JWT verifier](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/src/agentic_platform/core/middleware/auth/token_verifier.py#L23) (`repos/agentic-platform/src/agentic_platform/core/middleware/auth/token_verifier.py`) · [ABCA preflight](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/preflight.ts#L386) (`repos/abca/cdk/src/handlers/shared/preflight.ts`) · [Chat SecretStore](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/agentic-service/templates/secretstore.yaml) (`repos/agentic-platform/k8s/helm/charts/agentic-service/templates/secretstore.yaml`)

```mermaid
flowchart TD
    subgraph Shared["Shared platform"]
        ID["Upstream human identity"]
        BR["Bedrock governance and capacity planning"]
        OPS["Observability and cost dashboard"]
    end

    subgraph ABCA["ABCA · CDK"]
        A["Lambda · intake, orchestration, queue pickup"]
        W["ECS Fargate · coding workers"]
        AS["Task state, budgets, workload IAM, secrets"]
        A --> W
        A --> AS
    end

    subgraph Chat["agentic-platform · Terraform and Helm"]
        C["EKS · chat agents and gateways"]
        L["EKS · LiteLLM"]
        CS["Aurora, ElastiCache, workload IAM, secrets"]
        C --> L
        C --> CS
    end

    ID -. federation .-> A
    ID -. federation .-> C
    W -->|ABCA role and quota| BR
    L -->|Chat role and quota| BR
    A -. telemetry .-> OPS
    W -. telemetry .-> OPS
    C -. telemetry .-> OPS
    L -. telemetry .-> OPS
```

---

### What I verified myself — Update 1

Scope: static repository inspection by the assistant at ABCA `681770d` and agentic-platform `d94cc2f`. The rows document the files opened in this analysis. They do not claim independent human verification.

| Claim | Bucket | File and symbol checked | What changed in the answer |
| --- | --- | --- | --- |
| Submission writes the task before the asynchronous invoke | ✅ CONFIRMED | [`createTaskCore`](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L828) (`repos/abca/cdk/src/handlers/shared/create-task-core.ts`) | DynamoDB comes before orchestration. |
| Admission can park a task and retry it | ✅ CONFIRMED | [`durableHandler`](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/orchestrate-task.ts#L109) (`repos/abca/cdk/src/handlers/orchestrate-task.ts`), [queue pickup `handler`](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L356) (`repos/abca/cdk/src/handlers/reconcile-admission-queue.ts`) | Queueing is conditional and has an expiry backstop. |
| The worker can create or reuse the PR | ✅ CONFIRMED | [`ensure_pr`](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/post_hooks.py#L658) (`repos/abca/agent/src/post_hooks.py`) | The worker post-hook owns the PR exit path. |
| No push-to-CI path at the pinned revision | ✅ CONFIRMED | [`on.workflow_dispatch`](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/.github/workflows/ecr-push.yml#L1) (`repos/agentic-platform/.github/workflows/ecr-push.yml`) | The push trigger is commented out, so the serving path is manual. |
| Manual CI build invocation omits a required argument | ⚠️ INFERRED | [Build step](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/.github/workflows/ecr-push.yml#L234) (`repos/agentic-platform/.github/workflows/ecr-push.yml`), [argument guard](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/deploy/build-container.sh#L6) (`repos/agentic-platform/deploy/build-container.sh`) | If the job reaches the build step, the script should exit before building. |
| Helm rollback can still resolve the bad image | ⚠️ INFERRED | [`image.tag` and `image.pullPolicy`](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/values/applications/agentic-chat-values.yaml#L11) (`repos/agentic-platform/k8s/helm/values/applications/agentic-chat-values.yaml`) | A previous Helm revision may still pull the current `:latest`. |
| Share observability first | ✏️ PROPOSED | [ABCA `TaskDashboard`](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L1652) (`repos/abca/cdk/src/stacks/agent.ts`), [chat `otel_collectors`](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/infrastructure/modules/kubernetes/otel-collectors.tf#L26) (`repos/agentic-platform/infrastructure/modules/kubernetes/otel-collectors.tf`) | Start with cross-system visibility while keeping workload controls separate. |

**Corrections to earlier assumptions:** The admission queue is a DynamoDB status and can occur after the first orchestrator invoke. The EKS app deploy is manual at this revision, with separate migrations and a mutable image tag. Sources are linked in the table.

**Still unverified:** No task, deployment, or rollback was executed against AWS. To verify live behavior, submit the example against an onboarded staging repo and confirm `pr_url`, then deploy a known image to staging and compare pod image IDs before and after rollback. [Task result write](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/task_state.py#L259) (`repos/abca/agent/src/task_state.py`) · [Pod image template](https://github.com/aws-samples/sample-agentic-platform/blob/d94cc2fe58f530e47a1c51e032fa30f269690198/k8s/helm/charts/agentic-service/templates/deployment.yaml#L23) (`repos/agentic-platform/k8s/helm/charts/agentic-service/templates/deployment.yaml`)

### Prompts used (unedited) — Update 1

See [prompts_log.md](prompts_log.md). Source links point to the pinned upstream revisions.
