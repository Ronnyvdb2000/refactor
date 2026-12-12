# Recovery row verification — 12 December 2026

Journal replay now compares the complete inserted/updated row with the recorded
JSON in the DML `RETURNING` expression. Previously the runtime returned the
actual row as text and sent it back in a separate SQL equality query. This saves
one database execution per replayed INSERT/UPDATE and avoids retransmitting the
actual row. It does not reduce journal changes or transaction boundaries.

The comparison remains PostgreSQL JSONB equality over the complete row,
including generated columns. Exact old-row matching, trigger handling, native
foreign-key validation, sequence restoration, per-transaction commits and the
exclusive fenced writer are unchanged. A mismatch still rolls back the replay
savepoint and prevents application access to the disposable database.

Local validation: 65 tests passed against disposable PostgreSQL 16.2 across
project changes, recovery cache, runtime and runner. This includes insert and
update generated-column mismatch rollback, exact numeric/text round trips,
foreign keys, sequence restoration and restart/recovery. The existing storage
CI runs these tests on PostgreSQL 17; that result must be checked before merging.
No production speedup is claimed: compare the next normal recovery's replay
seconds, changes and writer lease duration after deployment. No duplicate
production workload or scoring reset is required.
