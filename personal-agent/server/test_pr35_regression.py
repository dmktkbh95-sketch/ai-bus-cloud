import json
import sqlite3
import unittest
import memory
import tools

class IntegrationRegression(unittest.TestCase):
    def test_backup_and_recent_limits(self):
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.row_factory = sqlite3.Row
        con.execute("""CREATE TABLE memories(id INTEGER PRIMARY KEY, body TEXT NOT NULL UNIQUE,
            scope TEXT NOT NULL, source TEXT NOT NULL, consent INTEGER NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
        for i in range(255):
            memory.add(con, f"note-{i}", consent=int(i % 2 == 0))
        con.execute("UPDATE memories SET created_at='2026-12-08T00:00:00Z'")
        rows = memory.list_for_backup(con)
        self.assertEqual(len(rows),255)
        self.assertEqual({r["body"] for r in rows},{f"note-{i}" for i in range(255)})
        self.assertEqual([r["id"] for r in rows],list(range(255,0,-1)))
        self.assertEqual(len(memory.list_recent(con)),50)
        self.assertEqual(len(memory.list_recent(con,500)),200)
        approved=memory.list_recent(con,500,only_approved=True)
        self.assertEqual(len(approved),128)
        self.assertTrue(all(r["consent"]==1 for r in approved))
    def test_invalid_due_at(self):
        for value in (123,True,[],{},None):
            with self.subTest(value=value):
                self.assertEqual(tools.validate("create_task",{"text":"task","due_at":value}),(None,"invalid_due_at"))
    def test_valid_due_at(self):
        for args in ({"text":"task"},{"text":"task","due_at":"내일 오후 3시"},{"text":"task","due_at":"2026-12-08T15:00:00+09:00"}):
            with self.subTest(args=args):
                self.assertEqual(tools.validate("create_task",args),(args,None))
    def test_parser_rejects_invalid(self):
        raw="일정 " + "<tool_call>"+json.dumps({"tool":"create_task","arguments":{"text":"task","due_at":123}})+"</tool_call>"
        result=tools.parse(raw)
        self.assertEqual(result["calls"],[])
        self.assertEqual(result["cleaned"],raw)
        self.assertIn({"name":"create_task","reason":"invalid_due_at"},result["ignored"])
    def test_parser_accepts_valid(self):
        args={"text":"task","due_at":"내일 오후 3시"}
        raw="<tool_call>"+json.dumps({"tool":"create_task","arguments":args})+"</tool_call>"
        self.assertEqual(tools.parse(raw)["calls"],[{"name":"create_task","arguments":args}])
    def test_mutating_tool_requires_approval_metadata(self):
        spec=next(s for s in tools.specs() if s["name"]=="create_task")
        self.assertIs(spec["requiresApproval"],True)
        self.assertIn("create_task",tools.MUTATING_TOOLS)

if __name__=="__main__":
    unittest.main()
