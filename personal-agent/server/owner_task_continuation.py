"""Owner-scoped prior-work continuation, proposed only for local approval intake.

Use a dedicated local SQLite connection. The authenticated owner scope, explicit
alias, result receipt and verifier callback are supplied by the trusted host;
Telegram text is never a receipt or authority. The verifier must check exact
owner/job identity, done state, request/result digests and local evidence record
for this revision. It attests receipt integrity, not factual accuracy. The
callback must be read-only, local and scoped to the same authenticated owner.
No job, approval, queue, network or raw result-content operations occur here.
"""
import hashlib
import json
import re
import sqlite3
import unicodedata

OWNER=re.compile(r'token_[0-9a-f]{16}\Z')
SHA=re.compile(r'[0-9a-f]{64}\Z')
JOB_ID=re.compile(r'[1-9][0-9]{0,11}\Z')
MAX_JOBS=50
MAX_REVISIONS=16
MAX_PROPOSAL_REFS=4
MAX_CHOICES=8
MAX_JOB_ID=999999999999
FIELDS={'jobId','revision','state','requestSha256','resultSha256','evidenceSha256'}


def _owner(scope):
    if type(scope) is not str or not OWNER.fullmatch(scope):raise ValueError('authenticated_owner_scope_required')


def _job(value):
    return type(value) is int and 1<=value<=MAX_JOB_ID


def _sha(value):
    return type(value) is str and SHA.fullmatch(value) is not None


def _text(value, limit):
    if (type(value) is not str or not 0<len(value)<=limit or
            any(unicodedata.category(c) in ('Cc','Cf','Cs') for c in value)):
        raise ValueError('invalid_text')
    return unicodedata.normalize('NFC',' '.join(value.casefold().split()))


def _alias(value):
    normalized=_text(value,120)
    if (not normalized or len(normalized)>120 or normalized.isdecimal() or
            any(not(c.isalnum() or c in ' ._-') for c in normalized)):
        raise ValueError('explicit_alias_required')
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


def _receipt(row):
    if (type(row) is not dict or set(row)!=FIELDS or not _job(row['jobId']) or
            type(row['revision']) is not int or not 1<=row['revision']<=MAX_REVISIONS or
            row['state']!='done' or not all(_sha(row[k]) for k in ('requestSha256','resultSha256','evidenceSha256'))):
        raise ValueError('invalid_verified_result_reference')
    return dict(row)


def _trusted(callback, row):
    try:return callback(row['jobId'],dict(row)) is True
    except Exception:return False


def _exists(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='continuation_refs_v1'").fetchone() is not None


def _schema(con):
    con.execute('''CREATE TABLE IF NOT EXISTS continuation_refs_v1 (
        owner_scope TEXT NOT NULL, alias_sha256 TEXT NOT NULL, job_id INTEGER NOT NULL,
        revision INTEGER NOT NULL, request_sha256 TEXT NOT NULL, result_sha256 TEXT NOT NULL,
        evidence_sha256 TEXT NOT NULL, PRIMARY KEY(owner_scope,job_id,revision))''')


def _result(state, proposal=None, choices=None, more=False):
    return {'state':state,'proposal':proposal,'candidateJobIds':choices or [],'moreCandidates':more,
            'executionAuthorized':False,'approvalIssued':False,'jobCreated':False,
            'contentIndependentlyVerified':False}


def remember_verified_result(con, owner_scope, explicit_alias, receipt, verify_owned):
    """Record immutable digest-only history from a trusted local verified result.

    Never call this from a Telegram message body. The alias is explicitly set
    by the owner through a separate local path, not extracted from result text.
    No writes occur on invalid identity, invalid evidence, or a conflicting replay.
    """
    _owner(owner_scope); alias=_alias(explicit_alias); row=_receipt(receipt)
    if con.in_transaction or not _trusted(verify_owned,row):raise ValueError('verified_local_receipt_required')
    values=(owner_scope,alias,row['jobId'],row['revision'],row['requestSha256'],row['resultSha256'],row['evidenceSha256'])
    with con:
        con.execute('BEGIN IMMEDIATE');_schema(con)
        current=con.execute('''SELECT alias_sha256,revision,request_sha256,result_sha256,evidence_sha256
            FROM continuation_refs_v1 WHERE owner_scope=? AND job_id=? ORDER BY revision DESC LIMIT 1''',
            (owner_scope,row['jobId'])).fetchone()
        existing=con.execute('''SELECT alias_sha256,revision,request_sha256,result_sha256,evidence_sha256
            FROM continuation_refs_v1 WHERE owner_scope=? AND job_id=? AND revision=?''',
            (owner_scope,row['jobId'],row['revision'])).fetchone()
        if existing is not None:
            if tuple(existing)!=(alias,row['revision'],row['requestSha256'],row['resultSha256'],row['evidenceSha256']):
                raise ValueError('immutable_result_conflict')
            return _result('recorded')
        if current is None:
            count=con.execute('SELECT COUNT(DISTINCT job_id) FROM continuation_refs_v1 WHERE owner_scope=?',(owner_scope,)).fetchone()[0]
            if count>=MAX_JOBS or row['revision']!=1:raise ValueError('history_limit_or_gap')
        elif (current[0]!=alias or current[2]!=row['requestSha256'] or row['revision']!=current[1]+1):
            raise ValueError('history_identity_or_revision_conflict')
        con.execute('INSERT INTO continuation_refs_v1 VALUES(?,?,?,?,?,?,?)',values)
    return _result('recorded')


def _parse(text):
    if type(text) is not str or len(text)>300:return 'unrecognized',None
    try: value=_text(text,300)
    except (ValueError,UnicodeError):return 'unrecognized',None
    if value in ('/continue','이어서 해','이어서 해줘','계속해','계속 해'):
        return 'clarification_required',None
    if value.startswith('/continue '):
        ref=value[len('/continue '):]
    else:
        match=re.fullmatch(r'(.+) 건 이어서 해(?:줘)?', value)
        if not match:return 'unrecognized',None
        ref=match[1]
    if JOB_ID.fullmatch(ref):return 'job',int(ref)
    try:return 'alias',_alias(ref)
    except (ValueError,UnicodeError):return 'clarification_required',None


def _proposal_digest(owner_scope, proposal):
    body=json.dumps([owner_scope,proposal],ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False)
    return hashlib.sha256(body.encode('utf-8')).hexdigest()


def _snapshot(con,owner_scope,kind,ref):
    if con.in_transaction:raise ValueError('dedicated_read_snapshot_required')
    con.execute('BEGIN')
    try:
        if not _exists(con):return [],[]
        if kind=='job':
            ids=con.execute('SELECT DISTINCT job_id FROM continuation_refs_v1 WHERE owner_scope=? AND job_id=?',
                            (owner_scope,ref)).fetchall()
        else:
            ids=con.execute('''SELECT DISTINCT job_id FROM continuation_refs_v1 WHERE owner_scope=? AND alias_sha256=?
                ORDER BY job_id LIMIT ?''',(owner_scope,ref,MAX_CHOICES+1)).fetchall()
        ids=[x[0] for x in ids]
        if any(not _job(x) for x in ids):raise ValueError('invalid_stored_job_id')
        if len(ids)!=1:return ids,[]
        rows=con.execute('''SELECT alias_sha256,revision,request_sha256,result_sha256,evidence_sha256
            FROM continuation_refs_v1 WHERE owner_scope=? AND job_id=? ORDER BY revision LIMIT ?''',
            (owner_scope,ids[0],MAX_REVISIONS+1)).fetchall()
        if not rows or len(rows)>MAX_REVISIONS:return ids,[]
        refs=[]
        for expected,(alias,revision,request,result,evidence) in enumerate(rows,1):
            if (not _sha(alias) or alias!=rows[0][0] or request!=rows[0][2] or revision!=expected):
                raise ValueError('corrupt_history')
            refs.append(_receipt(dict(jobId=ids[0],revision=revision,state='done',requestSha256=request,
                                      resultSha256=result,evidenceSha256=evidence)))
        return ids,refs
    finally:
        # The host must supply a dedicated connection with no outer transaction.
        # Do not commit or mutate any task, approval or queue state.
        con.rollback()


def propose_continuation(con,owner_scope,text,verify_owned):
    """Resolve exact owner job ID/alias or ask for an ID; no fuzzy matching.

    The returned proposal is internal and digest-only. The relay may display
    the state/owned candidate IDs; it must not echo result refs or raw history.
    `pending_approval` marks a *candidate* for local intake, not an existing job.
    """
    _owner(owner_scope);kind,ref=_parse(text)
    if kind not in ('job','alias'):return _result(kind)
    try:ids,refs=_snapshot(con,owner_scope,kind,ref)
    except (sqlite3.Error,ValueError,TypeError):return _result('unverified')
    if not ids:return _result('not_found')
    if len(ids)>1:
        try:
            for job_id in ids:
                _,candidate_refs=_snapshot(con,owner_scope,'job',job_id)
                if not candidate_refs or not all(_trusted(verify_owned,row) for row in candidate_refs):
                    return _result('unverified')
        except (sqlite3.Error,ValueError,TypeError):return _result('unverified')
        return _result('ambiguous',choices=ids[:MAX_CHOICES],more=len(ids)>MAX_CHOICES)
    if not refs or not all(_trusted(verify_owned,row) for row in refs):return _result('unverified')
    last=refs[-1];proposal={'kind':'continue_verified_job','sourceJobId':ids[0],
        'sourceRevision':last['revision'],'resultRefs':refs[-MAX_PROPOSAL_REFS:],
        'historyTruncated':len(refs)>MAX_PROPOSAL_REFS}
    proposal['proposalSha256']=_proposal_digest(owner_scope,proposal)
    return _result('pending_approval',proposal)


def recheck_continuation(con,owner_scope,proposal,verify_owned):
    """Check exact current proposal immediately before separate safe local intake.

    True is a read-only integrity check, never approval. The host must then use
    its existing idempotent pending-approval creation gate and usual constraints.
    """
    _owner(owner_scope)
    fields={'kind','sourceJobId','sourceRevision','resultRefs','historyTruncated','proposalSha256'}
    if (type(proposal) is not dict or set(proposal)!=fields or proposal['kind']!='continue_verified_job'
            or not _job(proposal['sourceJobId']) or type(proposal['sourceRevision']) is not int
            or not 1<=proposal['sourceRevision']<=MAX_REVISIONS or type(proposal['historyTruncated']) is not bool
            or type(proposal['resultRefs']) is not list or not 1<=len(proposal['resultRefs'])<=MAX_PROPOSAL_REFS
            or not _sha(proposal['proposalSha256'])):return False
    try:
        for row in proposal['resultRefs']:_receipt(row)
        fresh=propose_continuation(con,owner_scope,'/continue '+str(proposal['sourceJobId']),verify_owned)
        return fresh['state']=='pending_approval' and fresh['proposal']==proposal
    except (ValueError,TypeError):return False
