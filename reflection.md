# Reflection

- I’d revise E1 after seeing both app versions pass against an additive schema locally. A Helm rollback can restore the old image while leaving the new schema in place, so I’d require a rollback smoke that reads and writes against that schema and then retries the release. [Release test results](e1-release-changes/results.txt)
- I’d revise I3 after the same user and session ID produced the same memory lookup in two teams even though their sessions were separate. I’d trace that user through memory, retrieval, secrets, and artifact reads in two-team staging before signing off. [Isolation tests](i3-verification/test_isolation.py)
