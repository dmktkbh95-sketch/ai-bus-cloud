"""Read-only decision context over caller-supplied records and FactStore revisions.

The caller supplies a trusted storage path and already authenticated owner. The
record is not inferred, persisted, independently verified or execution approval.
Sources are literal references, never fetched. A corrected or missing reference
must be reconsidered rather than silently updating a historical decision.
"""
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

MAX_REFS = 16
MAX_HISTORY = 8
MAX_VALUE_CHARS = 4096
MAX_SOURCE_CHARS = 512
MAX_TEXT_CHARS = 2000
MAX_ID_CHARS = 160
MAX_REVISION = (1 << 63) - 1


def _text(value, limit):
    if type(value) is not str or not 0 < len(value) <= limit or not value.strip() or '\x00' in value:
        return False
    try:
        value.encode('utf-8', errors='strict')
    except UnicodeError:
        return False
    return True


def _revision(value):
    return type(value) is int and 1 <= value <= MAX_REVISION


def _validate(owner, decision):
    fields = {'owner', 'decision_id', 'rationale', 'decision_source', 'references', 'result'}
    if (not _text(owner, MAX_ID_CHARS) or type(decision) is not dict or set(decision) != fields
            or not _text(decision['owner'], MAX_ID_CHARS) or decision['owner'] != owner
            or not _text(decision['decision_id'], MAX_ID_CHARS)
            or not _text(decision['rationale'], MAX_TEXT_CHARS)
            or not _text(decision['decision_source'], MAX_SOURCE_CHARS)):
        raise ValueError('invalid_decision_record')
    refs = decision['references']
    if (type(refs) is not dict or not 1 <= len(refs) <= MAX_REFS
            or any(not _text(k, MAX_ID_CHARS) or not _revision(v) for k, v in refs.items())):
        raise ValueError('invalid_decision_references')
    result = decision['result']
    if result is not None and (type(result) is not dict or set(result) != {'summary', 'source'}
            or not _text(result['summary'], MAX_TEXT_CHARS) or not _text(result['source'], MAX_SOURCE_CHARS)):
        raise ValueError('invalid_result_provenance')


def _unavailable(cited):
    return {'cited_revision': cited, 'current_revision': None, 'status': 'unavailable',
            'history': [], 'history_complete': False}


def _invalid_constant(_):
    raise ValueError('invalid_fact')


def _finite_float(raw):
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError('invalid_fact')
    return value


def _ref(db, owner, key, cited):
    current = db.execute('SELECT MAX(revision) FROM fact_revisions WHERE owner=? AND key=?',
                         (owner, key)).fetchone()[0]
    if not _revision(current) or current < cited:
        return _unavailable(cited)
    # Refuse oversized stored fields before transferring them to Python. Fetch
    # a bounded initial correction chain, starting at the exact cited revision.
    rows = db.execute('''SELECT revision,
        CASE WHEN length(value)<=? THEN value ELSE NULL END,
        CASE WHEN length(source)<=? THEN source ELSE NULL END
        FROM fact_revisions WHERE owner=? AND key=? AND revision>=?
        ORDER BY revision ASC LIMIT ?''',
        (MAX_VALUE_CHARS, MAX_SOURCE_CHARS, owner, key, cited, MAX_HISTORY)).fetchall()
    required = min(MAX_HISTORY, current-cited+1)
    if len(rows) != required:
        return _unavailable(cited)
    history = []
    for index, (revision, encoded, source) in enumerate(rows):
        if revision != cited+index or not _text(encoded, MAX_VALUE_CHARS) or not _text(source, MAX_SOURCE_CHARS):
            return _unavailable(cited)
        try:
            value = json.loads(encoded, parse_constant=_invalid_constant, parse_float=_finite_float)
        except (ValueError, TypeError, RecursionError):
            return _unavailable(cited)
        history.append({'revision': revision, 'value': value, 'source': source})
    return {'cited_revision': cited, 'current_revision': current,
            'status': 'current' if current == cited else 'corrected', 'history': history,
            'history_complete': required == current-cited+1}


def decision_snapshot(db_path, *, owner, decision):
    """Explain precisely what supported a decision and whether those facts changed."""
    _validate(owner, decision)
    path = Path(db_path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('fact_store_unavailable')
    # Mode=ro prevents creating a missing database or writing facts. A single
    # read transaction keeps current revisions and their history consistent.
    try:
        with closing(sqlite3.connect(path.resolve(strict=True).as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            refs = {key: _ref(db, owner, key, cited) for key, cited in decision['references'].items()}
    except (OSError, sqlite3.Error) as exc:
        raise ValueError('fact_store_unavailable') from exc
    outcome = decision['result']
    return {'decision_id': decision['decision_id'], 'rationale': decision['rationale'],
            'decision_source': decision['decision_source'], 'references': refs,
            'all_references_current': all(row['status'] == 'current' for row in refs.values()),
            'result': None if outcome is None else dict(outcome),
            'result_status': 'unknown' if outcome is None else 'recorded_not_verified',
            'independent_source_verification': False, 'execution_authorized': False}
