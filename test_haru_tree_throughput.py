"""Real Git synthetic first-parent throughput; no published or runtime actions."""
import importlib.util
import pathlib
import subprocess
import sys
import tempfile
import unittest
ROOT=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"haru-tools"))

class TreeThroughput(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.repo=pathlib.Path(self.tmp.name)
        self.git("init","-q");self.git("config","user.name","Synthetic");self.git("config","user.email","synthetic@example.invalid")
        self.write("a");self.base=self.commit("baseline");self.main=self.git("branch","--show-current")
    def git(self,*args):
        return subprocess.check_output(["git",*args],cwd=self.repo,text=True,stderr=subprocess.DEVNULL).strip()
    def write(self,text):(self.repo/"a.txt").write_text(text)
    def commit(self,msg,empty=False):
        self.git("add","a.txt");self.git("commit","-q","--allow-empty","-m",msg);return self.git("rev-parse","HEAD")
    def report(self,base=None,head=None,**kw):
        self.assertIsNotNone(importlib.util.find_spec("tree_throughput"),"missing read-only tree throughput")
        from tree_throughput import report
        return report(self.repo,base or self.base,head or self.git("rev-parse","HEAD"),**kw)
    def test_merge_duplicate_and_revert_separated(self):
        self.git("switch","-qc","feature");self.write("b");feature=self.commit("work");self.git("switch","-q",self.main);self.git("merge","--no-ff","-m","merge",feature)
        self.git("switch","-qc","duplicate");self.commit("same tree");self.git("switch","-q",self.main);self.git("merge","--no-ff","-m","same content","duplicate")
        self.write("a");self.commit("recur")
        r=self.report()
        self.assertEqual(r["merge_commits"],2);self.assertEqual(r["total_first_parent_commits"],3)
        self.assertEqual(r["no_net_content_commits"],1);self.assertEqual(r["new_tree_commits"],1);self.assertEqual(r["revisited_tree_commits"],1)
        self.assertEqual(r["content_changing_commits"],2);self.assertFalse(r["canonical_completion_verified"])
    def test_equal_endpoint_zero(self):
        r=self.report(head=self.base);self.assertEqual(r["total_first_parent_commits"],0);self.assertEqual(r["new_tree_commits"],0)
    def test_unrelated_or_second_parent_rejected(self):
        self.git("switch","-qc","side");self.write("b");side=self.commit("side");self.git("switch","-q",self.main);self.git("merge","--no-ff","-m","merge",side)
        with self.assertRaises(ValueError):self.report(base=side)
        with self.assertRaises(ValueError):self.report(base="not-a-sha")
    def test_bounded_range_rejected_not_truncated(self):
        self.commit("one");self.commit("two")
        with self.assertRaises(ValueError):self.report(max_commits=1)
    def test_empty_direct_commit_not_new_work(self):
        self.commit("empty");r=self.report();self.assertEqual(r["merge_commits"],0);self.assertEqual(r["no_net_content_commits"],1)
        self.assertEqual(r["new_tree_commits"],0)
    def test_report_has_no_author_or_commit_message(self):
        self.commit("SECRET_SYNTHETIC_MESSAGE");r=self.report();self.assertNotIn("SECRET_SYNTHETIC_MESSAGE",str(r));self.assertNotIn("Synthetic",str(r))
