import hashlib,json,subprocess,sys,tempfile,unittest
from pathlib import Path
MANAGER=Path(__file__).resolve().parents[1]/"lib/release-state.py"
class Bootstrap(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name); self.state=self.p/'state'; self.jar=self.p/'candidate.jar'; self.jar.write_bytes(b'candidate')
        self.front=self.p/'frontend'; self.front.mkdir(); (self.front/'index.html').write_bytes(b'index')
        (self.front/'.release-inventory.json').write_text(json.dumps({'index.html':hashlib.sha256(b'index').hexdigest()}))
        self.manifest=self.p/'manifest.json'; self.manifest.write_text(json.dumps({'schema_version':4,'commit':'a'*40,'build_number':10,'sha256':hashlib.sha256(b'candidate').hexdigest(),'artifacts':{'frontend':{'sha256':'b'*64}}}))
        self.active=self.p/'app.jar'; self.link=self.p/'current'
    def call(self,*args,ok=True):
        r=subprocess.run([sys.executable,str(MANAGER),'--state-dir',str(self.state),*map(str,args)],capture_output=True,text=True)
        self.assertEqual(r.returncode==0,ok,r.stderr)
    def begin(self,ok=True):
        self.call('bootstrap-begin','--manifest',self.manifest,'--jar',self.jar,'--frontend-dir',self.front,'--active-jar',self.active,'--active-frontend',self.link,ok=ok)
    def activate(self):
        self.active.write_bytes(self.jar.read_bytes()); self.link.symlink_to(self.front)
    def success(self,ok=True):
        self.call('success','--active-jar',self.active,'--active-frontend',self.link,ok=ok)
    def test_success(self):
        self.begin(); self.activate(); self.success(); s=json.loads((self.state/'state.json').read_text()); self.assertIsNone(s['previous']); self.assertIsNone(s['last_known_good']); self.assertFalse((self.state/'pending-deployment.json').exists()); self.begin(ok=False)
    def test_duplicate(self): self.begin(); self.begin(ok=False)
    def test_active_rejected(self): self.activate(); self.begin(ok=False)
    def test_rollback(self): self.begin(); self.call('bootstrap-rollback'); self.assertFalse((self.state/'pending-deployment.json').exists()); self.assertFalse((self.state/'state.json').exists())
    def test_corruption(self): self.begin(); self.activate(); self.active.write_bytes(b'bad'); self.success(ok=False); self.assertTrue((self.state/'pending-deployment.json').exists())
    def test_upgrade(self):
        self.begin(); self.activate(); self.success(); backup=self.p/'backup'; backup.write_bytes(self.active.read_bytes()); self.call('begin','--manifest',self.manifest,'--jar',self.jar,'--backup',backup,'--frontend-dir',self.front,'--active-frontend',self.link); self.call('rollback','--active-jar',self.active,'--active-frontend',self.link)
if __name__=='__main__': unittest.main()
