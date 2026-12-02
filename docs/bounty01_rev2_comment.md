@andrei-idni Revision 2 runs inside `apply_block`. Two nodes synced the fork over libp2p. CI: https://github.com/Harrytutor/tau-testnet/actions/runs/46955807671

That run tested 7c831260d1f49b6e4a67b9e8c2a923b2e0c71c2f:

https://github.com/Harrytutor/tau-testnet/blob/7c831260d1f49b6e4a67b9e8c2a923b2e0c71c2f/docs/bounty01_revision_2.md

https://github.com/Harrytutor/tau-testnet/blob/7c831260d1f49b6e4a67b9e8c2a923b2e0c71c2f/evidence/bounty01_rev2/network_sync.json

- **Own definitions, own timings.** Action, registers, wake, holding and the fee reserve are in the clause. tau-lang `6ea436e8`: builds 78.7, 214.0, 1069.6 ms. Steps 9.5–27.4 ms, median 20.6.

- **Who pays.** A clock step debits 1 from the reserve to the proposer. Reserve 0 returns the balance to the origin and does not step. Arrival adds 1, paid by the sender. Execute adds 1, paid by the executor.

- **Recipients.** `o201` is `bv[384]`, whatever the clause writes. o5 blocked a shop draw (pay 200) and allowed Carol (pay 160). An o5 that blocks every key still refunded Alice (956). A kind-6 guard and a live holding each refused replacement.

- **Through the node.** Of 1000: Alice 796, shop 100, refund 100, reserve 3 to Bob, proposer 6. Supply 5100. Rent funded at 496; the short clock paid 0; the deadline returned 496.

- **Admission.** ≤ 4096 bytes, ≤ 64 comparisons, depth ≤ 32, widths in {16, 24, 64, 384}, streams `i200`–`i222` and `o200`–`o206` only. The meter is not a clock. Past `validation_ceiling` a block waits, it is not invalid. Eight slow builds plus 16 max steps are 9.0 s.

- **Queue.** 17 holdings due: 16 stepped, 1 waited. 9 clause texts: 8 stepped, 1 waited. FIFO by `(wake, id)`. A clause credit, a retractable release and an approval release are not arrivals.

- **Reorg.** `chain_state.reorg_to`. The height-2 holding `01b4d306e28f8864` (60) is gone after the height-3 branch. Alice 996, Bob 4002, proposer 2. Root `68ea01b174ef510ae2cc0dc3f08449affd9393aad9f3f9f6c6573b3c3e56b962` matches a clean replay.

- **Network.** Two processes, separate data dirs and ports, the node's libp2p. B joined from genesis at A's losing height-2 head (holding `2fc1168c97793f6d`, pay 60) and synced it. A then mined the 1000-payment fork and the deadline block. B reorged to A's height-3 head. Same book root `783bd2ac6840faa580824a1651b1d93e86b00d7ce88c8d3e38663f36ac7501b6` as A and as a clean replay. Losing holding gone on both. Owner 996, payer 3992, proposer 12. Header check is genesis `o6 = i10`.
