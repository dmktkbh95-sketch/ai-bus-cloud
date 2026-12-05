import unittest
from unittest.mock import Mock
from grounded_reply import present,style_from_text
EVIDENCE={'source':'local_test_schedule','title':'종이 공예 시연','startsAt':'2030-01-02T15:00:00+09:00'}
FOUND={'answer':'found','evidence':EVIDENCE}
class Tests(unittest.TestCase):
    def test_unknown_never_calls_model(self):
        m=Mock()
        self.assertEqual(present({'answer':'unknown','evidence':None},m)['evidence'],None)
        m.assert_not_called()
    def test_model_can_select_style_not_facts(self):
        m=Mock(return_value='{"style":"gentle"}')
        r=present(FOUND,m)
        self.assertEqual((r['label'],r['styleSource'],r['evidence']),('일정이 확인됐어요','model_choice',EVIDENCE))
        m.assert_called_once()
        prompt=m.call_args.args[0]
        self.assertNotIn(EVIDENCE['title'],prompt)
        self.assertNotIn(EVIDENCE['startsAt'],prompt)
    def test_conflicting_title_or_time_from_model_ignored(self):
        for field in ('title','startsAt','action'):
            with self.subTest(field):
                raw='{"style":"gentle","'+field+'":"다른 값"}'
                r=present(FOUND,Mock(return_value=raw))
                self.assertEqual((r['styleSource'],r['evidence']),('server',EVIDENCE))
    def test_provider_timeout_uses_grounded_server_fallback(self):
        m=Mock(side_effect=TimeoutError())
        self.assertEqual(present(FOUND,m)['evidence'],EVIDENCE)
        m.assert_called_once()
    def test_invalid_upstream_evidence_never_calls(self):
        bads=[{**EVIDENCE,'title':''},{**EVIDENCE,'title':'a\n b'},{**EVIDENCE,'title':'a\u202eb'},
              {**EVIDENCE,'startsAt':'2030-01-02T15:00:00'},{**EVIDENCE,'source':'model'},
              {**EVIDENCE,'startsAt':'2030-02-30T12:00:00+09:00'},{**EVIDENCE,'startsAt':None}]
        f=Mock()
        for data in bads:
            self.assertEqual(present({'answer':'found','evidence':data},f)['answer'],'unknown')
        f.assert_not_called()
    def test_duplicate_or_oversize_style_rejected(self):
        for raw in ['{"style":"gentle","style":"compact"}','{"style":[]}',None,' '*100+'{"style":"gentle"}','{"style":"unreviewed"}']:
            self.assertIsNone(style_from_text(raw))
    def test_title_and_offset_kept_exact(self):
        src={**EVIDENCE,'startsAt':'2030-01-02T06:00:00.500000Z'}
        result=present({'answer':'found','evidence':src})
        self.assertEqual(result['evidence'],src)
        self.assertIsNot(result['evidence'],src)
    def test_unknown_even_if_claim_contains_evidence(self):
        m=Mock()
        self.assertEqual(present({'answer':'unknown','evidence':EVIDENCE},m)['answer'],'unknown')
        m.assert_not_called()
if __name__=='__main__': unittest.main(verbosity=2)
