import ast, pathlib,sqlite3,sys,unittest
from contextlib import closing
from types import SimpleNamespace
ROOT=pathlib.Path(__file__).parent
SERVER=ROOT/'personal-agent/server'
sys.path.insert(0,str(SERVER))
import owned_conversation_history as h

class History(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.owner='token_1234567890abcdef'
        self.db.executescript('CREATE TABLE conversations(id TEXT,owner TEXT,title TEXT,updated_at TEXT);CREATE TABLE messages(id INTEGER PRIMARY KEY,conversation_id TEXT,role TEXT,content TEXT,created_at TEXT);')
        self.db.executemany('INSERT INTO conversations VALUES (?,?,?,?)',[
            ('mine',self.owner,'title','2026-01-02'),('other','token_aaaaaaaaaaaaaaaa','other private','2026-01-03'),
            ('legacy','local','legacy private','2026-01-03'),('empty',self.owner,'empty','2026-01-01')])
        self.db.executemany('INSERT INTO messages VALUES (?,?,?,?,?)',[(i,'mine','user' if i%2 else 'assistant','a'*1100 if i==25 else f'message {i}','t') for i in range(1,26)])
        self.db.executemany('INSERT INTO messages VALUES (?,?,?,?,?)',[(30,'other','user','do not leak','t'),(31,'legacy','user','do not leak legacy','t'),(32,'mine','system','hidden system','t')])
        self.db.commit()
    def test_exact_owner_list(self):
        r=h.list_history(self.db,self.owner)
        self.assertEqual([x['id'] for x in r],['mine','empty'])
        self.assertNotIn('private',str(r))
        self.assertEqual(r[0]['title'],'message 1')
        with self.assertRaises(ValueError):h.list_history(self.db,'local')
    def test_page_limit_order_and_cursor(self):
        p=h.read_page(self.db,self.owner,{'conversationId':'mine','before':None})
        self.assertEqual([x['messageId'] for x in p['messages']],list(range(6,26)))
        self.assertEqual(p['nextBefore'],6)
        self.assertEqual(len(p['messages'][-1]['content']),1000);self.assertTrue(p['messages'][-1]['truncated'])
        q=h.read_page(self.db,self.owner,{'conversationId':'mine','before':p['nextBefore']})
        self.assertEqual([x['messageId'] for x in q['messages']],list(range(1,6)));self.assertIsNone(q['nextBefore'])
    def test_other_and_legacy_never_read(self):
        for rid in ('other','legacy','missing'):
            self.assertIsNone(h.read_page(self.db,self.owner,{'conversationId':rid,'before':None}))
        self.assertEqual(h.read_page(self.db,self.owner,{'conversationId':'empty','before':None})['messages'],[])
        for before in (True,-1,0,2**53,1.4):
            with self.assertRaises(ValueError):h.read_page(self.db,self.owner,{'conversationId':'mine','before':before})
    def test_authentication_route_and_handler(self):
        wanted={'_handle_owned_history_list','_handle_owned_history_page'}
        source=SERVER/'app.py';tree=ast.parse(source.read_text());nodes=[n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name in wanted]
        self.assertEqual({n.name for n in nodes},wanted)
        ns={'auth_token':lambda:'','closing':closing,'sqlite3':sqlite3,'connect':lambda:self.fail('anonymous database read'),'conversation_owner':lambda:self.owner}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),ns)
        for name in wanted:
            calls=[];obj=SimpleNamespace(_error=lambda status,*a,**kw:calls.append(status))
            ns[name](obj);self.assertEqual(calls,[403])
        def connect():
            con=sqlite3.connect(':memory:')
            self.db.backup(con)
            return con
        ns.update(auth_token=lambda:'fixture',connect=connect)
        for name,payload,expected in (('_handle_owned_history_list',None,200),
                                     ('_handle_owned_history_page',{'conversationId':'mine','before':None},200),
                                     ('_handle_owned_history_page',{'conversationId':'other','before':None},404),
                                     ('_handle_owned_history_page',{'conversationId':'mine','before':True},400)):
            calls=[]
            obj=SimpleNamespace(_read_json=lambda **_:(payload,None),
                   _json=lambda code,body:calls.append((code,body)),
                   _error=lambda status,*a,**kw:calls.append((status,kw)))
            ns[name](obj)
            self.assertEqual(calls[0][0],expected)
            self.assertNotIn('do not leak',str(calls))
        # Both method routes appear behind the normal _require_auth gate.
        for n in ast.walk(tree):
            if isinstance(n,ast.FunctionDef) and n.name in ('do_GET','do_POST'):
                body=ast.unparse(n)
                self.assertLess(body.index('_require_auth'),body.index('/api/conversations/history'))

if __name__=='__main__':unittest.main()

class BrowserHistory(unittest.TestCase):
    def test_client(self):
        import subprocess
        cmd=['node','--test',str(ROOT/'personal-agent/tests/test_owned_history_client.mjs')]
        completed=subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True,timeout=45)
        self.assertEqual(completed.returncode,0,completed.stdout+completed.stderr)
