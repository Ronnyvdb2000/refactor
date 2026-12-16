# Pipeline progression without per-bot evening waits

The central controller already dispatches the next source on workflow completion.
It still compared each evening source with its legacy cron timestamp, so a ready
next step could wait until 19:55, 20:05 or even 23:15 UTC. Those per-bot waits are
removed from both automatic progression and explicit day-restart progression.

The evening data cycle retains its existing shared 19:15 UTC eligibility
boundary. After that boundary, sources run in the reviewed pipeline order as
capacity becomes available. Their legacy timestamps remain cycle identifiers and
frequency/week-day metadata, not individual evening start appointments. Timed
morning/intraday source data moments and closed-UTC-day feature release remain
unchanged.

Each early-dispatched run carries the exact original `pipeline_slot` identity.
The planner and source-readiness check use that same identity, so a completed
19:22 scan satisfies its cycle even if its old timestamp was 20:05. Reaching
20:05 cannot dispatch it again. Untagged early runs, tags for another cycle,
schedule events with spoofed tags and starts before cycle eligibility do not
prove source completion. Source readiness remains advisory; durable source and
feature quality controls still decide data release.

Active sources prevent duplicate dispatch. Failed/uncertain controller attempts,
immutable selections, bounded retries and the prepared-source retry exclusions
remain protected. No scoring marker or historical data is changed.

Tests exercise immediate progression from Hoogland to BeursSignalen, active-run
blocking, no duplicate at the former clock times, exact early-run recognition,
restart progression, retained intraday gates and retained midnight feature gate.
Production progression must still be observed in normal runs after deployment.
