import unittest
from opportunity_selector import choose,rank
def item(**kwargs):
    d=dict(id="I-1",title="test",state="ready",dependency_ready=True,cost_krw=0,external_action=False,evidence="verified",next="test",impact=5,confidence=5,urgency=5,effort=2)
    d.update(kwargs);return d
class OpportunityTest(unittest.TestCase):
    def test_score(self): self.assertEqual(choose([item()])["score"],33)
    def test_no_cost_unknown_or_paid(self):
        for cost in (None,1,False):
            self.assertIsNone(choose([item(cost_krw=cost)]))
    def test_no_external_action(self): self.assertIsNone(choose([item(external_action=True)]))
    def test_blocked(self): self.assertIsNone(choose([item(state="blocked"),item(id="I-2",dependency_ready=False)]))
    def test_duplicate(self): self.assertEqual(len(rank([item(),item()])),1)
    def test_active_limit(self): self.assertIsNone(choose([item()],active=2))
    def test_existing(self): self.assertIsNone(choose([item()],existing_ids=["I-1"]))
    def test_missing_evidence(self): self.assertIsNone(choose([item(evidence="")]))
    def test_stable_order(self): self.assertEqual(choose([item(id="B"),item(id="A")])["id"],"A")
