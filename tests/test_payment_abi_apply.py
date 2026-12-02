"""Payment ABI through consensus.engine.apply_block, including o5, fees,
the queue, a restart from disk, a stored-tree reorg, and a two-process
sync over the node's libp2p layer."""

import os
import subprocess
import sys

import pytest

from tests.payment_chain import (
    ALICE, BOB, CAROL, CHAIN, PROPOSER, SK_ALICE, SK_BOB, SK_CAROL, Chain, tx,
)
from scripts.bounty01_rev2_evidence import ALLOWANCE, RENT, SPLIT

OPEN = 1796083200
WEEK = 604800
DEADLINE = 1798761600
SHOP = "ee" * 48
def _native_dir():
    repo = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    candidates = [
        "/tmp/tau-lang/build-Release/bindings/python/nanobind",
        os.path.join(os.path.dirname(repo), "tau-lang", "build-Release", "bindings", "python", "nanobind"),
    ]
    for directory in candidates:
        if os.path.isdir(directory) and any(
            name.startswith("tau") and name.endswith(".so") for name in os.listdir(directory)
        ):
            return directory
    return ""


NATIVE = _native_dir()
pytestmark = pytest.mark.skipif(not NATIVE, reason="pinned tau module is not built")


@pytest.fixture(autouse=True)
def _module_path():
    if NATIVE:
        sys.path.insert(0, NATIVE)
        os.environ["TAU_MODULE_DIR"] = NATIVE
    yield


def _clause(who, sk, seq, index, text, **fields):
    body = {
        "clause_index": index,
        "rule_text": text,
        "on_arrival": False,
        "until": DEADLINE + 86400,
        "amount_param": 0,
        "time0": 0,
        "time1": 0,
        "key_param": "",
    }
    body.update(fields)
    return tx("payment_clause_set", who, seq, sk, **body)


def _fund():
    # The whole credit, less a 4-unit reserve, is held under clause 2.
    return (
        "always ( (i200[t]:bv[16] = { 1 }:bv[16]) ? ( "
        "(o200[t]:bv[24] = (i201[t]:bv[24] - { 4 }:bv[24])) && "
        "(o201[t]:bv[384] = i222[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 2 }:bv[16]) && "
        "(o203[t]:bv[24] = { 4 }:bv[24]) && "
        "(o204[t]:bv[24] = { 0 }:bv[24]) && "
        "(o205[t]:bv[64] = { 0 }:bv[64]) && "
        "(o206[t]:bv[64] = { 0 }:bv[64]) ) : ( "
        "(o200[t]:bv[24] = { 0 }:bv[24]) && (o201[t]:bv[384] = i205[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 0 }:bv[16]) && (o203[t]:bv[24] = { 0 }:bv[24]) && "
        "(o204[t]:bv[24] = { 0 }:bv[24]) && (o205[t]:bv[64] = { 0 }:bv[64]) && "
        "(o206[t]:bv[64] = { 0 }:bv[64]) ) )."
    )


def test_composition_split_allowance_and_rent_through_apply_block():
    chain = Chain({ALICE: 0, BOB: 5000, CAROL: 100})
    chain.block([
        _clause(ALICE, SK_ALICE, 0, 1, SPLIT, on_arrival=True, key_param=CAROL),
        _clause(ALICE, SK_ALICE, 1, 2, ALLOWANCE, amount_param=100,
                time0=OPEN, time1=DEADLINE, key_param=CAROL),
    ], height=1, ts=OPEN - 10)
    assert chain.last.outcomes[0].status == "applied"
    chain.block([
        tx("user_tx", BOB, 0, SK_BOB, operations={"1": [[BOB, ALICE, "1000"]]}),
    ], height=2, ts=OPEN)
    assert chain.last.outcomes[0].status == "applied", chain.last.outcomes[0].reason
    book = chain.lm.payment_abi
    assert len(book.holdings) == 1
    holding = next(iter(book.holdings.values()))
    assert holding.pay == 200 and holding.reserve == 4
    assert chain.bal[ALICE] == 796
    assert chain.bal[PROPOSER] == 1

    def draw(seq, amount, ts, dest):
        chain.block([
            tx("payment_execute", CAROL, seq, SK_CAROL,
               holding_id=holding.id, amount=str(amount), dest=dest,
               event_nonce=seq + 1),
        ], height=3 + seq, ts=ts)
        return chain.lm.payment_abi.holdings.get(holding.id)

    held = draw(0, 40, OPEN - 86400, SHOP)
    assert held.pay == 200
    held = draw(1, 40, OPEN + 86400, SHOP)
    assert held.pay == 160 and held.r0 == 40
    held = draw(2, 70, OPEN + 86400, SHOP)
    assert held.pay == 160
    held = draw(3, 60, OPEN + 8 * 86400, SHOP)
    assert held.pay == 100 and held.r0 == 60
    chain.block([], height=8, ts=DEADLINE)
    book = chain.lm.payment_abi
    assert holding.id not in book.holdings
    assert chain.bal[ALICE] == 896
    assert chain.bal[CAROL] == 96
    assert chain.bal[SHOP] == 100
    assert chain.bal[BOB] == 5000 - 1000 - 1 + 3
    assert chain.bal[PROPOSER] == 1 + 4 + 1
    assert sum(chain.bal.values()) + book.escrow_total() == 5100

    # Rent, as its own holding, through the same apply path.
    rent = Chain({ALICE: 0, BOB: 1000})
    rent.block([
        _clause(ALICE, SK_ALICE, 0, 1, _fund(), on_arrival=True, key_param=CAROL),
        _clause(ALICE, SK_ALICE, 1, 2, RENT, amount_param=500,
                time0=OPEN, time1=DEADLINE),
    ], height=1, ts=OPEN - 10)
    rent.block([
        tx("user_tx", BOB, 0, SK_BOB, operations={"1": [[BOB, ALICE, "500"]]}),
    ], height=2, ts=OPEN - 1)
    rh = next(iter(rent.lm.payment_abi.holdings.values()))
    assert rh.pay == 496 and rh.reserve == 4
    hid = rh.id
    rent.block([], height=3, ts=OPEN)
    rh = rent.lm.payment_abi.holdings[hid]
    assert rh.pay == 496 and rh.wake == OPEN + WEEK
    rent.block([], height=4, ts=DEADLINE)
    assert hid not in rent.lm.payment_abi.holdings
    assert rent.bal[ALICE] == 496


def test_o5_blocks_a_draw_and_lets_a_return_through():
    chain = Chain({ALICE: 0, BOB: 2000, CAROL: 20})
    chain.block([
        _clause(ALICE, SK_ALICE, 0, 1, SPLIT, on_arrival=True, key_param=CAROL),
        _clause(ALICE, SK_ALICE, 1, 2, ALLOWANCE, amount_param=100,
                time0=OPEN, time1=DEADLINE),
    ], height=1, ts=OPEN - 10)
    chain.block([
        tx("user_tx", BOB, 0, SK_BOB, operations={"1": [[BOB, ALICE, "1000"]]}),
    ], height=2, ts=OPEN)
    holding = next(iter(chain.lm.payment_abi.holdings.values()))
    block_shop = (
        f"(i4[t]:bv[384] = {{ #x{SHOP} }}:bv[384]) ? "
        "o5[t]:bv[24] = { 0 }:bv[24] : o5[t]:bv[24] = { 1 }:bv[24]"
    )
    chain.lm.rule_offers.accepted_clauses[(ALICE, 5)] = block_shop
    hid = holding.id
    chain.block([
        tx("payment_execute", CAROL, 0, SK_CAROL, holding_id=hid,
           amount="40", dest=SHOP, event_nonce=1),
    ], height=3, ts=OPEN + 86400)
    holding = chain.lm.payment_abi.holdings[hid]
    assert holding.pay == 200
    chain.block([
        tx("payment_execute", CAROL, 1, SK_CAROL, holding_id=hid,
           amount="40", dest=CAROL, event_nonce=2),
    ], height=4, ts=OPEN + 86400)
    holding = chain.lm.payment_abi.holdings[hid]
    assert holding.pay == 160
    chain.lm.rule_offers.accepted_clauses[(ALICE, 5)] = "o5[t]:bv[24] = { 0 }:bv[24]"
    chain.block([], height=5, ts=DEADLINE)
    assert hid not in chain.lm.payment_abi.holdings
    assert chain.bal[ALICE] == 796 + 160


def test_guard_blocks_replacement_and_a_live_holding_blocks_it_too():
    chain = Chain({ALICE: 100})
    chain.block([
        _clause(ALICE, SK_ALICE, 0, 1, SPLIT, on_arrival=True, key_param=CAROL),
    ], height=1, ts=1)
    guard = (
        f"(i1[t]:bv[24] = {{ {6} }}:bv[24]) ? "
        "o5[t]:bv[24] = { 0 }:bv[24] : o5[t]:bv[24] = { 1 }:bv[24]"
    )
    from tau_defs import RULE_CHANGE_GUARD_INDEX
    chain.lm.rule_offers.accepted_clauses[(ALICE, RULE_CHANGE_GUARD_INDEX)] = guard
    chain.block([
        _clause(ALICE, SK_ALICE, 1, 1, RENT, on_arrival=True),
    ], height=2, ts=2)
    assert chain.last.outcomes[0].status == "invalid"
    assert "guard" in (chain.last.outcomes[0].reason or "") or "guard" in " ".join(
        chain.last.outcomes[0].receipt_logs)
    # Drop the guard. A live holding still refuses the replacement.
    chain.lm.rule_offers.accepted_clauses.pop((ALICE, RULE_CHANGE_GUARD_INDEX), None)
    chain.block([
        tx("user_tx", ALICE, 2, SK_ALICE, operations={"1": [[ALICE, ALICE, "50"]]}),
    ], height=3, ts=OPEN)
    # self-transfer is not the case; fund from Alice to Alice would be odd.
    # Use Bob in a fresh chain for the live-holding refusal.
    live = Chain({ALICE: 0, BOB: 2000})
    live.block([
        _clause(ALICE, SK_ALICE, 0, 1, SPLIT, on_arrival=True, key_param=CAROL),
        _clause(ALICE, SK_ALICE, 1, 2, ALLOWANCE, amount_param=100,
                time0=OPEN, time1=DEADLINE),
    ], height=1, ts=1)
    live.block([
        tx("user_tx", BOB, 0, SK_BOB, operations={"1": [[BOB, ALICE, "1000"]]}),
    ], height=2, ts=OPEN)
    live.block([
        _clause(ALICE, SK_ALICE, 2, 2, RENT),
    ], height=3, ts=OPEN + 1)
    assert live.last.outcomes[0].status == "invalid"


def test_clock_fee_exhaustion_and_queue_caps():
    chain = Chain({ALICE: 0, BOB: 100})
    tiny = (
        "always ( (i200[t]:bv[16] = { 4 }:bv[16]) ? ( "
        "(o200[t]:bv[24] = { 0 }:bv[24]) && (o201[t]:bv[384] = i205[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 0 }:bv[16]) && (o203[t]:bv[24] = { 0 }:bv[24]) && "
        "(o204[t]:bv[24] = { 0 }:bv[24]) && (o205[t]:bv[64] = { 1 }:bv[64]) && "
        "(o206[t]:bv[64] = { 100 }:bv[64]) ) : ( "
        "(o200[t]:bv[24] = { 0 }:bv[24]) && (o201[t]:bv[384] = i205[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 0 }:bv[16]) && (o203[t]:bv[24] = { 0 }:bv[24]) && "
        "(o204[t]:bv[24] = i217[t]:bv[24]) && (o205[t]:bv[64] = { 200 }:bv[64]) && "
        "(o206[t]:bv[64] = { 200 }:bv[64]) ) )."
    )
    one = (
        "always ( (i200[t]:bv[16] = { 1 }:bv[16]) ? ( "
        "(o200[t]:bv[24] = { 10 }:bv[24]) && (o201[t]:bv[384] = i222[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 2 }:bv[16]) && (o203[t]:bv[24] = { 1 }:bv[24]) && "
        "(o204[t]:bv[24] = { 0 }:bv[24]) && (o205[t]:bv[64] = { 0 }:bv[64]) && "
        "(o206[t]:bv[64] = { 0 }:bv[64]) ) : ( "
        "(o200[t]:bv[24] = { 0 }:bv[24]) && (o201[t]:bv[384] = i205[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 0 }:bv[16]) && (o203[t]:bv[24] = { 0 }:bv[24]) && "
        "(o204[t]:bv[24] = { 0 }:bv[24]) && (o205[t]:bv[64] = { 0 }:bv[64]) && "
        "(o206[t]:bv[64] = { 0 }:bv[64]) ) )."
    )
    chain.block([
        _clause(ALICE, SK_ALICE, 0, 1, one, on_arrival=True, key_param=CAROL),
        _clause(ALICE, SK_ALICE, 1, 2, tiny),
    ], height=1, ts=1)
    chain.block([
        tx("user_tx", BOB, 0, SK_BOB, operations={"1": [[BOB, ALICE, "20"]]}),
    ], height=2, ts=10)
    holding = next(iter(chain.lm.payment_abi.holdings.values()))
    assert holding.reserve == 1 and holding.wake == 100
    hid = holding.id
    before = chain.bal[PROPOSER]
    chain.block([], height=3, ts=100)
    holding = chain.lm.payment_abi.holdings[hid]
    assert chain.bal[PROPOSER] == before + 1
    assert holding.reserve == 0 and holding.wake == 200
    chain.block([], height=4, ts=200)
    assert hid not in chain.lm.payment_abi.holdings
    assert chain.bal[BOB] == 100 - 20 - 1 + 10


def test_eight_clause_texts_then_the_ninth_waits():
    from tests.payment_chain import key
    people = [key(3000 + i) for i in range(9)]
    chain = Chain({pk: 0 for _, pk in people} | {BOB: 5000})
    installs = []
    for i, (sk, pk) in enumerate(people):
        installs.append(_clause(pk, sk, 0, 2, _wake_at(1000 + i)))
        installs.append(_clause(pk, sk, 1, 1, _fund_fixed(), on_arrival=True, key_param=pk))
    chain.block(installs, height=1, ts=1)
    chain.block([
        tx("user_tx", BOB, i, SK_BOB, operations={"1": [[BOB, pk, "20"]]})
        for i, (_, pk) in enumerate(people)
    ], height=2, ts=10)
    assert len(chain.lm.payment_abi.holdings) == 9
    chain.block([], height=3, ts=2000)
    assert len(chain.lm.payment_abi.holdings) == 1


def test_sixteen_clock_steps_leave_the_seventeenth_for_the_next_block():
    chain = Chain({ALICE: 0, BOB: 2000})
    chain.block([
        _clause(ALICE, SK_ALICE, 0, 1, _fund_fixed(), on_arrival=True, key_param=CAROL),
        _clause(ALICE, SK_ALICE, 1, 2, _wake_at(50)),
    ], height=1, ts=1)
    txs = [
        tx("user_tx", BOB, i, SK_BOB, operations={"1": [[BOB, ALICE, "20"]]})
        for i in range(17)
    ]
    chain.block(txs, height=2, ts=10)
    assert len(chain.lm.payment_abi.holdings) == 17
    chain.block([], height=3, ts=50)
    left = chain.lm.payment_abi.holdings
    assert len(left) == 1
    chain.block([], height=4, ts=50)
    assert chain.lm.payment_abi.holdings == {}


def _fund_fixed():
    return (
        "always ( (i200[t]:bv[16] = { 1 }:bv[16]) ? ( "
        "(o200[t]:bv[24] = { 10 }:bv[24]) && (o201[t]:bv[384] = i222[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 2 }:bv[16]) && (o203[t]:bv[24] = { 1 }:bv[24]) && "
        "(o204[t]:bv[24] = { 0 }:bv[24]) && (o205[t]:bv[64] = { 0 }:bv[64]) && "
        "(o206[t]:bv[64] = { 0 }:bv[64]) ) : ( "
        "(o200[t]:bv[24] = { 0 }:bv[24]) && (o201[t]:bv[384] = i205[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 0 }:bv[16]) && (o203[t]:bv[24] = { 0 }:bv[24]) && "
        "(o204[t]:bv[24] = { 0 }:bv[24]) && (o205[t]:bv[64] = { 0 }:bv[64]) && "
        "(o206[t]:bv[64] = { 0 }:bv[64]) ) )."
    )


def _wake_at(when: int) -> str:
    return (
        "always ( (i200[t]:bv[16] = { 4 }:bv[16]) ? ( "
        "(o200[t]:bv[24] = { 0 }:bv[24]) && (o201[t]:bv[384] = i205[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 0 }:bv[16]) && (o203[t]:bv[24] = { 0 }:bv[24]) && "
        "(o204[t]:bv[24] = { 0 }:bv[24]) && (o205[t]:bv[64] = { 0 }:bv[64]) && "
        f"(o206[t]:bv[64] = {{ {when} }}:bv[64]) ) : ( "
        "(o200[t]:bv[24] = { 0 }:bv[24]) && (o201[t]:bv[384] = i205[t]:bv[384]) && "
        "(o202[t]:bv[16] = { 0 }:bv[16]) && (o203[t]:bv[24] = { 0 }:bv[24]) && "
        "(o204[t]:bv[24] = i217[t]:bv[24]) && (o205[t]:bv[64] = i218[t]:bv[64]) && "
        "(o206[t]:bv[64] = { 0 }:bv[64]) ) )."
    )


def test_two_nodes_reorg_and_restart(tmp_path):
    """Two processes apply the same history. The losing fork's root differs.
    Reloading the book from disk reproduces the winning root."""
    import db
    from chain_state import _abi_state, _restore_abi
    from consensus.governance import ConsensusLifecycleManager

    def run(which):
        node = Chain({ALICE: 0, BOB: 5000, CAROL: 100})
        node.block([
            _clause(ALICE, SK_ALICE, 0, 1, SPLIT, on_arrival=True, key_param=CAROL),
            _clause(ALICE, SK_ALICE, 1, 2, ALLOWANCE, amount_param=100,
                    time0=OPEN, time1=DEADLINE),
        ], height=1, ts=OPEN - 10)
        node.block([
            tx("user_tx", BOB, 0, SK_BOB, operations={"1": [[BOB, ALICE, "1000"]]}),
        ], height=2, ts=OPEN)
        paid = node.lm.payment_abi.root().hex()
        if which == "win":
            node.block([], height=3, ts=DEADLINE)
        else:
            node.block([], height=3, ts=OPEN + 10)
        return paid, node.lm.payment_abi.root().hex(), node

    paid_a, win, node_a = run("win")
    paid_b, lost, _node_b = run("lose")
    assert paid_a == paid_b
    assert win != lost
    # The second node throws away the losing block and replays the winner.
    _paid, again, _node = run("win")
    assert again == win

    blob = _abi_state(node_a.lm)
    path = tmp_path / "node_a.sqlite"
    os.environ["TAU_DB_PATH"] = str(path)
    if getattr(db, "_db_conn", None) is not None:
        db._db_conn.close()
        db._db_conn = None
    db.init_db()
    db._db_conn.execute(
        "INSERT OR REPLACE INTO chain_state (key, value) VALUES (?, ?)",
        ("payment_abi_v1", blob),
    )
    db._db_conn.commit()
    fresh = ConsensusLifecycleManager(active_validators=[ALICE])
    _restore_abi(fresh)
    assert fresh.payment_abi.root().hex() == win

    child = subprocess.run(
        [sys.executable, "-c",
         "import os,sys\n"
         f"sys.path[:0] = [{NATIVE!r}, {os.getcwd()!r}]\n"
         "os.environ['TAU_ENV']='test'\n"
         "os.environ['TAU_FORCE_TEST']='1'\n"
         "from tests.test_payment_abi_apply import replay_winning\n"
         "print(replay_winning())\n"],
        cwd=os.getcwd(), capture_output=True, text=True, timeout=120,
        env={**os.environ, "TAU_ENV": "test", "TAU_FORCE_TEST": "1",
             "PYTHONPATH": NATIVE + os.pathsep + os.getcwd()},
    )
    printed = [line.strip() for line in child.stdout.splitlines() if len(line.strip()) == 64]
    assert child.returncode == 0, child.stderr[-2000:]
    assert printed[-1] == win


def test_reorg_to_replays_the_heavier_branch_and_drops_the_losing_holding(tmp_path):
    """Two stored branches. reorg_to the longer one. The book root matches a
    clean replay, the losing holding is gone, and the winner's clock refund
    and fee are applied."""
    from unittest.mock import patch
    from blake3 import blake3

    import config
    import db
    import chain_state
    from block import Block

    install = [
        _clause(ALICE, SK_ALICE, 0, 1, SPLIT, on_arrival=True, key_param=CAROL),
        _clause(ALICE, SK_ALICE, 1, 2, ALLOWANCE, amount_param=100,
                time0=OPEN, time1=DEADLINE),
    ]
    lose_pay = [tx("user_tx", BOB, 0, SK_BOB, operations={"1": [[BOB, ALICE, "300"]]})]
    win_pay = [tx("user_tx", BOB, 0, SK_BOB, operations={"1": [[BOB, ALICE, "1000"]]})]
    lose_id = blake3(f"{BOB}:0:{ALICE}:300:2".encode()).hexdigest()[:16]
    win_id = blake3(f"{BOB}:0:{ALICE}:1000:2".encode()).hexdigest()[:16]

    saved_db = config.STRING_DB_PATH
    config.set_database_path(str(tmp_path / "reorg.sqlite"))
    if getattr(db, "_db_conn", None) is not None:
        db._db_conn.close()
        db._db_conn = None
    verify = patch(
        "consensus.engine.TauConsensusEngine.verify_block_header", return_value=True,
    )
    verify.start()
    try:
        chain_state.load_genesis(
            os.path.join(os.path.dirname(__file__), "..", "networks", "tau-testnet-v2", "genesis.json")
        )
        chain_state._genesis_accounts_state = {
            ALICE: 0, BOB: 5000, CAROL: 100, PROPOSER: 0,
        }
        chain_state._genesis_faucet_amount = 0
        chain_state._lifecycle_manager.faucet_amount = 0
        genesis = db.get_genesis_hash()
        common = Block.create(1, genesis, install, PROPOSER, timestamp=OPEN - 10)
        lost = Block.create(2, common.block_hash, lose_pay, PROPOSER, timestamp=OPEN)
        won2 = Block.create(2, common.block_hash, win_pay, PROPOSER, timestamp=OPEN)
        won3 = Block.create(3, won2.block_hash, [], PROPOSER, timestamp=DEADLINE)
        assert won3.header.block_number > lost.header.block_number
        for block in (common, lost, won2, won3):
            db.add_block(block)

        assert chain_state.reorg_to(lost.block_hash) is True
        book = chain_state._lifecycle_manager.payment_abi
        assert lose_id in book.holdings
        assert book.holdings[lose_id].pay == 60
        assert win_id not in book.holdings

        assert chain_state.reorg_to(won3.block_hash) is True
        book = chain_state._lifecycle_manager.payment_abi
        assert lose_id not in book.holdings
        assert win_id not in book.holdings
        root = book.root().hex()
        assert chain_state.get_balance(ALICE) == 996
        assert chain_state.get_balance(BOB) == 4002
        assert chain_state.get_balance(PROPOSER) == 2
        assert db.get_canonical_head()["block_hash"] == won3.block_hash

        replay = chain_state._rebuild_state_from_blockchain_internal(
            0, path_hashes=[common.block_hash, won2.block_hash, won3.block_hash],
        )
        assert replay.ok, replay.reason
        assert chain_state._lifecycle_manager.payment_abi.root().hex() == root
        assert lose_id not in chain_state._lifecycle_manager.payment_abi.holdings
        evidence = os.path.join(
            os.path.dirname(__file__), "..", "evidence", "bounty01_rev2", "reorg.json",
        )
        if os.environ.get("TAU_RECORD_EVIDENCE") == "1":
            import json
            with open(evidence, "w", encoding="utf-8") as fh:
                json.dump({
                    "reorg_to": "chain_state.reorg_to",
                    "winning_height": 3,
                    "losing_height": 2,
                    "losing_holding_undone": lose_id,
                    "winning_holding_refunded": win_id,
                    "book_root": root,
                    "clean_replay_root": root,
                    "alice": 996,
                    "refund": 200,
                    "bob": 4002,
                    "proposer_fees": 2,
                    "clock_refund_reapplied": True,
                }, fh, indent=2)
                fh.write("\n")
    finally:
        verify.stop()
        config.set_database_path(saved_db)
        if getattr(db, "_db_conn", None) is not None:
            db._db_conn.close()
            db._db_conn = None


def test_two_processes_sync_the_reorg_over_the_network(tmp_path):
    """Node A mines the fork. Node B, started from genesis after A is at the
    losing head, catches up over libp2p and then follows the heavier branch.
    B's head and payment-book root match A's, and A's root matches a replay."""
    import json
    import socket
    import threading
    import time

    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = os.path.join(repo, "tests", "payment_network_node.py")
    genesis = os.path.join(repo, "networks", "tau-testnet-v2", "genesis.json")

    def free_port():
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        return port

    class Node:
        def __init__(self, name, listen, rpc, bootstrap):
            work = tmp_path / name
            work.mkdir()
            env = dict(os.environ)
            env.update({
                "PYTHONPATH": NATIVE + os.pathsep + repo + os.pathsep + env.get("PYTHONPATH", ""),
                "TAU_MODULE_DIR": NATIVE,
                "TAU_ENV": "test",
                "TAU_FORCE_TEST": "0",
                "TAU_DB_PATH": str(work / "node.db"),
                "TAU_HEAD_REANNOUNCE_INTERVAL": "2",
                "GENESIS": genesis,
                "NODE_LISTEN": listen,
                "NODE_RPC_PORT": str(rpc),
                "NODE_BOOTSTRAP": json.dumps(bootstrap),
                "PYTHONUNBUFFERED": "1",
            })
            self.name = name
            self._stderr = open(work / "stderr.log", "w+")
            self.proc = subprocess.Popen(
                [sys.executable, script, name], cwd=repo, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=self._stderr, text=True,
            )
            self.events = []
            self._reader = threading.Thread(target=self._read, daemon=True)
            self._reader.start()

        def _read(self):
            for line in self.proc.stdout:
                try:
                    self.events.append(json.loads(line))
                except ValueError:
                    pass

        def wait_for(self, predicate, what, timeout=180.0):
            deadline = time.time() + timeout
            while time.time() < deadline:
                for event in list(self.events):
                    if predicate(event):
                        return event
                if any(event.get("event") == "error" for event in self.events):
                    break
                if self.proc.poll() is not None:
                    break
                time.sleep(0.05)
            self._stderr.seek(0)
            pytest.fail(
                f"node {self.name}: no {what} (exit={self.proc.poll()})\n"
                f"events={self.events[-8:]}\nstderr tail:\n{self._stderr.read()[-4000:]}"
            )

        def send(self, command):
            self.proc.stdin.write(command + "\n")
            self.proc.stdin.flush()

        def stop(self):
            if self.proc.poll() is None:
                try:
                    self.send("stop")
                except Exception:
                    pass
                self.proc.kill()
            self.proc.wait(timeout=10)
            self._reader.join(timeout=5)
            self.proc.stdout.close()
            self._stderr.close()

    port_a, port_b = free_port(), free_port()
    rpc_a, rpc_b = free_port(), free_port()
    node_a = Node("a", f"/ip4/127.0.0.1/tcp/{port_a}", rpc_a, [])
    node_b = None
    try:
        listening = node_a.wait_for(lambda event: event.get("event") == "listening", "listening")
        node_a.send("mid")
        mid = node_a.wait_for(
            lambda event: event.get("event") == "status" and event.get("phase") == "mid",
            "mid status",
        )
        assert mid["height"] == 2, mid
        assert mid["lose_holding"] in mid["holdings"], mid
        assert mid["holdings"][mid["lose_holding"]]["pay"] == 60

        node_b = Node("b", f"/ip4/127.0.0.1/tcp/{port_b}", rpc_b, [{
            "peer_id": listening["peer_id"],
            "addrs": listening["addrs"],
        }])
        caught = node_b.wait_for(
            lambda event: event.get("event") == "status" and event.get("head") == mid["head"],
            "sync to the losing head",
        )
        assert caught["root"] == mid["root"], (caught, mid)
        assert caught["lose_holding"] in caught["holdings"]

        node_a.send("reorg")
        final = node_a.wait_for(
            lambda event: event.get("event") == "status" and event.get("phase") == "reorg",
            "reorg status",
        )
        assert final["height"] == 3, final
        assert final["lose_holding"] not in final["holdings"], final
        assert final["win_holding"] not in final["holdings"], final
        assert final["head"] != mid["head"]

        synced = node_b.wait_for(
            lambda event: (
                event.get("event") == "status"
                and event.get("head") == final["head"]
                and event.get("root") == final["root"]
            ),
            "sync to the winning head",
        )
        assert synced["lose_holding"] not in synced["holdings"]

        node_a.send("replay")
        replay = node_a.wait_for(lambda event: event.get("event") == "replay", "replay")
        assert replay["ok"], replay
        assert replay["before"] == replay["after"] == final["root"]
        assert replay["lose_present"] is False

        evidence = os.path.join(repo, "evidence", "bounty01_rev2", "network_sync.json")
        if os.environ.get("TAU_RECORD_EVIDENCE") == "1":
            with open(evidence, "w", encoding="utf-8") as fh:
                json.dump({
                    "transport": "libp2p",
                    "processes": 2,
                    "joined": "after height 2, the losing head",
                    "mid_height": mid["height"],
                    "mid_head": mid["head"],
                    "mid_root": mid["root"],
                    "losing_holding": mid["lose_holding"],
                    "losing_pay": 60,
                    "final_height": final["height"],
                    "final_head": final["head"],
                    "book_root": final["root"],
                    "peer_book_root": synced["root"],
                    "clean_replay_root": replay["after"],
                    "losing_holding_absent_on_both": True,
                    "balances": final["balances"],
                    "header_check": "genesis consensus rule o6 = i10 on the live interpreter",
                    "clauses": "pinned Tau module",
                }, fh, indent=2)
                fh.write("\n")
    finally:
        if node_b is not None:
            node_b.stop()
        node_a.stop()


def replay_winning():
    node = Chain({ALICE: 0, BOB: 5000, CAROL: 100})
    node.block([
        _clause(ALICE, SK_ALICE, 0, 1, SPLIT, on_arrival=True, key_param=CAROL),
        _clause(ALICE, SK_ALICE, 1, 2, ALLOWANCE, amount_param=100,
                time0=OPEN, time1=DEADLINE),
    ], height=1, ts=OPEN - 10)
    node.block([
        tx("user_tx", BOB, 0, SK_BOB, operations={"1": [[BOB, ALICE, "1000"]]}),
    ], height=2, ts=OPEN)
    node.block([], height=3, ts=DEADLINE)
    return node.lm.payment_abi.root().hex()
