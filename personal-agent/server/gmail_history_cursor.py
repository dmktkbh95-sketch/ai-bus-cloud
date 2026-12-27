"""Read-only Gmail history-page planning, with no connector or OAuth calls.

The trusted caller supplies a personal-mailbox committed cursor and the actual
ordered metadata-only history pages. No body/snippets, addresses, access tokens or
credentials are read or stored here. The returned cursor is only a candidate;
commit it with the authenticated owner's durable consumer receipt separately.
"""
import re
import hashlib
import json

ID=re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z')
HISTORY_ID=re.compile(r'[1-9][0-9]{0,19}\Z')
MAX_HISTORY=2**64-1
MAX_PAGES=20
MAX_RECORDS=500
MAX_CHANGES=5000
MAX_TOKEN=2048
CHANGE_FIELDS={'messagesAdded':'added','messagesDeleted':'deleted','labelsAdded':'labels_added','labelsRemoved':'labels_removed'}


def _history(value):
    if type(value) is not str or not HISTORY_ID.fullmatch(value) or int(value)>MAX_HISTORY:raise ValueError('invalid_history_id')
    return int(value)


def _identifier(value):
    if type(value) is not str or not ID.fullmatch(value):raise ValueError('invalid_metadata_id')
    return value


def _token(value):
    if value is None:return None
    if type(value) is not str or not 0<len(value)<=MAX_TOKEN or any(ord(c)<33 or ord(c)>126 for c in value):raise ValueError('invalid_page_token')
    return value


def _list(value,limit):
    if type(value) is not list or len(value)>limit:raise ValueError('invalid_history_list')
    return value


def _message(value):
    if type(value) is not dict or 'id' not in value or set(value)-{'id','threadId'}:raise ValueError('metadata_only_required')
    if 'threadId' in value:_identifier(value['threadId'])
    return _identifier(value['id'])


def _record(row):
    if type(row) is not dict or 'id' not in row or set(row)-({'id','messages'}|set(CHANGE_FIELDS)):
        raise ValueError('invalid_history_record')
    rid=_history(row['id']);changes=[];typed=set()
    for field,kind in CHANGE_FIELDS.items():
        for item in _list(row.get(field,[]),MAX_RECORDS):
            allowed={'message','labelIds'} if kind.startswith('labels_') else {'message'}
            if type(item) is not dict or set(item)!=allowed:raise ValueError('invalid_change_metadata')
            mid=_message(item['message']);typed.add(mid)
            if 'labelIds' in item:
                for label in _list(item['labelIds'],MAX_RECORDS):_identifier(label)
            changes.append((mid,kind))
    for item in _list(row.get('messages',[]),MAX_RECORDS):
        mid=_message(item)
        if mid not in typed:changes.append((mid,'unspecified'))
    return rid,changes


def _report(state,start,*,candidate=None,next_page=None,changes=()):
    return {'state':state,'committed_cursor':start,'candidate_cursor':candidate,'next_page_token':next_page,
            'changed_messages':list(changes),'cursor_persisted':False,'mailbox_modified':False,
            'execution_authorized':False,'provider_response_independently_verified':False}


def plan_history(start_cursor,pages):
    """Preserve cursor on partial/error; only complete chain proposes a cursor."""
    start=_history(start_cursor);expected=None;seen=set();previous=start;reported=start;changes={};count=0
    if not _list(pages,MAX_PAGES):return _report('needs_page',start_cursor)
    for index,page in enumerate(pages):
        if type(page) is not dict or set(page)!={'requestPageToken','httpStatus','response'} or _token(page['requestPageToken'])!=expected:
            raise ValueError('page_chain_mismatch')
        code=page['httpStatus']
        if type(code) is not int or not 100<=code<=599:raise ValueError('invalid_http_status')
        if code!=200:
            if index!=len(pages)-1 or page['response'] is not None:raise ValueError('invalid_error_page')
            return _report('full_sync_required' if code==404 else 'authorization_required' if code in (401,403) else 'retry_later' if code==429 or code>=500 else 'blocked',start_cursor)
        body=page['response']
        if type(body) is not dict or 'historyId' not in body or set(body)-{'historyId','history','nextPageToken'}:raise ValueError('invalid_history_response')
        latest=_history(body['historyId'])
        if latest<reported:raise ValueError('history_cursor_regression')
        reported=latest
        for row in _list(body.get('history',[]),MAX_RECORDS):
            rid,events=_record(row)
            if not previous<rid<=latest:raise ValueError('history_order_mismatch')
            previous=rid;count+=len(events)
            if count>MAX_CHANGES:raise ValueError('history_change_limit')
            for mid,kind in events:changes.setdefault(mid,set()).add(kind)
        following=_token(body.get('nextPageToken'))
        if following is None:
            if index!=len(pages)-1:raise ValueError('page_after_terminal')
            entries=[{'message_id':mid,'kinds':sorted(kinds)} for mid,kinds in sorted(changes.items())]
            return _report('complete_candidate',start_cursor,candidate=body['historyId'],changes=entries)
        if following in seen:raise ValueError('page_token_cycle')
        seen.add(following);expected=following
    return _report('needs_page',start_cursor,next_page=expected)


# Optional durable checkpoint store: caller supplies a trusted authenticated
# owner and independently verified consumer/full-sync receipt digest. A digest
# is binding metadata, not evidence authentication by this module.
OWNER=re.compile(r'token_[0-9a-f]{16}\Z')
RECEIPT=re.compile(r'[0-9a-f]{64}\Z')
MAX_RECEIPTS=5000

class CursorConflict(ValueError):pass


def _owner(owner):
    if type(owner) is not str or not OWNER.fullmatch(owner):raise ValueError('authenticated_owner_required')


def _receipt(digest):
    if type(digest) is not str or not RECEIPT.fullmatch(digest):raise ValueError('invalid_consumer_receipt')


def init_store(con):
    """Explicitly initialize only dedicated metadata tables."""
    with con:
        con.execute('''CREATE TABLE IF NOT EXISTS gmail_history_cursor_v1(
          owner TEXT PRIMARY KEY,cursor TEXT NOT NULL)''')
        con.execute('''CREATE TABLE IF NOT EXISTS gmail_history_receipts_v1(
          owner TEXT NOT NULL,digest TEXT NOT NULL,prior_cursor TEXT,next_cursor TEXT NOT NULL,plan_digest TEXT NOT NULL,
          PRIMARY KEY(owner,digest))''')


def current_cursor(con,owner):
    _owner(owner)
    row=con.execute('SELECT cursor FROM gmail_history_cursor_v1 WHERE owner=?',(owner,)).fetchone()
    if row is None:return None
    _history(row[0]);return row[0]


def _prior_receipt(con,owner,digest):
    row=con.execute('SELECT prior_cursor,next_cursor,plan_digest FROM gmail_history_receipts_v1 WHERE owner=? AND digest=?',(owner,digest)).fetchone()
    return None if row is None else tuple(row)


def _plan_digest(prior,next_cursor,changes):
    raw=json.dumps([prior,next_cursor,changes],sort_keys=True,separators=(',',':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _record_receipt(con,owner,digest,prior,next_cursor,plan_digest):
    count=con.execute('SELECT COUNT(*) FROM gmail_history_receipts_v1 WHERE owner=?',(owner,)).fetchone()[0]
    if count>=MAX_RECEIPTS:raise CursorConflict('receipt_capacity_requires_review')
    con.execute('INSERT INTO gmail_history_receipts_v1 VALUES(?,?,?,?,?)',(owner,digest,prior,next_cursor,plan_digest))


def seed_cursor(con,owner,cursor,full_sync_receipt):
    """Create once from external verified full-sync receipt; never reset on 404."""
    _owner(owner);_history(cursor);_receipt(full_sync_receipt)
    binding=_plan_digest(None,cursor,[])
    with con:
        con.execute('BEGIN IMMEDIATE')
        prior=_prior_receipt(con,owner,full_sync_receipt)
        if prior is not None:
            if prior!=(None,cursor,binding):raise CursorConflict('conflicting_seed_receipt')
            return current_cursor(con,owner)
        if current_cursor(con,owner) is not None:raise CursorConflict('cursor_already_seeded')
        con.execute('INSERT INTO gmail_history_cursor_v1 VALUES(?,?)',(owner,cursor))
        _record_receipt(con,owner,full_sync_receipt,None,cursor,binding)
        return cursor


def commit_history(con,owner,start_cursor,pages,consumer_receipt):
    """Commit only a terminal supplied chain with same owner/current cursor.

    Consumption and full synchronization are not performed or verified here.
    The caller must supply a receipt for its already-durably-processed changes.
    """
    _owner(owner);_receipt(consumer_receipt);report=plan_history(start_cursor,pages)
    if report['state']!='complete_candidate':
        if current_cursor(con,owner)!=start_cursor:raise CursorConflict('stale_cursor')
        return report
    candidate=report['candidate_cursor']
    binding=_plan_digest(start_cursor,candidate,report['changed_messages'])
    with con:
        con.execute('BEGIN IMMEDIATE')
        prior=_prior_receipt(con,owner,consumer_receipt)
        if prior is not None:
            if prior!=(start_cursor,candidate,binding):raise CursorConflict('conflicting_consumer_receipt')
            return {**report,'state':'already_recorded','committed_cursor':current_cursor(con,owner),'cursor_persisted':True,'changed_messages':[]}
        if current_cursor(con,owner)!=start_cursor:raise CursorConflict('stale_cursor')
        changed=con.execute('UPDATE gmail_history_cursor_v1 SET cursor=? WHERE owner=? AND cursor=?',(candidate,owner,start_cursor)).rowcount
        if changed!=1:raise CursorConflict('stale_cursor')
        _record_receipt(con,owner,consumer_receipt,start_cursor,candidate,binding)
        return {**report,'state':'committed','committed_cursor':candidate,'cursor_persisted':True}
