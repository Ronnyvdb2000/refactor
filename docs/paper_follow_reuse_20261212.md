# Reuse immutable prices during legacy paper follow-up

Production run `48965240734` completed successfully, created the first v3 basket
and confirmed one Telegram notice. Its writer lease lasted 1,123.439 seconds
(18m43s): restore 121.289 seconds and application 1,002.150 seconds. The v1
follow-up took most of the application time. V1 remains blocked on DV,
2026-11-30; v2 has no baskets. V3 is pending its entry session.

Legacy refresh requests the entire ticker history and commits each ticker even
when every returned price conflicts with an already stored immutable row.
The operational follow-up wrapper now reads the current batch's saved prices
once and bypasses retrieval only when every closed session from the frozen
snapshot has valid USD open/close, dividend and split values. Current and future
sessions are never required early. Missing rows, wrong currencies, invalid
numbers and provider failures retain the original behavior. A DV hole is still
requested and is never removed or filled with a substitute.

The frozen engines, model implementation, snapshots, price rows, protocols,
advisory locks, R2 lease and Telegram logic are unchanged. The cache exists only
within a legacy refresh call and the original engine function is restored on
exit, including failure. New v3 decisions still perform fresh eligibility and
currency checks. Stage and coverage logs expose the next run's progress.

Validation: 65 focused paper tests passed; two native database tests were skipped
locally. Tests exercise the actual legacy refresh function: complete saved
prices cause zero provider requests, INSERTs or commits; a DV hole still invokes
the provider; new data keeps the original conflict-preserving INSERT and commit;
provider failures escape. V3 protocol digest remains
`dad0ccfa7d424648fe2a2e978d629a1a9dbf52d85f2d73b1114ec7309030cdcf`.
Production blocking-time improvement is not yet measured.
