# E1 release changes

The two source directories show the added and modified files at their original upstream paths. Each patch applies the same changes to its pinned upstream checkout, including deletions.

| Upstream checkout | Proposed source | Patch |
| --- | --- | --- |
| ABCA at `681770d` | [Release workflow](abca/.github/workflows/release.yml), [CDK release scripts](abca/scripts/), [gate tests](abca/.github/tests/test_release.py) | [ABCA patch](abca-release-gates.patch) |
| Agentic platform at `d94cc2f` | [Release workflow](agentic-platform/.github/workflows/release.yml), [deployment scripts](agentic-platform/deploy/), [Helm changes](agentic-platform/k8s/helm/), [gate tests](agentic-platform/.github/tests/test_release.py) | [Agentic platform patch](platform-release-gates.patch) |

The ABCA patch removes `.github/workflows/auto-approve.yml`.

The [E1 answer](../E1_Safe_Shipping.md) describes the design and lists the prerequisites for local verification. The [test harness](test_release.py) applies both patches to temporary checkouts and runs the gate suites. [Recorded results](results.txt)
