import copy, json, pathlib, tempfile, unittest, zipfile
from harvest import HERE, build, check_config, safe_path
class Cases(unittest.TestCase):
    config=json.loads((HERE/'sources.lock.json').read_text())
    source=pathlib.Path('/tmp/haru-ux-v2-source')
    def test_unapproved_repository(self):
        c=copy.deepcopy(self.config);c[0]['repo']='outside/anything'
        with self.assertRaises(ValueError):check_config(c)
    def test_executables_and_escape_rejected(self):
        for p in ['../../home.tsx','/tmp/a.ts','build.sh','folder/.ssh/a.tsx','.env','src/x/../d.tsx']:
            self.assertFalse(safe_path(p),p)
    def test_reference_paths_allowed(self):
        for p in ['src/components/chat/ChatInput.svelte','src/screens/(main)/Status.tsx']:
            self.assertTrue(safe_path(p),p)
    def test_unknown_license_rejected(self):
        c=copy.deepcopy(self.config);c[0]['license']='Unspecified'
        with self.assertRaises(ValueError):check_config(c)
    @unittest.skipUnless(source.is_dir(),'reference clones not installed')
    def test_live_baseline_reproducible_without_executing_code(self):
        with tempfile.TemporaryDirectory() as td:
            a=pathlib.Path(td)/'first.zip';b=pathlib.Path(td)/'second.zip'
            p=build(self.config,self.source,a);q=build(self.config,self.source,b)
            self.assertEqual(p['files'],44)
            self.assertEqual(p['source_content_id'],q['source_content_id'])
            self.assertEqual(a.read_bytes(),b.read_bytes())
    @unittest.skipUnless(source.is_dir(),'reference clones not installed')
    def test_changed_license_quarantines_only_that_repo(self):
        c=copy.deepcopy(self.config); target=c[0]['repo'];c[0]['licenses']['LICENSE']='0'*64
        with tempfile.TemporaryDirectory() as td:
            a=pathlib.Path(td)/'check.zip';r=build(c,self.source,a)
            self.assertEqual(next(x['status'] for x in r['sources'] if x['repo']==target),'license_change_requires_review')
            with zipfile.ZipFile(a) as z:self.assertFalse(any(x.startswith('sources/assistant-ui/') for x in z.namelist()))
            self.assertEqual(r['repos'],5)
if __name__=='__main__':unittest.main()
