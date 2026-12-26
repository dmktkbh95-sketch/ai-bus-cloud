"""Explicit, owner-bound goal tracking, not an autonomous task dispatcher.

Only the authenticated owner records milestones and evidence. Completion means
owner-reported, never an independently verified outcome or permission to act.
"""
import json
import re
from datetime import datetime, timezone

OWNER=re.compile(r'token_[0-9a-f]{16}\Z')
ID=re.compile(r'[0-9a-f]{32}\Z')
MAX_GOALS=50
MAX_STEPS=12

class Conflict(ValueError): pass
class Missing(ValueError): pass


def _owner(owner):
    if type(owner) is not str or not OWNER.fullmatch(owner):raise ValueError('authenticated_owner_required')


def _text(value, maximum):
    if (type(value) is not str or not 0<len(value)<=maximum or not value.strip() or
            value!=value.strip() or any(ord(c)<32 or ord(c)==127 for c in value)):
        raise ValueError('invalid_text')
    value.encode('utf-8',errors='strict')
    return value


def _id(value):
    if type(value) is not str or not ID.fullmatch(value):raise ValueError('invalid_goal_id')
    return value


def _exists(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='goal_workspace_v1'").fetchone() is not None


def _schema(con):
    con.execute('''CREATE TABLE IF NOT EXISTS goal_workspace_v1 (
        owner TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL, steps_json TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK(revision>=0), created_at TEXT NOT NULL,
        PRIMARY KEY(owner,id))''')


def _view(row):
    ident,title,raw,revision,created=row
    steps=json.loads(raw)
    first=next((i for i,s in enumerate(steps) if s['evidence'] is None),None)
    return {'id':ident,'title':title,'steps':steps,'revision':revision,'createdAt':created,
            'nextStep':first,'state':'completed' if first is None else 'in_progress',
            'executionAuthorized':False,'independentlyVerified':False}


def _row(con,owner,ident):
    return con.execute('SELECT id,title,steps_json,revision,created_at FROM goal_workspace_v1 WHERE owner=? AND id=?',(owner,ident)).fetchone()


def list_goals(con,owner):
    _owner(owner)
    if not _exists(con):return []
    return [_view(row) for row in con.execute('SELECT id,title,steps_json,revision,created_at FROM goal_workspace_v1 WHERE owner=? ORDER BY created_at DESC,id DESC LIMIT ?', (owner,MAX_GOALS))]


def create_goal(con,owner,payload):
    _owner(owner)
    if type(payload) is not dict or set(payload)!={'requestId','title','steps'}:raise ValueError('invalid_goal')
    ident=_id(payload['requestId']);title=_text(payload['title'],160);raw=payload['steps']
    if type(raw) is not list or not 1<=len(raw)<=MAX_STEPS:raise ValueError('invalid_steps')
    names=[_text(x,200) for x in raw]
    if len(set(names))!=len(names):raise ValueError('duplicate_steps')
    initial=[{'title':x,'evidence':None} for x in names]
    with con:
        con.execute('BEGIN IMMEDIATE');_schema(con)
        existing=_row(con,owner,ident)
        if existing:
            view=_view(existing)
            if view['title']!=title or [s['title'] for s in view['steps']]!=names:raise Conflict('request_id_conflict')
            return view
        count=con.execute('SELECT COUNT(*) FROM goal_workspace_v1 WHERE owner=?',(owner,)).fetchone()[0]
        if count>=MAX_GOALS:raise Conflict('goal_limit')
        now=datetime.now(timezone.utc).isoformat()
        con.execute('INSERT INTO goal_workspace_v1 VALUES(?,?,?,?,?,?)',(owner,ident,title,json.dumps(initial,ensure_ascii=False),0,now))
        return _view(_row(con,owner,ident))


def complete_step(con,owner,payload):
    _owner(owner)
    if type(payload) is not dict or set(payload)!={'goalId','revision','step','evidence'}:raise ValueError('invalid_completion')
    ident=_id(payload['goalId']);revision=payload['revision'];step=payload['step'];evidence=_text(payload['evidence'],500)
    if type(revision) is not int or not 0<=revision<MAX_STEPS or type(step) is not int or not 0<=step<MAX_STEPS:
        raise ValueError('invalid_completion')
    with con:
        con.execute('BEGIN IMMEDIATE')
        if not _exists(con):raise Missing('goal_not_found')
        row=_row(con,owner,ident)
        if not row:raise Missing('goal_not_found')
        view=_view(row)
        if revision!=view['revision'] or step!=view['nextStep']:raise Conflict('stale_or_blocked_step')
        view['steps'][step]['evidence']=evidence
        changed=con.execute('UPDATE goal_workspace_v1 SET steps_json=?,revision=revision+1 WHERE owner=? AND id=? AND revision=?',
            (json.dumps(view['steps'],ensure_ascii=False),owner,ident,revision)).rowcount
        if changed!=1:raise Conflict('stale_revision')
        return _view(_row(con,owner,ident))
