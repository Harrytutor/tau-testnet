@andrei-idni Revision 2 runs inside `apply_block`. CI is green: https://github.com/Harrytutor/tau-testnet/actions/runs/46939707841

That run tested `4eaf159`:

https://github.com/Harrytutor/tau-testnet/blob/4eaf1597108ddebe9ca5a99047c57144b097f8a6/docs/bounty01_revision_2.md

https://github.com/Harrytutor/tau-testnet/blob/4eaf1597108ddebe9ca5a99047c57144b097f8a6/evidence/bounty01_rev2/reorg.json

- **Own definitions, own timings.** Action, registers, wake, holding and fee reserve are in that text. The 10:29 post is credited only for the holding idea. Builds on tau-lang `6ea436e8`: 78.7, 214.0, 1069.6 ms. Steps 9.5–27.4 ms, median 20.6.

- **Who pays.** A clock step debits 1 from the reserve to the proposer. The next due block, reserve 0, returned the pay balance to the origin and did not step. An arrival adds 1, paid by the sender. An execute adds 1, paid by the executor.

- **Recipients.** `o201` is `bv[384]`, whatever the clause writes. Rent writes a constant. Draws copy the execute's destination. No recipient list. The owner's o5 blocked a draw to the shop (pay stayed 200) and allowed a draw to Carol (pay 160). An o5 that blocks every key still let the deadline refund reach Alice (956). A guard that blocks kind 6 refused a replacement. A live holding refused one too.

- **The run, through the node.** Of 1000 through `apply_block`: Alice 796, shop 100, refund 100, reserve 3 to Bob, proposer 6. Supply 5100. Rent funded at 496; the short clock paid 0; the deadline returned 496.

- **Admission, and no split.** Bytes ≤ 4096, ≤ 64 comparisons, depth ≤ 32, widths in {16, 24, 64, 384}, streams `i200`–`i222` and `o200`–`o206` only (not `i6`–`i11`, not `i26`). Wall-clock is not in the meter. Past `validation_ceiling` a block is deferred, not invalidated. Eight slow builds plus 16 max steps are 9.0 s.

- **Queue, in the sweep.** 17 holdings due: 16 stepped, 1 waited, the next block took it. 9 clause texts due: 8 stepped, 1 waited. FIFO by `(wake, id)`.

- **Routes.** A clause credit does not start the recipient's arrival rule, nor does a retractable or approval release.

- **Reorg.** `chain_state.reorg_to` on a stored tree. Height 2 keeps holding `01b4d306e28f8864` (60). Height 3 pays 1000 and the deadline refunds 200. After reorg that holding is gone, Alice 996, Bob 4002, proposer 2, and root `68ea01b174ef510ae2cc0dc3f08449affd9393aad9f3f9f6c6573b3c3e56b962` matches a clean replay.

- **Limits.** The fork was not synced to a second machine over the network.
