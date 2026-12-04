import unittest
from agenda_engine import scan,read
class AgendaTests(unittest.TestCase):
    def setUp(self):
        self.d=read("dashboard/discussions.json");self.b=read("RELEASE_BACKLOG.json");self.q=read("EXECUTIVE_QUEUE.json");self.o=read("RELEASE_OBSERVATIONS.json")
    def run_scan(self):
        return scan(self.d,self.b,self.q,self.o)
    def test_real_gaps(self):
        x=self.run_scan();self.assertIn("CAREER",x["idle_existing_teams"]);self.assertIn("AG-EXECUTION",[a["id"] for a in x["agendas"]])
    def test_no_duplicate_agendas(self):
        x=self.run_scan();self.assertEqual(len(x["agendas"]),len({a["id"] for a in x["agendas"]}))
    def test_closed_release_not_reopened(self):
        next(x for x in self.b["items"] if x["id"]=="REL-03")["state"]="done"
        self.assertNotIn("AG-HEARTBEAT",[a["id"] for a in self.run_scan()["agendas"]])
    def test_heartbeat_evidence_suppresses_incident(self):
        self.b["evidence"]["heartbeat_verified"]=True
        self.assertNotIn("AG-HEARTBEAT",[a["id"] for a in self.run_scan()["agendas"]])
    def test_blocked_dependency_not_selected(self):
        x=self.run_scan();self.assertNotEqual(x["selected_agenda"],"AG-ROOMS")
    def test_no_model_calls(self):
        self.assertEqual(self.run_scan()["model_calls"],0)
