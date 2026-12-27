"""Local, read-only acknowledgement observation for a trusted lease offer.

The offer is created and held by the trusted local coordinator, never parsed
from Drive/provider text. A transport receipt neither transfers the lease nor
proves execution, completion or the identity of a consumer AI.
"""
from contextlib import closing
from dataclasses import dataclass, field
import hashlib
import json
import math
import secrets
import sqlite3

from handoff_receipt_contract import handoff_receipt, handoff_status
from live_event_bus import ACTORS, ID


def _valid_id(value):
    return type(value) is str and ID.fullmatch(value) is not None


def _positive_int(value):
    return type(value) is int and 0 < value < 2**63


def _valid_time(value):
    return type(value) in (int, float) and 0 <= value < 2**63 and math.isfinite(value)


@dataclass(frozen=True)
class HandoffOffer:
    task: str
    revision: int
    worker: str = field(repr=False)
    lease_token: int = field(repr=False)
    sender: str
    recipient: str
    nonce: str = field(repr=False)
    event_id: str

    def ping(self):
        if not _valid_offer(self):
            raise ValueError('invalid_handoff_offer')
        return dict(id=self.event_id, to=self.recipient, kind='ping',
                    task=self.task, replyTo=None, digest=None)


def _digest(task, revision, worker, token, sender, recipient, nonce):
    content = json.dumps([task, revision, worker, token, sender, recipient, nonce],
                         ensure_ascii=True, separators=(',', ':')).encode()
    return 'offer-' + hashlib.sha256(content).hexdigest()


def _valid_offer(offer):
    return (type(offer) is HandoffOffer and _valid_id(offer.task)
            and _positive_int(offer.revision) and _valid_id(offer.worker)
            and _positive_int(offer.lease_token)
            and type(offer.sender) is str and offer.sender in ACTORS
            and type(offer.recipient) is str and offer.recipient in ACTORS
            and offer.sender != offer.recipient
            and type(offer.nonce) is str and len(offer.nonce) == 32
            and all(c in '0123456789abcdef' for c in offer.nonce)
            and offer.event_id == _digest(offer.task, offer.revision, offer.worker,
                                          offer.lease_token, offer.sender,
                                          offer.recipient, offer.nonce))


def create_offer(queue, task, revision, worker, lease_token, sender, recipient, now):
    """Construct unique opaque offer ID, keeping attempt metadata local."""
    nonce = secrets.token_hex(16)
    # Validate bounded fields before hashing arbitrary caller input.
    if not (_valid_id(task) and _positive_int(revision) and _valid_id(worker)
            and _positive_int(lease_token) and type(sender) is str and sender in ACTORS
            and type(recipient) is str and recipient in ACTORS and sender != recipient
            and _valid_time(now)):
        raise ValueError('invalid_handoff_offer')
    offer = HandoffOffer(task, revision, worker, lease_token, sender, recipient,
                         nonce, _digest(task, revision, worker, lease_token, sender, recipient, nonce))
    if not queue.lease_is_current(task, worker, lease_token, now):
        raise ValueError('current_lease_required')
    return offer


def _result(state, receipt=None, ack_id=None):
    return {'state': state, 'receipt': receipt, 'ackEventId': ack_id,
            'executionAuthorized': False, 'completionVerified': False}


def observe_handoff(queue, bus, offer, current_revision, now):
    """Observe an exact ping/ACK in a single bus snapshot, checking lease again.

    current_revision and now are supplied by the trusted local coordinator,
    not the replying peer. The two stores are not one atomic transaction;
    never use this observation as an authority to act or change queue state.
    """
    if not (_valid_offer(offer) and _positive_int(current_revision) and _valid_time(now)):
        return _result('invalid_offer')
    if offer.revision != current_revision:
        return _result('stale_revision')
    try:
        if not queue.lease_is_current(offer.task, offer.worker, offer.lease_token, now):
            return _result('stale_lease')
        ping, acks = bus.handoff_ack_snapshot(offer.sender, offer.event_id)
        if ping is None:
            return _result('not_observed')
        if (ping['id'], ping['from'], ping['to'], ping['kind'], ping['task'],
            ping['replyTo'], ping['digest']) != (
                offer.event_id, offer.sender, offer.recipient, 'ping', offer.task, None, None):
            return _result('invalid_evidence')
        if not acks:
            return _result('pending')
        if len(acks) != 1:
            return _result('invalid_evidence')
        ack = acks[0]
        if (ack['from'], ack['to'], ack['kind'], ack['task'], ack['replyTo'], ack['digest']) != (
                offer.recipient, offer.sender, 'ack', offer.task, offer.event_id, None):
            return _result('invalid_evidence')
        if not _valid_id(ack['id']) or not _positive_int(ack['seq']) or ack['seq'] <= ping['seq']:
            return _result('invalid_evidence')
        if not queue.lease_is_current(offer.task, offer.worker, offer.lease_token, now):
            return _result('stale_lease')
        receipt = handoff_receipt(offer.task, offer.revision, True)
        return _result(handoff_status(offer.task, offer.revision, [receipt]), receipt, ack['id'])
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
        return _result('unavailable')
