## Bounty 01, revision 2: one payment ABI

This text replaces the design of 27 Nov and Amendment 1 of 30 Nov. It is the only text to approve. No node code is added with it. The clauses below were built and stepped on tau-lang `6ea436e8d3113a7d90635b9d06113e5bc506176c`, the `TAU_LANG_REF` in IDNI main's `Dockerfile.standalone` on 2 Dec 2026, through `tau_native.TauInterface` (the interface `server.py` loads). Raw output: `evidence/bounty01_rev2/results.json`.

A payment action is four outputs of one clause: an amount, a destination the clause writes, an optional holding index, and a fee reserve. A holding is a pay balance, a fee reserve, two registers the node stores and does not interpret, and a wake. The wake is the block time at which the node asks that holding's clause again. The idea that a payment can land under a clause and keep its own registers comes from the design posted at 10:29 on 27 Nov. The layout, the fee, the destination stream and the queue below are this text's. The timings below were measured on this run, not taken from that design.

### ABI

Payment clauses are stepped on their own interpreter, one cached interpreter per clause text. User rules, o5 clauses, offers and custom inputs are screened from `i200`–`i222` and `o200`–`o206`. These indices are assigned here. They do not overlap `tau_defs.RESERVED_STREAMS` (`i0`–`i11`, so not the height, consensus timestamp, proposer, parent, proof or claims), not `i12`–`i16`, not the approval slots `i18`–`i25`, and not `i26`, where a transaction's own custom inputs start. Every width is 16, 24, 64 or 384. Nothing is wider than 384.

| Stream | Width | Fact |
|---|---|---|
| i200 | bv[16] | trigger: 1 arrival, 2 execute, 3 clock, 4 created |
| i201 | bv[24] | event amount (gross, or amount asked) |
| i202 | bv[384] | payer or executor |
| i203 | bv[384] | destination named on an execute, if any |
| i204 | bv[24] | pay balance at this step |
| i205 | bv[384] | owner |
| i206 | bv[384] | beneficiary |
| i207 | bv[384] | origin |
| i208 | bv[64] | time the holding was created |
| i209 | bv[64] | block timestamp |
| i210–i214 | bv[16] | UTC year, month, day, days in this month, days in the next |
| i215, i216 | bv[64] | unix of this month's day 1, and of the next month's day 1 |
| i217 | bv[24] | register r0 |
| i218 | bv[64] | register r2 |
| i219 | bv[24] | amount parameter |
| i220, i221 | bv[64] | time parameters |
| i222 | bv[384] | a key parameter the clause may copy or ignore |
| o200 | bv[24] | amount |
| o201 | bv[384] | destination, computed by the clause |
| o202 | bv[16] | under: 0 pay out, n hold under the owner's clause n |
| o203 | bv[24] | fee reserve to fund with this action |
| o204 | bv[24] | r0 after |
| o205 | bv[64] | r2 after |
| o206 | bv[64] | next wake; 0 = none |

`*`, `/` and `%` take a constant operand, so a percentage is a literal. `i2` is not the balance: it is the parent-block balance for the whole block (issue #20). `i5` is not the time here: existing clauses type it at more than one width, and that typing is process-global. `i204` and `i209` are the payment interpreter's own streams.

### Who pays

A clock step costs 1, taken from the holding's fee reserve before the clause runs, and credited to the block proposer, which is where `consensus/fees.py` credits a fee. If the reserve is below 1 the clause is not stepped, the pay balance and any leftover reserve return to the origin, and the holding is deleted. A clause that wakes itself every block spends 1 per block until the reserve is empty, and then it stops. It cannot make every node work each block at no cost, and it cannot delay other holdings once it is gone.

An arrival step runs only on an ordinary signed transfer. The sender pays the ordinary transfer fee plus 1, through the existing fee path. The clause does not run unless that fee is paid. An execute is paid by the executor, ordinary fee plus 1. The reserve is not charged for an execute. The created step is part of the event that funded the holding and has no fee of its own. It must write amount 0.

On this run the split of 1000 wrote amount 200, under clause 2, reserve 4. The allowance's clock refund was the one clock step, so the reserve went from 4 to 3. The harness then returned 3 to the origin and 1 to the proposer. Alice's free balance was 796, the draws were 100, the refund was 100. 796 + 100 + 100 + 3 + 1 = 1000.

### What a text costs to admit

The consensus meter is deterministic and is stored in the clause record. Every validator recomputes it. A block whose recorded meter does not match is invalid on every node.

- at most 4096 bytes
- at most 64 comparisons, counted by the same expression as `consensus/rule_offers.py` (a bare `=` counts)
- parenthesis depth at most 32
- widths only from {16, 24, 64, 384}
- only the streams in the table
- every output defined on every branch

A text that fails is rejected at admission and cannot be in a block. Admission and apply use one function, so they cannot disagree. Wall-clock time is not part of the meter. A slow validator therefore cannot make a block invalid that another node has accepted.

The measured builds, `TauInterface` construction only, were 78.7 ms (split, 572 bytes, 15 comparisons), 214.0 ms (rent, 1788 bytes, 43 comparisons) and 1069.6 ms (allowance, 2145 bytes, 53 comparisons, depth 8). Fourteen steps on those interpreters took 9.5 to 27.4 ms, median 20.6 ms. A block's budget below is 8 cold texts and 16 steps. Eight builds of the slowest clause plus sixteen steps at the measured maximum are 8 × 1069.6 ms + 16 × 27.4 ms = 9.0 s. Main's `validation_ceiling` defaults to 600 s (`config.py`). If a validator's own clock passes that ceiling while it is still building, the block is not accepted now and it is not invalid: the validator retries later. That is the existing behaviour in `test_a_block_that_outruns_the_validation_ceiling_is_left_for_a_later_retry` ("not accepted now, not invalid"). Because the validity rule is the meter and not the clock, the network does not split.

### Recipients

`o201` is whatever the clause writes: a literal, or a copy of an input. The node does not keep a recipient list and does not check the destination against one. The rent clause writes a constant pubkey. The allowance copies `i203`, the destination on the execute. The split copies the key parameter.

Every payment that leaves a holding or a free balance is screened by the owner's current o5 clause, with the real amount and the real destination, except a return to the origin or to the owner's own free balance. That is Amendment 1, kept. A freeze still cannot trap the coins, because they can go back to the origin or to the owner, and no other address is paid unless o5 allows it. In the trace, Carol's draws are o5-screened; the refund to Alice and the unused reserve to Bob are returns and are not. Replacing or removing a clause is a rule change, judged by the existing rule-change guard. A clause with a live holding cannot be replaced or removed until the holding is empty or has been returned.

### Queue

Per block, at most 16 steps and at most 8 distinct clause texts. The order is strict FIFO by `(due height, holding id)`. The block stops when the next holding would exceed either cap. It does not skip ahead to a later holding whose text is already built. A holding that is not served keeps its due height, so it is first in the next block. The cursor is the book.

The harness computed three queues (this is ordering, not an engine measurement; the output is in `results.json`):

- 24 holdings, 24 texts: 8 + 8 + 8, three blocks. The oldest id is in the first block.
- 40 holdings, one text: 16 + 16 + 8, three blocks.
- 40 holdings, 40 texts: 8 per block, five blocks.

Position `p` (counting from 0) waits at most `ceil((p+1)/8)` blocks when every text differs, and at most `ceil((p+1)/16)` blocks when they share a text. A later holding cannot pass an earlier one.

### Order, and where a chain stops

Inside a block: user transactions, then one arrival step for each ordinary signed transfer credited to an account whose clause has `on_arrival`, then clock steps. A credit written by a clause is not an arrival. A royalty the payer's clause pays arrives whole; the recipient's arrival clause does not see it. To take a share of that royalty, the payer's clause writes the share. A retractable release and an approval release are not arrivals either, so an arrival clause is not a hold on them. An ordinary signed transfer is. If the arrival outputs ask for more than the credit, the transfer is rejected. It does not stand.

One event is one step plus at most one created step. The created step writes amount 0 and cannot create a holding. Depth is 1.

There is no schedule field, no cap field and no recipient slot. A week is `(i209 - i208) / 604800` in the clause. A day-N monthly due, or the last day of a short month, is `i216 + (min(N, i214) - 1) * 86400`, using the civil inputs. The node does not know what a week or a rent is.

### The clauses that ran

Split, rent and allowance are `evidence/bounty01_rev2/rules/*.tau`, the bytes the engine built. Split pays `i201 / 5` under clause 2 on trigger 1 and nothing otherwise. On 1000 the engine wrote 200, under 2, reserve 4. On 101 it wrote 20. On a non-arrival it wrote 0.

Rent's created step sets the wake to time parameter 0. A clock step at or after time parameter 1 pays `i204` to the owner and sets the wake to 0. A clock step at or after the stored due, with the balance covering the amount parameter, pays that amount to the constant pubkey and adds 604800 to the due and the wake. A clock step at or after the due without the balance pays 0 and still adds 604800, so a missed point is not caught up. The engine did those four: wake `1796083200`, then 100 to the constant with wake `1796688000`, then 0 with wake `1797292800`, then 50 to the owner with wake 0.

Allowance's created step sets r0 and r2 to 0 and the wake to time parameter 1. A draw pays the asked amount to `i203` only for the beneficiary, only in `[open, deadline)`, and only when the asked amount fits the week's remainder. The same week adds into r0. A new week, `(i209 - i208) / 604800` different from r2, starts r0 over. At the deadline the clock pays `i204` to the owner. The engine wrote 0 before the open, 40 in week 0 with r0 = 40, 0 for a further 70 in that week, 60 in the next week with r0 = 60 and r2 = 1, 0 for a stranger, and 100 to the owner at the deadline with wake 0.

Each of the 14 steps was repeated on a newly built interpreter. The outputs matched.

The same clauses now also run inside `TauConsensusEngine.apply_block` (`consensus/payment_abi.py`, called from the transaction loop and the end-of-block sweep). `tests/test_payment_abi_apply.py` on this engine:

- Split of 1000, allowance 100 a week: Alice keeps 796, the shop receives 100, the refund is 100, 3 of the reserve returns to Bob, the proposer receives 6 (1 arrival + 4 executes + 1 clock). Supply stays 5100.
- Rent funded with 500: the holding is 496 plus a reserve of 4. The due clock with an amount parameter of 500 pays nothing and moves the wake forward a week. The deadline clock returns 496 to Alice.
- o5 that blocks the shop key: a draw to the shop leaves the holding at 200. A draw to Carol pays 40. An o5 that blocks every key still lets the deadline refund reach Alice (956). A rule-change guard that blocks kind 6 refuses a replacement. A live holding refuses a replacement with no guard.
- A reserve of 1 pays the proposer 1 on the due block and the next due block returns the pay balance to the origin.
- 17 holdings due in one block: 16 are stepped, 1 waits, the next block steps it. 9 clause texts due in one block: 8 are stepped, 1 waits.
- Two processes replay the winning history and print the same `payment_abi` root. The losing fork's root differs. Reloading that root from `payment_abi_v1` on disk reproduces it.

`chain_state.reorg_to` was run on a stored tree. A shared install block forks into a height-2 branch (Bob pays 300; holding `01b4d306e28f8864` keeps 60) and a height-3 branch (Bob pays 1000, then the deadline clock refunds the 200 that was held). After `reorg_to` the height-3 head, that losing holding is gone, Alice has 996, Bob 4002, the proposer 2, and the book root is `68ea01b174ef510ae2cc0dc3f08449affd9393aad9f3f9f6c6573b3c3e56b962`, the same root a clean replay of the winning blocks produces. Recorded in `evidence/bounty01_rev2/reorg.json`. The book is also committed on the canonical-state path, which is what a restart loads.

The same fork was then produced by one node and pulled by another over the node's libp2p stack. Two processes, two data directories, two ports. Node A mined the install and the 300-payment head (holding `2fc1168c97793f6d`, pay 60). Node B started from genesis only after that head existed, handshook, and synced it. A then mined the competing 1000-payment block and the deadline block, and announced the new tip. Header sync walks the serving node's canonical chain from the first locator hash that is actually on that chain, so a peer sitting on the losing fork is not handed a descendant it cannot connect. B reorged to A's height-3 head. Both finished on head `fbde98c6475d3004b97cf2d21e39dfcc2f054c285314489d7912a5415456bd2a` with book root `783bd2ac6840faa580824a1651b1d93e86b00d7ce88c8d3e38663f36ac7501b6`, the same root a clean replay of the winning chain produced. The losing holding was gone on both. Owner 996, payer 3992, proposer 12. Blocks carry a real BLS proof, and the header check is the genesis rule `o6 = i10` on the live interpreter. Recorded in `evidence/bounty01_rev2/network_sync.json`. CI on this branch is green: https://github.com/Harrytutor/tau-testnet/actions/runs/46939707841

The composition is those outputs joined by the harness. Bob pays Alice 1000. The split holds 200 for Carol's allowance and reserves 4; Alice keeps 796. A draw before 1 Dec 2026 (`1796083200`) writes 0. Week 0 pays 40 and refuses 70. The next week pays 60. On 1 Jan 2027 (`1798761600`) the clock, fee 1 from the reserve, pays the remaining 100 to Alice. Alice signed nothing after install. 796 + 40 + 60 + 100 + 3 back to Bob + 1 to the proposer = 1000.

### Memory

The book is canonical little-endian bytes. Its blake3 is `payments_root` inside `consensus_meta_hash` once the book is non-empty. Clauses, sorted by `(owner, index)`: owner, index, flags, `until`, the parameters, the key parameter, the text. Holdings, sorted by id: id = the first 8 bytes of blake3(parent root, event id, action index), clause, pay balance, fee reserve, r0, r2, wake, created, last nonce, beneficiary, origin, owner. The node does not interpret r0 or r2.

The book is committed in the block's DB transaction. Restart loads the tip bytes and checks the root. On a miss it loads the latest checkpoint (a full book every 256 blocks) whose root matches that block, then replays later blocks with the live function. A reorg drops the book past the ancestor and replays the winning branch. There is no merge. An execute carries `event_nonce`, admitted only when it equals `last_nonce + 1`, advanced only when the step commits. A clock step's identity is its wake: a committed step writes wake 0 or wake greater than the block time.

### Limits

- 8 clauses per account, 1 arrival clause, text ≤ 4096 bytes, 64 comparisons, depth 32, widths ≤ 384
- 1 action per step, creation depth 1
- clock fee 1 from the reserve; arrival and execute add 1 to the ordinary fee, paid by the sender or the executor
- 16 steps and 8 distinct texts per block, FIFO by `(due height, id)`, no skipping
- a rule-written credit, a retractable release and an approval release are not arrivals
- `until` at install is at most 4 years; at `until` a holding that remains returns to origin, fee-free, after its own refund wake has had its blocks
- one cold allowance build measured 1069.6 ms; a full block of 8 such builds and 16 steps is 9.0 s at the measured maximum

### What leaves #145, after approval

Delete `consensus/payments.py`, `consensus/periods.py`, the per-feature transaction types and the feature RPC. Add the reserved band, this book, the four triggers, the meter, the fee reserve and the queue. #145 is not merged as it stands.

Stages: (1) the book, the ABI, account-instance triggers, persistence and replay; (2) holdings and the composition through block apply; (3) `getpayments` and a two-node reorg. Stage 2 is unfinished until it lands. A change to the map, the meter or the book encoding comes back here first.
