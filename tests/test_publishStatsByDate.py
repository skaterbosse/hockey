import importlib.util
import pathlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / 'statsByDate/scripts/publishStatsByDate.py'
spec = importlib.util.spec_from_file_location('publisher', SCRIPT)
p = importlib.util.module_from_spec(spec); spec.loader.exec_module(p)

class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.remote = self.root/'remote.git'; self.a = self.root/'a'; self.b = self.root/'b'
        self.g(self.root,'init','--bare','--initial-branch=main',str(self.remote))
        self.g(self.root,'clone',str(self.remote),str(self.a)); self.config(self.a)
        self.commit(self.a, 'StatsByDate.html','original'); self.g(self.a,'push','origin','main')
        self.g(self.root,'clone','--depth=1',self.remote.as_uri(),str(self.b)); self.config(self.b)
        self.base=self.g(self.b,'rev-parse','HEAD')
        self.data='statsByDate/data/games/Games_2026-12-10.csv'
        self.commit(self.b,self.data,'local data')
    def g(self, root,*args):
        return subprocess.check_output(['git',*args],cwd=root,text=True,stderr=subprocess.PIPE).strip()
    def config(self,root):
        self.g(root,'config','user.name','Test'); self.g(root,'config','user.email','test@example.invalid')
    def commit(self,root,name,value):
        f=root/name; f.parent.mkdir(parents=True,exist_ok=True); f.write_text(value)
        self.g(root,'add','--',name); self.g(root,'commit','-m',name)
    def incoming(self,name,value='remote'):
        self.commit(self.a,name,value); self.g(self.a,'push','origin','main')
    def remote_head(self): return self.g(self.remote,'rev-parse','main')
    def blocked(self,name):
        self.incoming(name); head=self.remote_head()
        with self.assertRaises(RuntimeError): p.push_with_retry(self.b,self.base)
        self.assertEqual(head,self.remote_head())
    def test_R1_normal(self):
        p.push_with_retry(self.b,self.base); self.assertEqual(self.remote_head(),self.g(self.b,'rev-parse','HEAD'))
    def test_R2_html(self):
        self.incoming('StatsByDate.html'); p.push_with_retry(self.b,self.base)
        self.assertEqual((self.b/'StatsByDate.html').read_text(),'remote')
        self.assertEqual((self.b/self.data).read_text(),'local data')
    def test_R3_multiple(self):
        self.incoming('index.html'); self.incoming('StatsByDate.html'); p.push_with_retry(self.b,self.base)
        self.assertEqual((self.b/'index.html').read_text(),'remote')
    def test_R4_data(self): self.blocked(self.data)
    def test_R5_registry(self): self.blocked('statsByDate/data/players/SWE_players.csv')
    def test_R6_schedule(self): self.blocked('statsByDate/data/updateSchedule.json')
    def test_R7_limit(self):
        real=subprocess.run; count=0
        def run(args,**kw):
            nonlocal count
            if args[:2]==['git','push']:
                count+=1
                return subprocess.CompletedProcess(args,1,'!\tHEAD:refs/heads/main\t[rejected] (fetch first)\n','')
            return real(args,**kw)
        self.incoming('index.html')
        with patch.object(p.subprocess,'run',side_effect=run):
            with self.assertRaises(RuntimeError): p.push_with_retry(self.b,self.base)
        self.assertEqual(count,3)
    def test_R8_permission(self):
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'','403')) as run:
            with self.assertRaises(RuntimeError): p.push_with_retry(self.b,self.base)
            self.assertEqual(run.call_count,1)
    def test_R9_no_capture(self):
        with self.assertRaisesRegex(RuntimeError,'exit code'): p.git(self.b,'not-a-command',capture=False)
    def test_R10_dry_run(self):
        self.g(self.b,'reset','--hard',self.base)
        for day in ('09','10'):
            f=self.b/f'statsByDate/data/games/Games_2026-12-{day}.csv'; f.parent.mkdir(parents=True,exist_ok=True); f.write_text('League;GameID\n')
        before=self.g(self.b,'status','--porcelain'); head=self.remote_head()
        with patch('sys.argv',[str(SCRIPT),'--repo-dir',str(self.b),'--date','2026-12-10','--dry-run','--commit','--push']): self.assertEqual(p.main(),0)
        self.assertEqual(before,self.g(self.b,'status','--porcelain')); self.assertEqual(head,self.remote_head())
    def test_R11_daily(self):
        self.g(self.b,'reset','--hard',self.base)
        old='statsByDate/data/games/Games_2026-12-01.csv'; self.commit(self.b,old,'League;GameID\n'); self.g(self.b,'push','origin','main')
        for day in range(9,17):
            f=self.b/f'statsByDate/data/games/Games_2026-12-{day:02}.csv'; f.write_text('League;GameID\n')
        with patch('sys.argv',[str(SCRIPT),'--repo-dir',str(self.b),'--date','2026-12-10','--mode','daily','--commit','--push']): self.assertEqual(p.main(),0)
        self.assertTrue((self.b/old).exists()); self.assertNotIn(old,self.g(self.b,'ls-files'))
    def test_R12_script(self): self.blocked('statsByDate/scripts/getGamePlayerStats.py')
    def test_R13_rebase_failure(self):
        self.incoming('index.html'); head=self.g(self.b,'rev-parse','HEAD'); real=p.git
        def git(root,*args,**kw):
            if args[:2]==('rebase','--onto'): raise RuntimeError('simulated rebase failure')
            if args==('rebase','--abort'): return ''
            return real(root,*args,**kw)
        with patch.object(p,'git',side_effect=git) as mocked:
            with self.assertRaises(RuntimeError): p.push_with_retry(self.b,self.base)
            mocked.assert_any_call(self.b,'rebase','--abort')
        self.assertEqual(head,self.g(self.b,'rev-parse','HEAD'))
    def test_R14_workflow(self): self.blocked('.github/workflows/StatsByDate.yml')
    def test_R15_reverted_data(self):
        self.incoming(self.data); self.g(self.a,'revert','--no-edit','HEAD'); self.g(self.a,'push','origin','main')
        with self.assertRaises(RuntimeError): p.push_with_retry(self.b,self.base)

if __name__=='__main__': unittest.main(verbosity=2)
