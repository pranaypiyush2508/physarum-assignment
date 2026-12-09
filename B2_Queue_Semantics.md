# B2 — Queue semantics

## B2.1 — Current queue inventory

**Task path** · DynamoDB `SUBMITTED` → async orchestrator → `QUEUED` at the user concurrency cap → scheduled pickup. [Task write](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L827) · [Async invoke](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L875) · [Admission step](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/orchestrate-task.ts#L108)

| Setting | Task admission | Evidence |
|---|---|---|
| Queue type | DynamoDB `QUEUED` rows. EventBridge triggers pickup every minute. Pickup sets `SUBMITTED` and invokes Lambda asynchronously. | [Stack wiring](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L1594) · [Schedule](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/admission-queue-pickup.ts#L146) · [Pickup and dispatch](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L246) |
| Visibility timeout | None. A conditional status update claims the row. Tasks still queued after 24 hours from `created_at` are marked `FAILED`. | [Claim](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L246) · [Age calculation](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L142) · [Default](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/admission-queue-pickup.ts#L44) · [Expiry check](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L393) |
| DLQ and retry configuration | No admission DLQ. If the pickup invoke call throws, pickup attempts to requeue for the next sweep. The orchestrator alias sets zero async function-error retries. Expiry records `queue_timeout`. | [Invoke failure](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L275) · [Alias retry config](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-orchestrator.ts#L830) · [Expiry write](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L312) · [Stranded-task backstop](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L1607) |
| Dedupe and claim | Optional API `Idempotency-Key` lookup. Conditional pickup by `task_id`. Fresh `queue_pickup_id` per dispatch. | [Request header](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/create-task.ts#L48) · [Lookup](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L397) · [Claim and nonce](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L246) |
| Ordering | `StatusIndex` sorts by `created_at`. Each sweep attempts oldest-first pickup per user, up to available capacity. | [Index](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/task-table.ts#L154) · [Query](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L124) · [Per-user grouping](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L382) · [Capacity and pickup loop](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L417) |

**SQS failure queues** · All four are **Standard**, with **14-day retention** and **30-second default visibility**. No FIFO deduplication, FIFO ordering, or SQS `maxReceiveCount` redrive. [AWS CDK Queue reference](https://docs.aws.amazon.com/cdk/api/v2/docs/aws-cdk-lib.aws_sqs.Queue.html) · [AWS Lambda stream failure destinations](https://docs.aws.amazon.com/lambda/latest/dg/services-dynamodb-errors.html)

| SQS DLQ | What sends failures there | Evidence |
|---|---|---|
| `FanOutDlq` | Task-events DynamoDB Streams mapping, configured for three retries and partial batch failure reporting. | [Queue](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/fanout-consumer.ts#L184) · [Mapping](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/fanout-consumer.ts#L321) |
| `ApprovalMetricsPublisherDlq` | Task-events DynamoDB Streams mapping, configured for three retries and partial batch failure reporting. | [Queue](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/approval-metrics-publisher-consumer.ts#L112) · [Mapping](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/approval-metrics-publisher-consumer.ts#L162) |
| `ReconcilerDlq` | Task-table DynamoDB Streams mapping for terminal transitions, configured for three retries, batch bisection, and partial batch failure reporting. | [Queue](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/orchestration-reconciler.ts#L125) · [Mapping](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/orchestration-reconciler.ts#L145) |
| `WebhookProcessorDlq` | Async GitHub screenshot processor when deploy-preview screenshots are enabled. Lambda uses its default of two retries on function errors. | [Queue and Lambda wiring](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/github-screenshot-integration.ts#L215) · [Feature gate](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/stacks/agent.ts#L2183) · [AWS Lambda async retry defaults](https://docs.aws.amazon.com/lambda/latest/dg/invocation-async-error-handling.html) |

## B2.2 — Delivery and ordering

- **Delivery.** Task admission is best effort. A crash after `QUEUED → SUBMITTED` and before Lambda invoke can strand the task. The reconciler can mark it `FAILED`. At-least-once applies to the DynamoDB Streams consumers and Standard SQS DLQs. [Claim and dispatch](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L246) · [Reconciler](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-stranded-tasks.ts#L175) · [Lambda Streams](https://docs.aws.amazon.com/lambda/latest/dg/with-ddb.html) · [SQS Standard](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues.html)
- **Duplicates.** Concurrent submissions can both miss the `Idempotency-Key` lookup. One sweeper wins each conditional claim, but Lambda can redeliver the invoke. An accepted invoke that appears to fail can also trigger requeue and a second dispatch. [Key lookup](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L397) · [Invoke and requeue](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L275) · [Lambda async delivery](https://docs.aws.amazon.com/lambda/latest/dg/invocation-async-error-handling.html)
- **Ordering.** Each sweep attempts oldest-first pickup per user. Index lag and direct submissions can let newer tasks jump ahead. Async execution can reorder starts and completions. [Index query](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L124) · [Pickup loop](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/reconcile-admission-queue.ts#L417) · [Direct invoke](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L875) · [Index consistency](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.ReadConsistency.html)

## B2.3 — Proposed queue design

**Keep DynamoDB admission and add a transactional outbox.** Reuse the scheduled pickup Lambda as the dispatcher. Route new tasks and tasks with confirmed uploads through the same queue so neither path can bypass older ready work. Assign order when a task becomes ready. [Task creation](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/shared/create-task-core.ts#L875) · [Upload confirmation](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/confirm-uploads.ts#L540) · [Pickup schedule](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/constructs/admission-queue-pickup.ts#L146) · [Transactional outbox](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html)

| Decision | Design and tradeoff |
|---|---|
| **DynamoDB vs SQS** | DynamoDB reuses the existing admission path and supports local contention and failure tests. Ready work can wait for the next sweep, and ABCA owns dispatch recovery and the failure backlog. SQS Standard offers managed buffering and DLQ redrive with best-effort order. SQS FIFO orders delivery within a user group, but a failed head can delay that group. Both SQS options still need application coordination for worker start order. [SQS Standard](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues.html) · [SQS FIFO](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/FIFO-queues-understanding-logic.html) |
| **Strict starts per user** | Allocate a monotonic sequence per user. Check the head against the base table in the claim transaction. Atomically reserve the user slot and the slot for the verified owning team and set a per-user start gate. Release the gate when the worker records startup or the attempt is terminal. Keep the slots until the run ends. Rotate among eligible teams so one backlog cannot monopolize dispatch. A slow start delays that user's next start, while other users and already-running tasks can proceed. |
| **Dedupe** | Atomically reserve `(user_id, Idempotency-Key)` with the task write. Return the existing task for a matching request and reject key reuse with a different payload. Insert the outbox row in the transaction that makes the task ready. At the worker boundary, atomically claim `(task_id, run_generation)` before doing work. Fence stale generations on worker start and state updates. `queue_pickup_id` remains a trace ID. This adds conditional writes and makes replay explicit. [DynamoDB transactions](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis.html) |
| **Fail fast and replay** | Make one application dispatch attempt per generation. A definite failure moves the task and outbox to `FAILED`, records the error and attempt ID, releases reservations, and alerts the operator. An ambiguous invoke or missing start acknowledgement gets a deadline. Reconcile the generation at expiry and fail it only if startup never won the conditional update. Quarantine invalid or repeatedly failing work as a terminal DynamoDB record. Preserve the failure reason and enough metadata to inspect or replay it. An authorized operator can replay after fixing the cause, with a new generation and a new sequence at the tail. No application backoff or automatic replay. A transient outage takes operator time to recover. |

### Proposed task flow

```mermaid
flowchart TD
    ready["Task ready<br/>Direct submission or confirmed uploads"]
    queued["DynamoDB transaction<br/>Queue task and write outbox row with user sequence"]
    claim["Scheduled pickup claims the user's head<br/>Reserve user and team slots and set a start deadline"]
    invoke["Invoke orchestrator with task ID and generation"]
    started["Worker claims generation and records startup<br/>Open the gate for the user's next task"]
    running["Run task<br/>Release slots on completion or failure"]
    failed["Record failure and alert operator<br/>Release slots and open the user's gate"]
    replay["Operator fixes cause and replays<br/>New generation at the queue tail"]

    ready --> queued
    queued -->|"User gate open and slots available"| claim
    claim --> invoke
    invoke -->|"Startup acknowledged"| started
    started --> running
    claim -.->|"Start deadline expires without acknowledgement"| failed
    invoke -->|"Definite dispatch failure"| failed
    failed -->|"Manual replay"| replay
    replay --> queued
```

A repeated submission with the same key and payload returns the existing task. Duplicate or stale deliveries cannot win the worker's generation claim.

**Proposed queue logic**

```text
on_ready(task):
  transaction: allocate user sequence, mark QUEUED, insert outbox row

dispatch(user_head):
  transaction: verify head and open start gate, reserve user and team slots,
               set DISPATCHING and a start deadline
  invoke async with task_id and run_generation

worker_start(task_id, generation):
  transaction: verify current generation and unexpired start gate,
               claim generation once, record RUNNING, advance user head and clear the start gate
  begin work

dispatch_failed_or_expired(task_id, generation):
  transaction: if generation has not started, mark FAILED,
               release reservations, advance user head and clear the start gate

finish_run(task_id, generation):
  transaction: mark the run terminal and release its slots once

manual_replay(task_id):
  transaction: verify FAILED, increment generation, allocate new tail sequence,
               mark QUEUED, insert new outbox row
```

**Rollout and checks.** Backfill queued rows in a deterministic per-user order during a coordinated cutover. Route all ready-task entry points together to avoid mixed ordering. In DynamoDB Local, race submissions and dispatchers across users and teams. Inject lost invoke responses, dispatcher crashes, slow starts, and stale deliveries after replay. Assert one task per idempotency key, monotonic starts per user, enforced slot limits, and no leaked slots after a terminal transition. Validate Lambda delivery and worker startup behavior separately in AWS. Wire startup acknowledgement into the orchestrator and worker startup path. [Existing DynamoDB Local harness](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/test/handlers/shared/microvm/lifecycle-local.test.ts#L20) · [Orchestrator session start](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/cdk/src/handlers/orchestrate-task.ts#L201) · [AgentCore worker entry](https://github.com/aws-samples/sample-autonomous-cloud-coding-agents/blob/681770d5095e21c805d9678d94a9b2ccdc8b8e03/agent/src/server.py#L749)

## Verification

- **Confirmed from source:** Admission wiring, conditional claims, async dispatch, and all four SQS failure destinations in ABCA `681770d`. AWS documentation supplies service defaults.
- **Local implementation:** The standalone Python prototype uses real DynamoDB transactions for the outbox, startup gate, slot reservations, generation claims, and manual replay. A fake transport supplies synthetic dispatch errors and acknowledgements. [Queue implementation](b2-queue/queue_service.py) · [Synthetic tests](b2-queue/test_queue_service.py)
- **Tested:** The 12-case DynamoDB Local suite covers concurrent submission and delivery, exact-deadline races, slot accounting, and injected transaction conflicts. The mixed workload submitted 144 requests for 72 unique tasks across 12 users and two teams. All 72 tasks completed after 96 generation dispatches, including 24 manual replays. Per-user starts stayed ordered and the slot counters matched live reservations after each sweep.
- **Fixed during stress testing:** A DynamoDB transaction conflict could leave a definite dispatch rejection in `DISPATCHING` until timeout. State transitions now re-read the generation and retry bounded database conflicts. The transport still gets one dispatch attempt per generation.
- **Integration pending:** The prototype scans for eligible heads locally. ABCA integration still needs candidate discovery at scale, authenticated replay, worker acknowledgement, and alert wiring. Live Lambda and production quotas remain unverified. Personal verification by the submitter is unrecorded.

### Run the synthetic tests

Start DynamoDB Local on port 18191, then from the assignment root run:

```sh
uv run --with-requirements b2-queue/requirements.txt python -B -m unittest discover -s b2-queue -v
```

The suite uses temporary tables and dummy credentials. Set `B2_DYNAMODB_ENDPOINT` to use a different loopback HTTP port.

## AI prompts used (unedited excerpts)

```text
Topic : B2 queue semantics
TODOs:
1\. `Inventory the queue design: SQS type, visibility timeout, DLQ config, dedupe, ordering. Cite files.`\
2\. `State the delivery semantics (at-least-once?) and where duplicates or reordering could occur.`\
3\. `Design changes: FIFO vs standard, dedupe key, backoff, poison handling. Tradeoffs for each.`
```

```text
**Task admission it uses Pub/Sub or Queue publish and ack  mechanism ??**
```

```text
ask me quetions for the options we have and its trade offs and pros and cons no fluff&#x20;
to design the queue 
```

```text
1 A as fewest changes are needed there and we own the service so we can write it locally and stress test and synthetically mimic and test our queuing
2 B  as it doesnt bloat the requests from 1 user and we are abel to handle multiple user requests from multiple teams together with slot budgeting&#x20;
3 **B · Fail fast with manual replay.&#x20;**
```
