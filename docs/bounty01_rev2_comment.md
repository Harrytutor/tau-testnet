@andrei-idni Revision 2 now runs inside `apply_block`. Commit `58c6f25`:

https://github.com/Harrytutor/tau-testnet/blob/58c6f25978283d442fa72a8f7bdb483fdd322715/docs/bounty01_revision_2.md

Apply-block results: https://github.com/Harrytutor/tau-testnet/blob/58c6f25978283d442fa72a8f7bdb483fdd322715/evidence/bounty01_rev2/apply_block.json

- **Own definitions, own timings.** Action, registers, wake, holding and fee reserve are defined in that text. The 10:29 design is credited only for a payment under a clause keeping its own registers. Builds on tau-lang `6ea436e8`: 78.7, 214.0, 1069.6 ms. Steps 9.5–27.4 ms, median 20.6.

- **Who pays.** A clock step debits 1 from the reserve to the proposer. The test saw that +1. The next due block, reserve 0, returned the pay balance to the origin and did not step. An arrival adds 1, paid by the sender. An execute adds 1, paid by the executor.

- **Recipients.** `o201` is `bv[384]`, whatever the clause writes. Rent writes a constant. Draws copy the execute's destination. No recipient list. The owner's o5 blocked a draw to the shop (pay stayed 200) and allowed a draw to Carol (pay 160). An o5 that blocks every key still let the deadline refund reach Alice (956). A guard that blocks kind 6 refused a replacement. A live holding refused one too.

- **The run, through the node.** Split, allowance and rent went through `apply_block`. Of 1000: Alice 796, shop 100, refund 100, reserve 3 to Bob, proposer 6. Supply 5100. Rent funded at 496; the short clock paid 0 and moved the wake a week; the deadline returned 496.

- **Admission, and no split.** Bytes ≤ 4096, ≤ 64 comparisons, depth ≤ 32, widths in {16, 24, 64, 384}, streams `i200`–`i222` and `o200`–`o206` only (not `i6`–`i11`, not `i26`). Wall-clock is not in the meter. Past `validation_ceiling` a block is not accepted now and is not invalid. Eight slow builds plus 16 max steps are 9.0 s.

- **Queue, in the sweep.** 17 holdings due: 16 stepped, 1 waited, the next block took it. 9 clause texts due: 8 stepped, 1 waited. FIFO by `(wake, id)`.

- **Routes.** A clause credit does not start the recipient's arrival rule. Nor does a retractable or an approval release.

- **Limits.** Two processes replaying the winner printed the same root, and a disk reload matched. `chain_state.reorg_to` on a stored block tree was not run. The fork's Actions API lists 0 runs, so there is no CI URL. The image pin is `6ea436e8`.
