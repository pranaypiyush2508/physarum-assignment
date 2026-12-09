# Update 1 — Unedited prompts

The blocks below reproduce the prompts from this conversation for the U1–U3 analysis. The headings are editorial.

## U1 — ABCA

````
In ABCA, find the entry point that receives a new task (API route / handler). Give file path + function name. Open the code, do not summarise the README.
````

````
Build the AWS resource chain for one task: submit → queue → orchestrator → state store → isolated compute → opened PR. Table: Hop | resource (logical construct name) | defining file | why it exists.
````

````
List the durable orchestrator steps in execution order, with the file + function for each.
````

````
Map out the task states and in/out transitions from the code, and highlight terminal states.
````

````
Map the isolation boundary for one run: network, credentials/role, compute — file for each, and what the session can/cannot reach.
````

````
Trace ONE task end-to-end, from the moment it's submitted to the moment a PR exists, as a numbered hop list:\
\
\- Max 10 hops.\
\- Each hop = the resource/construct involved + the exact file that defines it\
\
(use the real file path, and name the symbol — handler, construct class,\
\
table, or function).\
\
\- Exactly one lead sentence of prose per hop. No paragraphs.\
\
\- Don't give me the happy-path only — if a task can park (e.g. queue backstop,\
\
admission control, reconciler sweep), name the hop where that branch lives.\
\
Then do the concrete walk-through I actually care about:\
\
the "add a health-check endpoint" task. Say exactly where it ENTERS the system,\
\
what it touches as it moves, and where it EXITS (which handler / which PR path).\
\
Keep it to the same hop-by-hop shape.

Create mermaid digram to support the answer
````

````
Short, specific answers are preferred so create an explaination that is concise easy to infer by a reviewer
````

## U2 — agentic-platform

````
In agentic-platform repo, which CI workflow runs on push, what does it build, and where does it push? Cite the workflow file + trigger.
````

````
Trace: image → registry → Helm release → running pod. Name the chart, values files, and how the environment is chosen.
````

````
Separate the two lifecycles: what Terraform provisions (base) vs what Helm deploys (apps). List modules + charts with paths.
````

````
Where do runtime secrets come from? Trace ExternalSecret → SecretStore → cluster, with file paths.
````

````
On a bad deploy, describe the rollback path and its limits. What is NOT automatically rolled back?
````

````
Follow "git push" all the way to a serving pod, and for each stage give me\
\
the concrete name AND the file that defines it:\
\
1\. CI — which workflow actually fires on push, and its job/step names.\
\
2\. Image — the registry, repo naming, tag, and the script that builds/pushes.\
\
3\. Helm — the release name, chart path, and which values file it reads.\
\
4\. Migrations — WHEN they run relative to the app rollout, and what runs them.\
\
5\. Secrets — where runtime secrets come from and how they land as env vars.\
\
6\. Rollback — the exact command / mechanism to undo a bad deploy.\
\
Then do the concrete one: pick ONE changed source file (e.g.\
\
src/agentic_platform/agent/agentic_chat/controller/agentic_chat_controller.py)\
\
and follow it push → running pod, naming each artifact it becomes.\
\
Rules:\
\
\- One file path per claim. If a step isn't wired up (no trigger, no script),\
\
say so explicitly instead of describing the intended flow.\
\
\- Mark each step CONFIRMED (I can open the file) vs INFERRED.\
\
\- Call out anything that looks disabled or commented out — I care more about\
\
what's real than what's designed.\
\
\- No code blocks, no chart dumps.\
\
Close with a one-line Mermaid sequenceDiagram:\
\
Developer -> CI -> Registry -> Cluster -> DB -> User\
\
(only the participants/arrows you actually verified).
````

````
Short, specific answers are preferred so create an explaination that is concise easy to infer by a reviewer
````

## U3 — Shared production environment

````
List the infra layers each system needs (identity, model access, secrets, observability, cost/limits, network) and say for each: share or separate? Cite where each lives today.
````

````
Design ONE production environment running both. Mermaid box diagram: shared layer vs per-system layer; where each workload belongs (Lambda / ECS / K8s).
````

````
Assume the shared control plane (identity or secrets) fails — blast radius across both, ranked, and the FIRST signal to watch for each.
````

````
Where do noisy-neighbor / cost-attribution problems appear once both share a platform? Cite current limits in each repo.
````

````
Look at both repos and help me figure out how we should split the shared platform stuff from per-system/workload stuff.\
\
Give me:\
1\. What should be shared vs kept separate.\
2\. Where each workload belongs across the repos.\
3\. The top 2 shared-ops risks with this setup.\
\
Also give me a concrete example: pick one layer to share first (identity, model access, secrets, or observability) and explain why.\
\
Back it up with evidence—point to the exact files or places in both repos where each of those four layers lives right now. Include Mermaid diagrams wherever they help make the split or data/control flow easier to see, and finish with a clean Mermaid \`flowchart TD\` diagram showing the shared layer vs the per-system layer.\
\
````

````
Short, specific answers are preferred so create an explaination that is concise easy to infer by a reviewer
````
