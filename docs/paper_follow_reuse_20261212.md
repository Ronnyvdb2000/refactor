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

Production verification on commit `c4ff638a6f03608fa18414ff357955de568270f9`,
run `48972704029`, succeeded. Of 235 legacy tickers, 233 had complete saved
prices; two still required the provider. V1 follow-up took 10.474 seconds and
v2 took 5.174 seconds. Total writer occupancy fell from 1,123.439 to 165.258
seconds (about 85%): restore 126.250 seconds, application 39.007 seconds.
The original v1 DV/2026-11-30 blocker and original v3 batch
`26cf10e6-06fb-4ddd-8963-189735a95009` remained intact. V3 waited for its entry
session, protocol hashes matched, and zero new Telegram notices were sent.
