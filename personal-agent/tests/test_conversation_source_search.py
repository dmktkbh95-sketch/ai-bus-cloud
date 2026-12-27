"""Real conversation search handler with synthetic SQLite only; no runtime startup."""
import ast
import sqlite3
import re
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from types import SimpleNamespace

SOURCE=Path(__file__).resolve().parents[1]/'server'/'app.py'

class SourceSearchTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/'fixture.sqlite'
        self.owner='token_fixture'
        def connect():
            db=sqlite3.connect(self.path); db.row_factory=sqlite3.Row; return db
        with closing(connect()) as db, db:
            db.executescript('CREATE TABLE conversations(id TEXT PRIMARY KEY, owner TEXT, title TEXT); CREATE TABLE messages(id INTEGER PRIMARY KEY, conversation_id TEXT, role TEXT, content TEXT, created_at TEXT);')
            db.executemany('INSERT INTO conversations VALUES(?,?,?)', [('a',self.owner,'mine'),('b','token_other','other'),('c','local','legacy')])
            db.executemany('INSERT INTO messages VALUES(?,?,?,?,?)',[
                (1,'a','user','프로젝트 100% 일정','t1'),
                (2,'a','assistant','프로젝트 완료 claim','t2'),
                (3,'b','user','프로젝트 다른 사람','t3'),
                (4,'c','user','프로젝트 과거 미확인 소유','t4'),
                (5,'a','user','프로젝트 100X 일정','t5')])
        wanted={'owned_conversation_clause','like_pattern','match_snippet','search_messages','_handle_conversation_search','read_conversation_source','_handle_conversation_source'}
        tree=ast.parse(SOURCE.read_text())
        nodes=[n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name in wanted]
        self.assertEqual({n.name for n in nodes},wanted)
        self.ns={'conversation_owner':lambda:self.owner,'connect':connect,'closing':closing,'sqlite3':sqlite3,'parse_qs':parse_qs,'re':re,'CONVERSATION_ID_OK':re.compile(r'^[A-Za-z0-9_-]{1,64}$')}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(SOURCE),'exec'),self.ns)

    def request(self,query):
        reply=[]
        fixture=SimpleNamespace(_json=lambda code,body:reply.append((code,body)),
                                _error=lambda status,message,**kw:reply.append((status,kw)),
                                _db_error=lambda *args: self.fail('unexpected SQL error'))
        self.ns['_handle_conversation_search'](fixture,urlparse('/api/conversations/search?'+query))
        return reply[0]

    def test_user_filter_returns_exact_owner_user_sources_only(self):
        code,body=self.request('q=프로젝트&role=user')
        self.assertEqual(code,200)
        self.assertEqual([x['messageId'] for x in body['results']],[5,1])
        self.assertTrue(all(x['role']=='user' and x['conversationId']=='a' for x in body['results']))
        self.assertEqual(body['roleFilter'],'user')

    def test_assistant_filter_never_returns_user_or_other_owner(self):
        code,body=self.request('q=프로젝트&role=assistant')
        self.assertEqual(code,200)
        self.assertEqual([x['messageId'] for x in body['results']],[2])

    def test_existing_unfiltered_contract_unchanged(self):
        code,body=self.request('q=프로젝트')
        self.assertEqual(code,200)
        self.assertEqual([x['messageId'] for x in body['results']],[5,4,2,1])
        self.assertNotIn('roleFilter',body)
        self.assertEqual(self.request('q=&q=프로젝트'), (code,body))

    def test_role_filter_stays_behind_existing_request_auth(self):
        source=ast.parse(SOURCE.read_text())
        node=next(n for n in ast.walk(source) if isinstance(n,ast.FunctionDef) and n.name=='do_GET')
        ns=dict(self.ns, urlparse=urlparse, time=SimpleNamespace(time=lambda:1),
                PERSONA_PATH='/api/persona', CONVERSATIONS_PATH='/api/conversations',
                CONVERSATION_SEARCH_PATH='/api/conversations/search')
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(SOURCE),'exec'),ns)
        calls=[]
        fixture=SimpleNamespace(path='/api/conversations/search?q=x&role=user',
            _require_auth=lambda:False, _handle_conversation_search=lambda url:calls.append(url.query))
        ns['do_GET'](fixture)
        self.assertEqual(calls,[])
        fixture._require_auth=lambda:True
        ns['do_GET'](fixture)
        self.assertEqual(calls,['q=x&role=user'])

    def source(self,query):
        reply=[]
        fixture=SimpleNamespace(_json=lambda code,body,**kw:reply.append((code,body)),
                                _error=lambda status,message,**kw:reply.append((status,kw)),
                                _db_error=lambda *args: self.fail('unexpected SQL error'))
        self.ns['_handle_conversation_source'](fixture,urlparse('/api/conversations/source?'+query))
        return reply[0]

    def test_source_detail_exact_owner_role_and_message(self):
        code,body=self.source('conversationId=a&messageId=1&role=user')
        self.assertEqual(code,200)
        self.assertEqual(body['source'],dict(conversationId='a',messageId=1,role='user',
            content='프로젝트 100% 일정',createdAt='t1',truncated=False))
        for q in ('conversationId=b&messageId=3&role=user',
                  'conversationId=c&messageId=4&role=user',
                  'conversationId=a&messageId=2&role=user',
                  'conversationId=a&messageId=3&role=user',
                  'conversationId=a&messageId=999&role=user'):
            self.assertEqual(self.source(q)[0],404)

    def test_source_detail_bounded_and_invalid_params(self):
        with closing(self.ns['connect']()) as con, con:
            con.execute("UPDATE messages SET content=? WHERE id=1",('가'*8100,))
        code,body=self.source('conversationId=a&messageId=1&role=user')
        self.assertEqual(code,200)
        self.assertEqual(len(body['source']['content']),8000)
        self.assertIs(body['source']['truncated'],True)
        for q in ('conversationId=a&messageId=0&role=user',
                  'conversationId=a&messageId=9007199254740992&role=user',
                  'conversationId=a&messageId=1&messageId=2&role=user',
                  'conversationId=a&messageId=1&role=user&role=assistant',
                  'conversationId=a&messageId=1&role=unknown',
                  'conversationId=a&messageId=1&role=user&q=x'):
            self.assertEqual(self.source(q)[0],400)

    def test_source_detail_route_is_behind_existing_auth(self):
        source=ast.parse(SOURCE.read_text())
        node=next(n for n in ast.walk(source) if isinstance(n,ast.FunctionDef) and n.name=='do_GET')
        ns=dict(self.ns,urlparse=urlparse,time=SimpleNamespace(time=lambda:1),
                PERSONA_PATH='/api/persona',CONVERSATIONS_PATH='/api/conversations',
                CONVERSATION_SEARCH_PATH='/api/conversations/search')
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(SOURCE),'exec'),ns)
        calls=[]
        fixture=SimpleNamespace(path='/api/conversations/source?conversationId=a&messageId=1&role=user',
            _require_auth=lambda:False,_handle_conversation_source=lambda url:calls.append(url.query))
        ns['do_GET'](fixture)
        self.assertEqual(calls,[])
        fixture._require_auth=lambda:True
        ns['do_GET'](fixture)
        self.assertEqual(calls,['conversationId=a&messageId=1&role=user'])

    def test_filter_literal_percent_and_invalid_values(self):
        code,body=self.request('q=100%25&role=user')
        self.assertEqual(code,200)
        self.assertEqual([x['messageId'] for x in body['results']],[1])
        for suffix in ('role=', 'role=all', 'role=other', 'role=user&role=assistant', 'role=user%27'):
            code,body=self.request('q=프로젝트&'+suffix)
            self.assertEqual((code,body.get('code')),(400,'invalid_role_filter'))

if __name__=='__main__': unittest.main()
