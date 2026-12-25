import ast
import io
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

class SearchLoggingTest(unittest.TestCase):
    def test_search_query_does_not_enter_server_access_log(self):
        path=Path(__file__).resolve().parents[1]/'server'/'app.py'
        node=next(n for n in ast.walk(ast.parse(path.read_text())) if isinstance(n,ast.FunctionDef) and n.name=='_log')
        output=io.StringIO()
        ns={'sys':SimpleNamespace(stderr=output),'time':time,'CONVERSATION_SEARCH_PATH':'/api/conversations/search'}
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),'exec'),ns)
        fixture=SimpleNamespace(command='GET',path='/api/conversations/search?q=synthetic_private_phrase&role=user')
        ns['_log'](fixture,200,10)
        self.assertIn('GET /api/conversations/search -> 200',output.getvalue())
        self.assertNotIn('synthetic_private_phrase',output.getvalue())

if __name__=='__main__': unittest.main()
