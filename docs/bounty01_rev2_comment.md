@andrei-idni Revision 2 replaces the 27 Nov design and the 30 Nov amendment. One text, commit `056a1f3`:

https://github.com/Harrytutor/tau-testnet/blob/056a1f3db9334649ab0fcb33b1736e891dd8f22f/docs/bounty01_revision_2.md

Evidence, same commit: https://github.com/Harrytutor/tau-testnet/blob/056a1f3db9334649ab0fcb33b1736e891dd8f22f/evidence/bounty01_rev2/results.json

- **Own definitions, own timings.** The action, registers, wake, holding and fee reserve are defined in that text. The 10:29 design is credited only for a payment under a clause keeping its own registers. Timings are from this run, tau-lang `6ea436e8` (main's pin), via `tau_native.TauInterface`.

- **Who pays.** A clock step costs 1 from a reserve the funding action wrote, credited to the proposer. Below 1 the holding returns to origin and is not stepped, so a per-block wake cannot run forever for free. An arrival adds 1 to the sender's fee and does not run unpaid. An execute adds 1, paid by the executor.

- **Recipients.** `o201` is `bv[384]` and is whatever the clause writes. Rent writes a constant pubkey. The allowance copies the execute's destination. There is no recipient list. Every non-return is screened by the owner's current o5, as in Amendment 1. A return to the origin or the owner is the exception.

- **The run.** 14 steps. Builds 78.7, 214.0 and 1069.6 ms. Steps 9.5–27.4 ms, median 20.6. Each step matched on a new interpreter. Of 1000: Alice kept 796, draws 100, refund 100, 3 of the reserve back to Bob, 1 to the proposer. Block apply and a two-node reorg have not been run.

- **Admission, and no split.** Bytes ≤ 4096, ≤ 64 comparisons, depth ≤ 32, widths in {16, 24, 64, 384}, streams `i200`–`i222` and `o200`–`o206` only (not `i6`–`i11`, not `i26`). Stored on the clause and recomputed; a mismatch is invalid everywhere. Wall-clock is not in the meter. Past `validation_ceiling` the block is not accepted now and is not invalid, as main already does. Eight builds of the slowest clause plus 16 steps at the measured max are 9.0 s.

- **Queue.** 16 steps and 8 texts a block, strict FIFO by `(due height, id)`, no skipping. 24 distinct texts: 8+8+8. 40 wakes of one text: 16+16+8. 40 distinct texts: five blocks of 8. The oldest id is in the first block.

- **Routes.** A credit a clause writes does not start the recipient's arrival rule, and neither does a retractable or an approval release. A royalty paid by the payer's clause arrives whole; the share has to be written by that clause.
