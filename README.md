# Physarum platform engineering take-home

| Update | Answers | Supporting evidence |
| --- | --- | --- |
| Understand | [U1–U3](Understanding/updates/Update1_Understand.md) | [Unedited prompts](Understanding/updates/prompts_log.md) |
| Design and extend | [E1 safe shipping](E1_Safe_Shipping.md), [I3 multi-tenancy](I3_Multi_Tenancy.md), [B2 queue semantics](B2_Queue_Semantics.md) | [E1 proposed code](e1-release-changes/), [E1 release review](E1_Release_Review.md), [E1 prompts](e1-release-changes/E1-prompts.md), [release test results](e1-release-changes/results.txt) |
| Judge AI work | [J1 pipeline review](J1.md), [J2 isolation review](J2.md), [reflection](reflection.md) | [J2 isolation findings](J2_Isolation_Review.md) |

I3 and B2 include local test instructions and the available prompt excerpts. J1 and J2 include their original AI exchanges. The E1 result log records the local checks and the checks still open.

## Upstream checkouts for local verification

The release and isolation test harnesses expect these two upstream repositories under `repos/`. To reproduce those checks from a fresh checkout of this submission, run these commands from its root.

```sh
mkdir -p repos
git clone https://github.com/aws-samples/sample-autonomous-cloud-coding-agents.git repos/abca
git -C repos/abca checkout --detach 681770d5095e21c805d9678d94a9b2ccdc8b8e03
git clone https://github.com/aws-samples/sample-agentic-platform.git repos/agentic-platform
git -C repos/agentic-platform checkout --detach d94cc2fe58f530e47a1c51e032fa30f269690198
(cd repos/agentic-platform && uv sync --locked)
```

The E1 gate suite applies both [release patches](e1-release-changes/) to temporary copies of the pinned upstream checkouts. The PostgreSQL rehearsal uses a local agentic-platform checkout with the platform patch applied. See [E1 local verification](E1_Safe_Shipping.md#local-verification) for prerequisites and commands.
