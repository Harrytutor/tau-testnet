"""One payment node for the two-process network sync test.

The process loads the real genesis, signs blocks with a real BLS key, and
applies them through chain_state.process_new_block. A second process of the
same script bootstraps to the first and ingests only what the libp2p sync
and block gossip deliver. The live interpreter is restored with the genesis
consensus rule, so header verdicts are the real o6 = i10 check. Payment
clauses step the pinned Tau module.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import threading
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_native = os.environ.get("TAU_MODULE_DIR", "")
if _native:
    sys.path.insert(0, _native)

import multiaddr  # noqa: E402

import chain_state  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import server  # noqa: E402
import tau_manager  # noqa: E402
from blake3 import blake3  # noqa: E402
from consensus.governance import normalize_validator_set  # noqa: E402
from consensus.state import TauStateSnapshot, compute_consensus_state_hash  # noqa: E402
from network import BootstrapPeer, NetworkConfig, bus  # noqa: E402
from scripts.bounty01_rev2_evidence import ALLOWANCE, SPLIT  # noqa: E402
from tests.bls_keys import SK_ALICE, SK_BOB, SK_CAROL, pubkey_hex, signed_block, sign_tx  # noqa: E402

PROPOSER = pubkey_hex(SK_ALICE)
OWNER = pubkey_hex(SK_BOB)
PAYER = pubkey_hex(SK_CAROL)
LOSE_ID = blake3(f"{PAYER}:0:{OWNER}:300:2".encode()).hexdigest()[:16]
WIN_ID = blake3(f"{PAYER}:0:{OWNER}:1000:2".encode()).hexdigest()[:16]


def emit(**event):
    print(json.dumps(event), flush=True)


def _configure(proposer: str) -> None:
    chain_state._genesis_accounts_state = {OWNER: 0, PAYER: 5000, PROPOSER: 0}
    chain_state._genesis_faucet_amount = 0
    chain_state._genesis_active_validators = [proposer]
    with chain_state._balance_lock, chain_state._sequence_lock:
        chain_state._balances.clear()
        chain_state._balances.update(chain_state._genesis_accounts_state)
        chain_state._sequence_numbers.clear()
        for addr in chain_state._balances:
            chain_state._sequence_numbers[addr] = 0
        chain_state._last_transfer_ts.clear()
    lm = chain_state._lifecycle_manager
    lm.faucet_amount = 0
    lm.active_validators = normalize_validator_set([proposer])


def _snap():
    return (
        dict(chain_state._balances),
        dict(chain_state._sequence_numbers),
        dict(chain_state._last_transfer_ts),
        copy.deepcopy(chain_state._lifecycle_manager),
    )


def _predict(number, parent, txs, ts, balances, seqs, lts, lm):
    from block import Block
    from consensus.engine import TauConsensusEngine

    draft = Block.create(number, parent, txs, PROPOSER, timestamp=ts)
    engine = TauConsensusEngine()
    lm_copy = copy.deepcopy(lm)
    bals = dict(balances)
    seq_copy = dict(seqs)
    lts_copy = dict(lts)
    app = chain_state._application_rules_state or ""
    cons = chain_state._consensus_rules_state or ""
    parent_snap = TauStateSnapshot(
        state_hash=compute_consensus_state_hash(
            cons.encode(), app.encode(),
            chain_state.compute_accounts_hash(bals, seq_copy),
            lm_copy.consensus_meta_hash(),
        ),
        tau_bytes=app.encode(),
        metadata={
            "source": "chain_state",
            "balances": bals,
            "sequence_numbers": seq_copy,
            "last_transfer_ts": lts_copy,
            "lifecycle_manager": lm_copy,
            "active_consensus_id": chain_state._active_consensus_id,
            "consensus_rules_state": cons,
        },
    )
    view = engine.derive_active_consensus(parent_snap, number)
    result = engine.apply_block(view, draft, parent_snap)
    rejected = []
    for outcome in result.outcomes or []:
        if outcome.tx_id in (result.invalid_tx_ids or []):
            rejected.append({
                "tx": outcome.tx_id,
                "reason": outcome.reason,
                "logs": list(outcome.receipt_logs or []),
            })
    if rejected:
        raise RuntimeError("prediction rejected transactions: " + json.dumps(rejected))
    meta = result.next_snapshot.metadata
    return result.next_snapshot.state_hash, (
        dict(meta["balances"]),
        dict(meta["sequence_numbers"]),
        dict(meta["last_transfer_ts"]),
        copy.deepcopy(meta["lifecycle_manager"]),
    )


def _mine(number, parent, txs, ts, snap):
    state_hash, nxt = _predict(number, parent, txs, ts, *snap)
    block = signed_block(
        SK_ALICE, block_number=number, previous_hash=parent, transactions=txs,
        timestamp=ts, state_hash=state_hash,
    )
    ok = chain_state.process_new_block(block)
    if not ok:
        raise RuntimeError(f"process_new_block rejected height {number}")
    return block, nxt


def _book():
    book = getattr(chain_state._lifecycle_manager, "payment_abi", None)
    if book is None or not hasattr(book, "root"):
        return "", {}
    return book.root().hex(), {
        hid: {"pay": holding.pay, "reserve": holding.reserve}
        for hid, holding in book.holdings.items()
    }


def _status(phase):
    head = db.get_canonical_head() or {}
    header = head.get("header") or {}
    root, holdings = _book()
    emit(
        event="status", phase=phase,
        height=int(header.get("block_number") or 0),
        head=head.get("block_hash") or db.get_genesis_hash(),
        root=root, holdings=holdings,
        balances={
            "owner": chain_state.get_balance(OWNER),
            "payer": chain_state.get_balance(PAYER),
            "proposer": chain_state.get_balance(PROPOSER),
        },
        lose_holding=LOSE_ID, win_holding=WIN_ID,
    )


def _announce(block):
    svc = bus.get()
    if svc is not None:
        svc.broadcast_block(block.to_dict())


def _clause(seq, index, text, **fields):
    body = {
        "tx_id": f"clause-{index}",
        "tx_type": "payment_clause_set",
        "sender_pubkey": OWNER,
        "sequence_number": seq,
        "expiration_time": 9999999999,
        "expire_at_height": 100000,
        "fee_limit": "100",
        "chain_id": db.get_genesis_hash(),
        "clause_index": index,
        "rule_text": text,
        "on_arrival": False,
        "until": fields.pop("until"),
        "amount_param": 0,
        "time0": 0,
        "time1": 0,
        "key_param": "",
    }
    body.update(fields)
    return sign_tx(body, SK_BOB)


def _pay(amount):
    return sign_tx({
        "tx_id": f"pay-{amount}",
        "tx_type": "user_tx",
        "sender_pubkey": PAYER,
        "sequence_number": 0,
        "expiration_time": 9999999999,
        "expire_at_height": 100000,
        "fee_limit": "100",
        "chain_id": db.get_genesis_hash(),
        "operations": {"1": [[PAYER, OWNER, str(amount)]]},
    }, SK_CAROL)


def main():
    role = sys.argv[1]
    chain_state.load_genesis(os.environ["GENESIS"])
    _configure(PROPOSER)
    def _restore():
        plan = chain_state.get_tau_restore_plan(use_persisted_state=True)
        if plan:
            chain_state.replay_tau_restore_plan(plan, source_prefix="startup")

    tau_manager.set_state_restore_callback(_restore)
    threading.Thread(target=tau_manager.start_and_manage_tau_process, daemon=True).start()
    if not tau_manager.tau_ready.wait(timeout=120):
        raise RuntimeError("tau did not become ready")

    cfg = NetworkConfig(
        network_id="payment-sync",
        listen_addrs=[multiaddr.Multiaddr(os.environ["NODE_LISTEN"])],
        bootstrap_peers=[
            BootstrapPeer(peer["peer_id"], [multiaddr.Multiaddr(addr) for addr in peer["addrs"]])
            for peer in json.loads(os.environ.get("NODE_BOOTSTRAP") or "[]")
        ],
        identity_key=os.urandom(32),
        genesis_hash=db.get_genesis_hash(),
    )

    class Container:
        chain_state = None

        def build_network_config(self):
            return cfg

    config.PORT = int(os.environ["NODE_RPC_PORT"])
    server._start_network_and_websocket(Container())
    svc = bus.get()
    emit(
        event="listening", role=role, peer_id=str(svc.get_id()),
        addrs=[str(addr) for addr in svc.listen_addrs()],
        genesis=db.get_genesis_hash(),
    )

    now = int(time.time())
    ts_install, ts_win, ts_lose, ts_refund = now - 40, now - 25, now - 20, now - 5
    snap_install = None
    produced = {}

    def produce_mid():
        nonlocal snap_install
        install_txs = [
            _clause(0, 1, SPLIT, on_arrival=True, key_param=PAYER, until=ts_refund + 100000),
            _clause(1, 2, ALLOWANCE, amount_param=100, time0=ts_win, time1=ts_refund,
                    key_param=PAYER, until=ts_refund + 100000),
        ]
        install, _ = _mine(1, db.get_genesis_hash(), install_txs, ts_install, _snap())
        snap_install = _snap()
        lose, _ = _mine(2, install.block_hash, [_pay(300)], ts_lose, snap_install)
        produced["install"] = install
        produced["lose"] = lose
        _announce(install)
        _announce(lose)
        _status("mid")

    def produce_reorg():
        win2, win2_state = _mine(2, produced["install"].block_hash, [_pay(1000)], ts_win, snap_install)
        win3, _ = _mine(3, win2.block_hash, [], ts_refund, win2_state)
        produced["win2"] = win2
        produced["win3"] = win3
        _announce(win2)
        _announce(win3)
        _status("reorg")

    def replay():
        before, _ = _book()
        result = chain_state._rebuild_state_from_blockchain_internal(0)
        after, holdings = _book()
        emit(
            event="replay", ok=bool(result.ok), reason=result.reason or "",
            before=before, after=after,
            lose_present=LOSE_ID in holdings, win_present=WIN_ID in holdings,
        )

    if role == "a":
        for line in sys.stdin:
            cmd = line.strip()
            try:
                if cmd == "mid":
                    produce_mid()
                elif cmd == "reorg":
                    produce_reorg()
                elif cmd == "replay":
                    replay()
                elif cmd == "stop":
                    break
            except Exception as exc:
                emit(event="error", command=cmd, error=str(exc), trace=traceback.format_exc())
        return

    seen = None
    while True:
        head = db.get_canonical_head() or {}
        digest = (head.get("block_hash"), _book()[0])
        if digest != seen:
            seen = digest
            _status("sync")
        time.sleep(0.2)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        emit(event="error", error=traceback.format_exc())
        sys.exit(1)
