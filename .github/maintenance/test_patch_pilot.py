import copy
import unittest
from unittest.mock import patch
import patch_pilot as m

class Pilot(unittest.TestCase):
    def setUp(self):
        self.old = {"lockfileVersion":3,"packages":{"":{},"node_modules/abc":{"version":"1.2.3","resolved":"old","integrity":"old"}}}
        self.new = copy.deepcopy(self.old)
        self.new["packages"]["node_modules/abc"].update(version="1.2.4",resolved="https://registry.npmjs.org/abc/-/abc-1.2.4.tgz",integrity="sha512-AAAA")
    def test_patch(self):
        self.assertEqual(m.title_patch("chore(deps): bump abc from 1.2.3 to 1.2.4"), ("abc","1.2.3","1.2.4"))
        self.assertTrue(m.lock_patch(self.old,self.new,("abc","1.2.3","1.2.4")))
    def test_major_minor_and_group_denied(self):
        for title in ["chore(deps): bump abc from 1.2.3 to 2.2.3","chore(deps): bump abc from 1.2.3 to 1.3.0","chore(deps): bump abc and def from 1.2.3 to 1.2.4"]: self.assertIsNone(m.title_patch(title))
    def test_extra_changes_denied(self):
        self.new["packages"]["node_modules/abc"]["hasInstallScript"] = True
        self.assertFalse(m.lock_patch(self.old,self.new,("abc","1.2.3","1.2.4")))
    def test_checks_exact_head_and_app(self):
        runs=[dict(name=n,head_sha="a",app={"id":15368},status="completed",conclusion="success") for n in m.CHECKS]
        self.assertTrue(m.checks_pass(runs,"a")); self.assertFalse(m.checks_pass(runs,"b")); runs[0]["conclusion"]="failure"; self.assertFalse(m.checks_pass(runs,"a"))
    def test_untrusted_pr(self):
        self.assertFalse(m.trusted({"state":"open","user":{"login":"dependabot[bot]","id":1}}))
    def test_eligible_exact_head_and_dry_run(self):
        pr={"number":12,"title":"chore(deps): bump abc from 1.2.3 to 1.2.4","changed_files":1,"head":{"sha":"head"},"mergeable_state":"clean"}
        runs=[dict(name=n,head_sha="head",app={"id":15368},status="completed",conclusion="success") for n in m.CHECKS]
        def responses(): return [[{"filename":"package-lock.json","status":"modified"}],{"behind_by":0},{"check_runs":runs,"total_count":2}]
        with patch.object(m,"trusted",return_value=True), patch.object(m,"read_lock",side_effect=[self.old,self.new]), patch.object(m,"api",side_effect=responses()) as api:
            self.assertIn("eligible",m.decide(pr,"base",True)); self.assertEqual(api.call_count,3)
        with patch.object(m,"trusted",return_value=True), patch.object(m,"read_lock",side_effect=[self.old,self.new]), patch.object(m,"api",side_effect=responses()+[{"merged":True,"sha":"merge"}]) as api:
            self.assertEqual(m.decide(pr,"base",False),"merged: merge"); api.assert_called_with("pulls/12/merge",sha="head",merge_method="squash")
    def test_major_never_calls_merge(self):
        with patch.object(m,"trusted",return_value=True), patch.object(m,"api") as api:
            self.assertIn("skip",m.decide({"number":11,"title":"chore(deps): bump abc from 1.2.3 to 2.1.0"},"base",False)); api.assert_not_called()

if __name__ == "__main__": unittest.main()
