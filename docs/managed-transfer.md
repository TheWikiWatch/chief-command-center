# Paired update controller

This is the inactive controller for reviewing a future engine transition. Version 0.1.56 is the only pinned starting package. The normal updater excludes the controller sources, keeps its existing entry point and has a separate output directory. The release build explicitly selects that ordinary path. No installer, channel, migration list, permissions or automatic activation changes are included.

## What the controller enforces

1. Require an authenticated, stopped account under a continuous exclusive lease. The host must measure the full profile roster, both connector inventories, jobs, active writers, pending work, permissions, devices and content. The initial implementation accepts only verified empty connector inventories. Missing evidence keeps the existing installation unchanged.
2. Bind a reservation to that measurement, both media, installed identity, security floor, the verified cold backup and the exact transaction. Verify Windows file identities and permissions under retained handles. Local protection and a digest alone cannot establish independent authority.
3. Record a one-use intent locally and with the independent witness before handing off to Windows. Recheck the binding and lease. The Windows call uses the original package volume with application shutdown and deferred registration disabled. The earlier-version option only applies to a separately authorized return.
4. Retain the same operation object and both media locks while Windows may still be working. Report uncertainty on an observation failure or lease loss. A lost handle cannot authorize release, replay or launch. After an exit, a matching historical receipt permits inspection only. Independently verify actual registration and reconcile the data before any other action.
5. For a return, require a different grant, the original account and consumed forward intent, a verified restoration of the earlier data and a separately retained, verified copy of later work. A mixed state or older snapshot in place of the later one stops the return. This controller never reverse-migrates data.

The paired executable has no host implementation in this change. It rejects all command-line requests and cannot obtain a reservation from job files. Its refusal exit is 3. Exit 4 holds for reconciliation, including after Windows reports a matching registration. A reservation result alone cannot start the app.

## Verification

Run `node --test scripts/tests/managed-transfer.test.mjs` on Windows with .NET Framework 4.8 and a .NET SDK 8 or later. The tests compile the guarded sources with disposable records, real file identities and current-user data protection. They replace the external authority and media and deployment operations with test implementations. The normal build selection check also runs on other platforms.

Before any enrollment, independently validate the production issuer, durable witness outside the restore domain, lease ownership through process death and the signed production package pair. Rehearse real deployment, interruption, cold startup and recovery in a disposable Windows environment. Require independent postconditions for jobs, owner and permissions before resuming service. Leave unsupported clients on the working version until their route is verified.
