"""Goal workspace: synthetic authenticated owners, no external execution."""
import ast
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
SERVER=Path(__file__).resolve().parents[1]/'server'
sys.path.insert(0,str(SERVER))

class GoalWorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/'goals.db';self.owner='token_0123456789abcdef';self.auth=True
        self.req={'requestId':'a'*32,'title':'가상 목표','steps':['자료 조사','결과 검수']}
        self.source=SERVER/'app.py'
    def call(self,method,payload=None):
        nodes=[n for n in ast.walk(ast.parse(self.source.read_text())) if isinstance(n,ast.FunctionDef) and n.name==method]
        self.assertEqual(len(nodes),1,'route handler missing')
        namespace={'closing':closing,'sqlite3':sqlite3,'connect':lambda:sqlite3.connect(self.db),
                   'conversation_owner':lambda:self.owner,'auth_token':lambda:'fixture' if self.auth else ''}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(self.source),'exec'),namespace)
        result=[];handler=SimpleNamespace(_read_json=lambda **kw:(payload,None),_json=lambda code,body:result.append((code,body)),
                    _error=lambda status,msg,**kw:result.append((status,kw)))
        namespace[method](handler);return result[0]
    def test_explicit_goal_and_dependency_completion(self):
        self.assertEqual(self.call('_handle_goal_list')[1]['goals'],[])
        code,created=self.call('_handle_goal_create',self.req);self.assertEqual(code,201);goal=created['goal']
        self.assertEqual(goal['nextStep'],0);self.assertEqual(goal['revision'],0);self.assertFalse(goal['executionAuthorized'])
        self.assertEqual(self.call('_handle_goal_create',self.req)[1]['goal'],goal)
        self.assertEqual(self.call('_handle_goal_create',{**self.req,'title':'different'})[0],409)
        edit={'goalId':'a'*32,'revision':0,'step':1,'evidence':'확인'}
        self.assertEqual(self.call('_handle_goal_complete_step',edit)[0],409)
        edit['step']=0;code,result=self.call('_handle_goal_complete_step',edit);self.assertEqual(code,200)
        self.assertEqual(result['goal']['nextStep'],1);self.assertEqual(result['goal']['steps'][0]['evidence'],'확인')
        self.assertEqual(self.call('_handle_goal_complete_step',edit)[0],409)
        edit.update(step=1,revision=1,evidence='검수 완료');code,result=self.call('_handle_goal_complete_step',edit)
        self.assertEqual(code,200);self.assertIsNone(result['goal']['nextStep']);self.assertEqual(result['goal']['state'],'completed')
        self.assertFalse(result['goal']['independentlyVerified'])
    def test_auth_owner_and_invalid_requests(self):
        self.call('_handle_goal_create',self.req)
        self.owner='token_1111111111111111';self.assertEqual(self.call('_handle_goal_list')[1]['goals'],[])
        self.assertEqual(self.call('_handle_goal_complete_step',{'goalId':'a'*32,'revision':0,'step':0,'evidence':'x'})[0],404)
        self.auth=False;self.assertEqual(self.call('_handle_goal_list')[0],403)
        self.assertEqual(self.call('_handle_goal_create',self.req)[0],403)
        self.auth=True
        self.assertEqual(self.call('_handle_goal_create',{**self.req,'steps':[]})[0],400)
        self.assertEqual(self.call('_handle_goal_create',{**self.req,'steps':['x','x']})[0],400)
        self.assertEqual(self.call('_handle_goal_create',{**self.req,'other':'no'})[0],400)
        self.assertEqual(self.call('_handle_goal_complete_step',{'goalId':'a'*32,'revision':True,'step':0,'evidence':'x'})[0],400)

if __name__=='__main__':unittest.main()
