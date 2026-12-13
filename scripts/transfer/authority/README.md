# Startup session for an independent holder

The host component is inactive. Neither the Windows updater nor the signed transfer controller includes this directory. The test target compiles StartupSession.cs with the managed source, CHIEF_PAIR_ONLY and CHIEF_AUTHORITY_HOST. The independent operator must build and review its own host boundary before enrollment. No production provider, account, channel, signing change or service installation is included.

## Session contract

1. Independently authenticate the client, application identity, account and installation. Acquire a continuous exclusive lease over the account and its writers. Retain the durable store outside the account and every restore boundary. Check the current owner, protections, active grant, signed package and rollback media under this lease. Treat any missing, uncertain or rolled-back authority as unavailable.
2. Create a single StartupSession under that lease for the authorized transaction and phase. The durable holder selects and records the nonce. IssueChallenge exposes the ticket once. RecheckChallenge, ExpectedDigest and LatestHead allow comparison before consumption. The caller must verify the exact launch, evidence and owner frames, including the separate approval inventory where configured. Choose one receipt comparator. Only one successful UseChallengeOnce is possible.
3. The authenticated holder reads the actual desktop file, installed package and signed offer. It derives the lease identifier from the independent owner, generation and current connection. Inspect and Measure must verify their own sources. An external host must never mirror the request's hashes, accept a claimed connection inventory, resume a terminated lease or derive authority from an app-owned file.
4. Current returns a fresh snapshot for the same consumed nonce while the retained head, registration proof, nonce, owner, live lease, permissions, measured files and time bounds still agree. The desktop checks each field without invoking custom getters. The first-start measurement covers the immutable preflight observation. Record a possible dispatch separately from that observation, without concealing changes in any other input.
5. Only the independent controller may call MarkPossibleDispatch after checking admission and before acknowledging it. RecordPossibleDispatch must independently persist and read back exactly this nonce's intent under the same exclusion. Refuse a preexisting, replaced or cleared intent. The desktop requires dispatchRecorded to change from false to true before accepting a grant and immediately before dispatch. Reconciliation must never make this transition.
6. Close the session on any mismatch, lost response, clock or lease failure. Hold unresolved work for independent inspection. A replacement host needs a fresh lease and challenge after proving what happened. Never clear a durable spend to retry. The signed transfer and return paths still require independent registration and later-work verification.

## Verification

Run the repository tests with Node 22 and the Windows build prerequisites.

```
node --test scripts/tests/managed-transfer.test.mjs
node --test scripts/tests/transfer-desktop.test.mjs
```

The tests use synthetic owners and disposable stores. An in-memory recorder stands in for the operator's separate dispatch journal. They exercise loss, drift, stale and competing requests. They establish no real service identity, independently protected storage, reboot persistence, active lease, package registration, enrollment or authorization for delivery.
