"""One payment ABI, applied inside block execution.

A clause writes one action. A holding keeps the pay balance, a fee reserve,
and two registers the node does not interpret. Clock steps pay 1 from the
reserve to the proposer. The queue is FIFO by (wake, id), at most 16 steps
and 8 clause texts in a block.
"""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from blake3 import blake3

import tau_defs
from consensus import sender_policy

TX_CLAUSE_SET = "payment_clause_set"
TX_EXECUTE = "payment_execute"
ABI_TX_TYPES = frozenset({TX_CLAUSE_SET, TX_EXECUTE})

CLOCK_FEE = 1
EXECUTE_FEE = 1
ARRIVAL_FEE = 1
STEP_CAP = 16
TEXT_CAP = 8
MAX_BYTES = 4096
MAX_COMPARISONS = 64
MAX_DEPTH = 32
ALLOWED_WIDTHS = frozenset({16, 24, 64, 384})
GUARD_KIND = 6

_CMP = re.compile(r"!=|<=|>=|(?<![-<])>|<(?!-)|=")
_WIDTH = re.compile(r"bv\[\s*(\d+)\s*\]")
_CACHE: Dict[str, object] = {}


def meter(text: str) -> Optional[str]:
    if len(text.encode()) > MAX_BYTES:
        return "clause text is over 4096 bytes"
    if len(_CMP.findall(text)) > MAX_COMPARISONS:
        return "clause has more than 64 comparisons"
    depth = deepest = 0
    for ch in text:
        if ch == "(":
            depth += 1
            deepest = max(deepest, depth)
        elif ch == ")":
            depth = max(depth - 1, 0)
    if deepest > MAX_DEPTH:
        return "clause nests parentheses more than 32 deep"
    widths = {int(n) for n in _WIDTH.findall(text)}
    if not widths <= ALLOWED_WIDTHS:
        return "clause uses a width outside 16, 24, 64 and 384"
    return None


def _hex_key(value: str) -> Optional[str]:
    text = str(value).strip()
    if text.startswith("#x") or text.startswith("#X"):
        text = text[2:]
        if "}" in text:
            text = text[1:text.index("}")] if text.startswith("{") else text
    if text.startswith("{") and ":" in text:
        text = text[1:text.index(":")].strip()
        if text.startswith("#x"):
            text = text[2:]
    try:
        number = int(text, 16) if all(c in "0123456789abcdefABCDEF" for c in text) and any(
            c in "abcdefABCDEF" for c in text
        ) and not text.isdigit() else int(text, 10)
    except ValueError:
        return None
    if number < 0 or number.bit_length() > 384:
        return None
    return f"{number:096x}"


def _int_out(outputs: dict, index: int) -> Optional[int]:
    raw = outputs.get(index)
    if raw is None:
        return None
    key = _hex_key(str(raw)) if index == 201 else None
    if index == 201:
        if key is None:
            return None
        return int(key, 16)
    try:
        return int(str(raw).strip().split(":")[0].strip("{} "))
    except ValueError:
        return None


def _step_raw(text: str, inputs: Dict[int, str]) -> Dict[int, str]:
    """One real Tau step. The interpreter is cached per clause text."""
    import tau_native
    iface = _CACHE.get(text)
    if iface is None:
        handle = tempfile.NamedTemporaryFile("w", suffix=".tau", delete=False)
        handle.write(text if text.endswith(".") else text + ".")
        handle.close()
        iface = tau_native.TauInterface(handle.name)
        os.unlink(handle.name)
        _CACHE[text] = iface
    return iface.communicate_multi(
        rule_text=None, input_stream_values=inputs, apply_rules_update=False,
    )


def step_clause(text: str, inputs: Dict[int, str]) -> Dict[int, int]:
    raw = _step_raw(text, inputs)
    parsed = {}
    for index in (200, 201, 202, 203, 204, 205, 206):
        if index not in raw:
            raise RuntimeError(f"clause did not write o{index}")
        value = _int_out(raw, index)
        if value is None:
            raise RuntimeError(f"o{index} is not an integer")
        parsed[index] = value
    return parsed


def _screen_blocks(lm, owner: str, amount: int, dest: str, ts: int) -> bool:
    """True when the owner's current o5 clause blocks this outflow.

    Stepped on the real engine from the clause text in the registry, which is
    the clause a transfer would screen. No clause means allow.
    """
    body = lm.rule_offers.clause_for(owner, tau_defs.USER_POLICY_STREAM_INDEX)
    if not isinstance(body, str) or not body.strip():
        return False
    spec = body if body.strip().startswith("always") else f"always ( {body} )."
    try:
        raw = _step_raw(spec, {
            1: str(amount),
            3: f"#x{owner}",
            4: f"#x{dest}",
            5: str(ts),
            12: f"#x{owner}",
        })
        verdict = _int_out(raw, 5)
    except Exception:
        return True
    return verdict == 0


def _guard_blocks(lm, owner: str, ts: int) -> bool:
    body = lm.rule_offers.clause_for(owner, tau_defs.RULE_CHANGE_GUARD_INDEX)
    if not isinstance(body, str) or not body.strip():
        blocked, _ = sender_policy.rule_change_blocked(
            lm.rule_offers.clause_for, owner, GUARD_KIND, ts, pool="apply",
        )
        return blocked
    spec = body if body.strip().startswith("always") else f"always ( {body} )."
    try:
        raw = _step_raw(spec, {1: str(GUARD_KIND), 5: str(ts), 12: f"#x{owner}"})
        verdict = _int_out(raw, 5)
    except Exception:
        return True
    return verdict == 0


@dataclass
class Clause:
    owner: str
    index: int
    text: str
    on_arrival: bool
    until: int
    amount_param: int
    time0: int
    time1: int
    key_param: str

    def as_dict(self) -> dict:
        return {
            "owner": self.owner, "index": self.index, "text": self.text,
            "on_arrival": self.on_arrival, "until": self.until,
            "amount_param": self.amount_param, "time0": self.time0,
            "time1": self.time1, "key_param": self.key_param,
        }


@dataclass
class Holding:
    id: str
    owner: str
    clause_index: int
    pay: int
    reserve: int
    r0: int
    r2: int
    wake: int
    created: int
    nonce: int
    beneficiary: str
    origin: str

    def as_dict(self) -> dict:
        return {
            "id": self.id, "owner": self.owner, "clause_index": self.clause_index,
            "pay": self.pay, "reserve": self.reserve, "r0": self.r0, "r2": self.r2,
            "wake": self.wake, "created": self.created, "nonce": self.nonce,
            "beneficiary": self.beneficiary, "origin": self.origin,
        }


@dataclass
class Book:
    clauses: Dict[Tuple[str, int], Clause] = field(default_factory=dict)
    holdings: Dict[str, Holding] = field(default_factory=dict)
    events: List[dict] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.clauses and not self.holdings

    def escrow_total(self) -> int:
        return sum(h.pay + h.reserve for h in self.holdings.values())

    def arrival_clause(self, owner: str) -> Optional[Clause]:
        found = [c for c in self.clauses.values() if c.owner == owner and c.on_arrival]
        return found[0] if found else None

    def root(self) -> bytes:
        import json
        payload = {
            "clauses": [c.as_dict() for c in sorted(self.clauses.values(), key=lambda c: (c.owner, c.index))],
            "holdings": [h.as_dict() for h in sorted(self.holdings.values(), key=lambda h: h.id)],
        }
        return blake3(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).digest()

    def snapshot(self) -> dict:
        return {
            "clauses": [c.as_dict() for c in self.clauses.values()],
            "holdings": [h.as_dict() for h in self.holdings.values()],
        }


def book_of(lm) -> Book:
    book = getattr(lm, "payment_abi", None)
    if book is None:
        book = Book()
        lm.payment_abi = book
    return book


def restore_book(raw: dict) -> Book:
    book = Book()
    for row in raw.get("clauses") or []:
        clause = Clause(**row)
        book.clauses[(clause.owner, clause.index)] = clause
    for row in raw.get("holdings") or []:
        holding = Holding(**row)
        book.holdings[holding.id] = holding
    return book


def signing_overlay(payload: dict) -> dict:
    tx_type = payload.get("tx_type")
    if tx_type == TX_CLAUSE_SET:
        return {
            "chain_id": payload.get("chain_id", ""),
            "clause_index": payload.get("clause_index"),
            "rule_text": payload.get("rule_text", ""),
            "on_arrival": bool(payload.get("on_arrival")),
            "until": payload.get("until"),
            "amount_param": payload.get("amount_param"),
            "time0": payload.get("time0"),
            "time1": payload.get("time1"),
            "key_param": payload.get("key_param", ""),
        }
    if tx_type == TX_EXECUTE:
        return {
            "chain_id": payload.get("chain_id", ""),
            "holding_id": payload.get("holding_id"),
            "amount": payload.get("amount"),
            "dest": payload.get("dest"),
            "event_nonce": payload.get("event_nonce"),
        }
    return {}


def _inputs(clause: Clause, holding: Optional[Holding], *, trigger: int, amount: int,
            who: str, dest: str, ts: int, pay: int) -> Dict[int, str]:
    created = holding.created if holding else ts
    return {
        200: str(trigger),
        201: str(amount),
        202: f"#x{who}",
        203: f"#x{dest}" if dest else "0",
        204: str(pay),
        205: f"#x{clause.owner}",
        206: f"#x{holding.beneficiary}" if holding else f"#x{clause.owner}",
        207: f"#x{holding.origin}" if holding else f"#x{who}",
        208: str(created),
        209: str(ts),
        210: "0", 211: "0", 212: "0", 213: "0", 214: "0",
        215: "0", 216: "0",
        217: str(holding.r0 if holding else 0),
        218: str(holding.r2 if holding else 0),
        219: str(clause.amount_param),
        220: str(clause.time0),
        221: str(clause.time1),
        222: f"#x{clause.key_param}" if clause.key_param else "0",
    }


def _is_return(holding: Holding, dest: str) -> bool:
    return dest == holding.origin or dest == holding.owner


def stage_clause(tx: dict, lm, ts: int) -> Tuple[bool, str]:
    owner = tx.get("sender_pubkey") or ""
    try:
        index = int(tx.get("clause_index"))
    except (TypeError, ValueError):
        return False, "clause index is not an integer"
    if not 1 <= index <= 8:
        return False, "clause index is outside 1..8"
    text = tx.get("rule_text") or ""
    book = book_of(lm)
    existing = book.clauses.get((owner, index))
    live = [h for h in book.holdings.values() if h.owner == owner and h.clause_index == index]
    if text == "":
        if live:
            return False, "clause has a live holding"
        if existing and _guard_blocks(lm, owner, ts):
            return False, "rule-change guard blocked the removal"
        book.clauses.pop((owner, index), None)
        return True, ""
    reason = meter(text)
    if reason:
        return False, reason
    if existing and existing.text != text and _guard_blocks(lm, owner, ts):
        return False, "rule-change guard blocked the replacement"
    if live and existing and existing.text != text:
        return False, "clause has a live holding"
    if tx.get("on_arrival") and any(
        c.on_arrival and c.index != index for c in book.clauses.values() if c.owner == owner
    ):
        return False, "the account already has an arrival clause"
    try:
        clause = Clause(
            owner=owner, index=index, text=text, on_arrival=bool(tx.get("on_arrival")),
            until=int(tx.get("until") or 0), amount_param=int(tx.get("amount_param") or 0),
            time0=int(tx.get("time0") or 0), time1=int(tx.get("time1") or 0),
            key_param=str(tx.get("key_param") or ""),
        )
    except (TypeError, ValueError):
        return False, "clause parameters are not integers"
    book.clauses[(owner, index)] = clause
    return True, ""


def stage_execute(tx: dict, lm, ts: int, read_bal, staged: dict, proposer: str) -> Tuple[bool, str]:
    book = book_of(lm)
    holding = book.holdings.get(str(tx.get("holding_id") or ""))
    if holding is None:
        return False, "no such holding"
    try:
        nonce = int(tx.get("event_nonce"))
        asked = int(tx.get("amount") or 0)
    except (TypeError, ValueError):
        return False, "execute fields are not integers"
    if nonce != holding.nonce + 1:
        return False, "event nonce is not the next one"
    dest = str(tx.get("dest") or "")
    executor = str(tx.get("sender_pubkey") or "")
    if read_bal(executor) < EXECUTE_FEE:
        return False, "executor cannot pay the step fee"
    clause = book.clauses.get((holding.owner, holding.clause_index))
    if clause is None:
        return False, "holding has no clause"
    try:
        outs = step_clause(clause.text, _inputs(
            clause, holding, trigger=2, amount=asked, who=executor, dest=dest,
            ts=ts, pay=holding.pay,
        ))
    except Exception as exc:
        return False, f"clause did not step: {exc}"
    amount = outs[200]
    paid_to = f"{outs[201]:096x}"
    if amount < 0 or amount > holding.pay:
        return False, "clause amount does not fit the holding"
    if amount and outs[202] != 0:
        return False, "an execute cannot create a holding"
    if amount and not _is_return(holding, paid_to) and _screen_blocks(
            lm, holding.owner, amount, paid_to, ts):
        amount = 0
        paid_to = holding.owner
    staged[executor] = read_bal(executor) - EXECUTE_FEE
    staged[proposer] = read_bal(proposer) + EXECUTE_FEE
    holding.pay -= amount
    if amount:
        staged[paid_to] = read_bal(paid_to) + amount
    holding.r0 = outs[204]
    holding.r2 = outs[205]
    holding.wake = outs[206]
    holding.nonce = nonce
    book.events.append({"kind": "execute", "id": holding.id, "amount": amount, "dest": paid_to})
    if holding.pay == 0 and holding.reserve == 0:
        book.holdings.pop(holding.id, None)
    return True, ""


def apply_arrivals(lm, credits: List[Tuple[str, int]], sender: str, proposer: str,
                   ts: int, read_bal, staged: dict, tx_id: str,
                   sequence: int = 0) -> Tuple[bool, str]:
    book = getattr(lm, "payment_abi", None)
    if book is None:
        return True, ""
    for recipient, gross in credits:
        clause = book.arrival_clause(str(recipient))
        if clause is None:
            continue
        if read_bal(sender) < ARRIVAL_FEE:
            return False, "sender cannot pay the arrival step"
        try:
            outs = step_clause(clause.text, _inputs(
                clause, None, trigger=1, amount=int(gross), who=sender, dest="0",
                ts=ts, pay=int(gross),
            ))
        except Exception as exc:
            return False, f"arrival clause did not step: {exc}"
        amount = outs[200]
        reserve = outs[203]
        if amount < 0 or reserve < 0 or amount + reserve > int(gross):
            return False, "arrival outputs exceed the credit"
        under = outs[202]
        if amount and under == 0:
            return False, "an arrival that pays out is not a holding"
        if under:
            child = book.clauses.get((clause.owner, under))
            if child is None:
                return False, "under names no clause"
            if reserve < 1 and outs[206] != 0:
                return False, "a waking holding needs a fee reserve"
            beneficiary = f"{outs[201]:096x}"
            holding_id = blake3(
                f"{sender}:{sequence}:{recipient}:{gross}:{under}".encode()
            ).hexdigest()[:16]
            holding = Holding(
                id=holding_id, owner=clause.owner, clause_index=under,
                pay=amount, reserve=reserve, r0=0, r2=0, wake=0, created=ts,
                nonce=0, beneficiary=beneficiary, origin=sender,
            )
            try:
                created = step_clause(child.text, _inputs(
                    child, holding, trigger=4, amount=0, who="0" * 96, dest="0",
                    ts=ts, pay=amount,
                ))
            except Exception as exc:
                return False, f"created step failed: {exc}"
            if created[200] != 0:
                return False, "the created step paid out"
            holding.r0 = created[204]
            holding.r2 = created[205]
            holding.wake = created[206]
            book.holdings[holding.id] = holding
        staged[recipient] = read_bal(recipient) - amount - reserve
        staged[sender] = read_bal(sender) - ARRIVAL_FEE
        staged[proposer] = read_bal(proposer) + ARRIVAL_FEE
        book.events.append({"kind": "arrival", "tx": tx_id, "amount": amount, "reserve": reserve})
    return True, ""


def _return_holding(book: Book, holding: Holding, staged_or_bal: dict, read=None) -> None:
    origin = holding.origin
    total = holding.pay + holding.reserve
    current = read(origin) if read else int(staged_or_bal.get(origin, 0))
    staged_or_bal[origin] = current + total
    book.holdings.pop(holding.id, None)
    book.events.append({"kind": "return", "id": holding.id, "amount": total, "dest": origin})


def sweep_clock(lm, balances: dict, ts: int, proposer: str) -> List[dict]:
    book = getattr(lm, "payment_abi", None)
    if not isinstance(book, Book):
        return []
    due = [h for h in book.holdings.values() if 0 < h.wake <= int(ts)]
    due.sort(key=lambda h: (h.wake, h.id))
    served = []
    texts = set()
    for holding in due:
        clause = book.clauses.get((holding.owner, holding.clause_index))
        text = clause.text if clause else ""
        new = text not in texts
        if len(served) >= STEP_CAP or (new and len(texts) >= TEXT_CAP):
            break
        if holding.reserve < CLOCK_FEE:
            _return_holding(book, holding, balances)
            served.append(holding.id)
            if text:
                texts.add(text)
            continue
        holding.reserve -= CLOCK_FEE
        balances[proposer] = int(balances.get(proposer, 0)) + CLOCK_FEE
        if clause is None:
            served.append(holding.id)
            continue
        try:
            outs = step_clause(clause.text, _inputs(
                clause, holding, trigger=3, amount=0, who="0" * 96, dest="0",
                ts=int(ts), pay=holding.pay,
            ))
        except Exception:
            served.append(holding.id)
            texts.add(text)
            continue
        amount = outs[200]
        dest = f"{outs[201]:096x}"
        if amount < 0 or amount > holding.pay or outs[202] != 0:
            amount = 0
        elif amount and not _is_return(holding, dest) and _screen_blocks(
                lm, holding.owner, amount, dest, int(ts)):
            amount = 0
        else:
            holding.pay -= amount
            if amount:
                balances[dest] = int(balances.get(dest, 0)) + amount
        holding.r0 = outs[204]
        holding.r2 = outs[205]
        holding.wake = outs[206]
        book.events.append({"kind": "clock", "id": holding.id, "amount": amount, "dest": dest})
        if holding.wake == 0 or (holding.pay == 0 and holding.reserve == 0):
            leftover = holding.pay + holding.reserve
            if leftover:
                origin = holding.origin
                balances[origin] = int(balances.get(origin, 0)) + leftover
                book.events.append({
                    "kind": "closed", "id": holding.id,
                    "amount": leftover, "dest": origin,
                })
            book.holdings.pop(holding.id, None)
        served.append(holding.id)
        texts.add(text)
    return [{"served": served, "texts": sorted(texts)}]
