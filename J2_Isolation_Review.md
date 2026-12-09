# J2 — Isolation review

## Summary verdict

**Changes required before sign-off.** The I3 prototype demonstrated session isolation, independent queue and model allowances, and idempotent local settlement. The [isolation suite](i3-verification/test_isolation.py) returned **3 passes and 5 failures** across four controls. Team-scoped memory, retrieval, secret configuration, and egress policy rendering for both team namespaces failed. Live artifact-read authorization and automatic recovery remain unverified.

## Risks

| Severity | Finding |
|---|---|
| **Critical** | The proposed shared service account exposes every secret to any worker using it. The checked-in EKS configuration shares an IAM role and LiteLLM credential, and neither rendered team namespace includes a default-deny egress policy. |
| **High** | The same user and session produce the same memory lookup in both team contexts. Retrieval sends both teams to the same knowledge base without a server-enforced tenant filter. |
| **High** | Local queue and model quotas held under load. Spend admission is absent from the prototype, and ABCA’s direct Bedrock calls sit outside LiteLLM’s limits. |
| **High** | An abandoned worker lease or ambiguous model timeout can hold capacity until manual settlement. Task-scoped artifact writes passed locally. Cross-team artifact read denial still needs a live check. |

## Keep and change

**Keep** ABCA’s isolated execution and task-scoped credentials, tenant-scoped sessions, bounded team queues, and idempotent usage settlement.

**Change** EKS to use team namespaces and narrowly scoped workload identities. Enforce verified tenant identity at the memory, session, retrieval and storage boundaries. Default-deny egress and explicitly allow required destinations. Enforce per-team request, token and spend limits across the model paths. Reconcile abandoned work and preserve diagnostic evidence before cleanup.

## Required before final sign-off

- [ ] **Identity and data.** In two-team staging, verify each team can access its own secrets, sessions, memory, retrieval results and artifacts, and is denied the other team’s resources. Include a user who belongs to both teams.
- [ ] **Egress.** From running pods in both teams, confirm that approved destinations are reachable and disallowed test destinations are blocked.
- [ ] **Capacity and spend.** Exhaust Team A’s queue, model and spend allowances. Confirm Team B can still submit and chat. Exercise both LiteLLM and ABCA’s direct Bedrock path.
- [ ] **Recovery.** Terminate a running worker and simulate an ambiguous model timeout. Confirm automatic reconciliation restores capacity, preserves diagnostic evidence and records each billable outcome once.
- [ ] **Delivery.** Rerun the isolation suite, attach staging evidence, and obtain reviewer sign-off before delivery.
