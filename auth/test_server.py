import crypt, http.client, tempfile, threading, unittest
from pathlib import Path
import server

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = Path(self.tmp.name)
        for name in ('login.html','login.css','login.js','status.html','favicon.png'):
            (p/name).write_bytes((Path(__file__).parent/name).read_bytes())
        (p/'panel.html').write_text('<span class="preview-badge">Preview mode</span>')
        server.PAGE = p; server.SESSIONS.clear(); server.FAILURES.clear()
        self.s = server.Server(('127.0.0.1',0),'example.test:9080',crypt.crypt('test-only-password',crypt.mksalt(crypt.METHOD_SHA512)))
        self.t = threading.Thread(target=self.s.serve_forever,daemon=True); self.t.start()
    def tearDown(self):
        self.s.shutdown(); self.s.server_close(); self.t.join(); self.tmp.cleanup()
    def req(self, method, path, body=None, headers=None):
        c=http.client.HTTPConnection('127.0.0.1',self.s.server_port,timeout=3)
        h={'Host':'example.test:9080'}; h.update(headers or {})
        c.request(method,path,body,headers=h); r=c.getresponse(); result=(r.status,dict(r.getheaders()),r.read()); c.close(); return result
    def test_login_logout(self):
        self.assertIn(b'Read-only status',self.req('GET','/')[2])
        code, headers, _ = self.req('GET','/login')
        self.assertEqual(code,200)
        self.assertEqual(headers['Referrer-Policy'],'same-origin')
        h={'Origin':'https://example.test:9080','Content-Type':'application/x-www-form-urlencoded'}
        self.assertEqual(self.req('POST','/login','username=admin&password=bad',h)[0],401)
        code, headers, _ = self.req('POST','/login','username=admin&password=test-only-password',h)
        self.assertEqual(code,303); cookie=headers['Set-Cookie']; self.assertIn('HttpOnly',cookie); self.assertIn('Secure',cookie); self.assertIn('SameSite=Strict',cookie)
        h['Cookie']=cookie.split(';',1)[0]
        self.assertEqual(self.req('GET','/',headers=h)[0],200)
        self.assertEqual(self.req('POST','/logout','',h)[0],303)
        self.assertIn(b'Read-only status',self.req('GET','/',headers=h)[2])
    def test_reject_cross_origin_and_unauthenticated(self):
        self.assertEqual(self.req('GET','/',headers={'Host':'bad.test'})[0],403)
        self.assertEqual(self.req('POST','/login','username=admin&password=test-only-password',{'Origin':'https://bad.test','Content-Type':'application/x-www-form-urlencoded'})[0],403)
        self.assertEqual(self.req('POST','/api/preview','{}',{'Origin':'https://example.test:9080','Content-Type':'application/json'})[0],401)
    def test_rate_limit(self):
        h={'Origin':'https://example.test:9080','Content-Type':'application/x-www-form-urlencoded'}
        for _ in range(8): self.assertEqual(self.req('POST','/login','username=admin&password=bad',h)[0],401)
        self.assertEqual(self.req('POST','/login','username=admin&password=test-only-password',h)[0],429)

if __name__=='__main__': unittest.main()
