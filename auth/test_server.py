import crypt, http.client, http.server, tempfile, threading, unittest, json, socket
from route_store import RouteStore, Conflict, routing_payload
from pathlib import Path
from unittest.mock import patch, MagicMock
import server

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = Path(self.tmp.name)
        for name in ('login.html','login.css','login.js','status.html','favicon.png'):
            (p/name).write_bytes((Path(__file__).parent/name).read_bytes())
        (p/'panel.js').write_text('')
        (p/'panel.html').write_text('<span class="preview-badge">Preview mode</span>')
        server.PAGE = p; server.SESSIONS.clear(); server.FAILURES.clear()
        self.s = server.Server(('127.0.0.1',0),'example.test:9080',crypt.crypt('test-only-password',crypt.mksalt(crypt.METHOD_SHA512)),state_dir=p, apply_socket=p/"apply.sock", active_path=p/"active.json", network_path=p/"settings.json")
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
    def test_apply_requires_password_and_current_revision(self):
        h={'Origin':'https://example.test:9080','Content-Type':'application/json'}
        self.assertEqual(self.req('POST','/api/apply-test','{}',h)[0],401)
        _, headers, _ = self.req('POST','/login','username=admin&password=test-only-password',{'Origin':h['Origin'],'Content-Type':'application/x-www-form-urlencoded'})
        h['Cookie']=headers['Set-Cookie'].split(';',1)[0]
        data, revision=self.s.store.get()
        def post(password,rev):
            return self.req('POST','/api/apply-test',json.dumps(dict(password=password,revision=rev)),h)
        self.assertEqual(post('wrong',revision)[0],403)
        self.assertEqual(post('test-only-password','outdated')[0],409)
        # The local sandbox does not permit AF_UNIX sockets. Mock only the
        # socket client while exercising the real HTTP authentication path.
        fake=MagicMock()
        conn=fake.socket.return_value.__enter__.return_value
        conn.recv.side_effect=[b'{"ok":true,"message":"applied"}',b'']
        with patch.object(server,'socket',fake):
            self.assertEqual(post('test-only-password',revision)[0],200)
        conn.connect.assert_called_once_with(str(self.s.apply_socket))
        conn.sendall.assert_called_once_with(data)
        conn.shutdown.assert_called_once_with(fake.SHUT_WR)
    def test_web_network_settings_require_existing_password(self):
        raw={'bind_ip':'10.0.0.1','trusted_cidr':'10.0.0.0/24'}
        self.s.network_path.write_text(json.dumps(raw))
        h={'Origin':'https://example.test:9080','Content-Type':'application/json'}
        self.assertEqual(self.req('GET','/api/network')[0],401)
        self.assertEqual(self.req('POST','/api/network','{}',h)[0],401)
        _, headers, _=self.req('POST','/login','username=admin&password=test-only-password',{'Origin':h['Origin'],'Content-Type':'application/x-www-form-urlencoded'})
        h['Cookie']=headers['Set-Cookie'].split(';',1)[0]
        code,_,body=self.req('GET','/api/network',headers=h)
        self.assertEqual(code,200)
        settings=json.loads(body)
        self.assertEqual(settings['bind_ip'],raw['bind_ip'])
        data={**settings,'trusted_cidr':'10.0.0.0/25','password':'wrong'}
        self.assertEqual(self.req('POST','/api/network',json.dumps(data),h)[0],403)
        fake=MagicMock()
        conn=fake.socket.return_value.__enter__.return_value
        conn.recv.side_effect=[b'{"ok":true,"message":"saved"}',b'']
        data['password']='test-only-password'
        with patch.object(server,'socket',fake):
            self.assertEqual(self.req('POST','/api/network',json.dumps(data),h)[0],200)
        payload=json.loads(conn.sendall.call_args.args[0])
        self.assertEqual(payload,{'network':{'bind_ip':'10.0.0.1','trusted_cidr':'10.0.0.0/25'},'revision':settings['revision']})
    def test_grouped_route_save_preview_and_apply(self):
        h={'Origin':'https://example.test:9080','Content-Type':'application/json'}
        _, headers, _=self.req('POST','/login','username=admin&password=test-only-password',{'Origin':h['Origin'],'Content-Type':'application/x-www-form-urlencoded'})
        h['Cookie']=headers['Set-Cookie'].split(';',1)[0]
        _, revision=self.s.store.get(); h['If-Match']=revision
        r=dict(host='example.test',address='10.0.0.5',http_port=80,https_port=443,enabled=True)
        raw={'version':1,'routes':[r],'groups':[{'name':'Example','hosts':['example.test']}]}
        data=json.dumps(raw)
        with patch.object(server.Handler,'backend',return_value=(200,b'validated')) as backend:
            code,headers,body=self.req('POST','/api/routes',data,h)
            self.assertEqual(code,200);self.assertEqual(json.loads(body),raw)
            self.assertEqual(json.loads(backend.call_args.args[2]),{'version':1,'routes':[r]})
            self.assertEqual(self.req('POST','/api/preview',data,h)[0],200)
            self.assertEqual(json.loads(backend.call_args.args[2]),{'version':1,'routes':[r]})
            bad={**raw,'groups':[{'name':'Example','hosts':['missing.test']}]}
            self.assertEqual(self.req('POST','/api/routes',json.dumps(bad),h)[0],422)
        self.assertEqual(json.loads(self.req('GET','/api/routes',headers=h)[2]),raw)
        fake=MagicMock();conn=fake.socket.return_value.__enter__.return_value
        conn.recv.side_effect=[b'{"ok":true,"message":"applied"}',b'']
        with patch.object(server,'socket',fake):
            self.assertEqual(self.req('POST','/api/apply-test',json.dumps({'password':'test-only-password','revision':headers['ETag']}),h)[0],200)
        self.assertEqual(json.loads(conn.sendall.call_args.args[0]),{'version':1,'routes':[r]})
    def test_read_only_overview_displays_grouped_and_pending_domains(self):
        r=dict(host='demo.example.test',address='10.0.0.5',http_port=80,https_port=443,enabled=True)
        s=dict(r,host='second.example.test',enabled=False)
        t=dict(r,host='third.example.test',http_port=8080)
        data={'version':1,'routes':[r,s,t],'groups':[{'name':'Example <team>','hosts':[r['host'],s['host']]}]}
        _,revision=self.s.store.get()
        self.s.store.put_validated(json.dumps(data).encode(),revision)
        self.s.active_path.write_text(json.dumps({'routes':[r,dict(t,http_port=80)],'bind_ip':'10.0.0.1','trusted_cidr':'10.0.0.0/24'}))
        code,_,body=self.req('GET','/')
        self.assertEqual(code,200)
        for token in (b'Example &lt;team&gt;',b'demo.example.test',b'second.example.test',b'third.example.test',b'Ungrouped',b'Matches last apply',b'Not applied',b'Pending changes',b'Disabled'):
            self.assertIn(token,body)
        self.assertNotIn(b'Example <team>',body)
        self.assertEqual(self.req('GET','/api/routes')[0],401)
        self.assertNotIn(b'<!--DRAFT_ROUTES-->',body)

    def test_public_apply_password_revision_and_payload(self):
        h={'Origin':'https://example.test:9080','Content-Type':'application/json'}
        self.assertEqual(self.req('POST','/api/apply-public','{}',h)[0],401)
        _, headers, _=self.req('POST','/login','username=admin&password=test-only-password',{'Origin':h['Origin'],'Content-Type':'application/x-www-form-urlencoded'})
        h['Cookie']=headers['Set-Cookie'].split(';',1)[0]
        _,revision=self.s.store.get()
        def post(password,rev):
            return self.req('POST','/api/apply-public',json.dumps({'password':password,'revision':rev}),h)
        self.assertEqual(post('wrong',revision)[0],403)
        self.assertEqual(post('test-only-password','old')[0],409)
        fake=MagicMock();conn=fake.socket.return_value.__enter__.return_value
        conn.recv.side_effect=[b'{"ok":true,"message":"applied"}',b'']
        with patch.object(server,'socket',fake):
            self.assertEqual(post('test-only-password',revision)[0],200)
        self.assertEqual(json.loads(conn.sendall.call_args.args[0]),{'public_routes':{'version':1,'routes':[]}})
    def test_rate_limit(self):
        h={'Origin':'https://example.test:9080','Content-Type':'application/x-www-form-urlencoded'}
        for _ in range(8): self.assertEqual(self.req('POST','/login','username=admin&password=bad',h)[0],401)
        self.assertEqual(self.req('POST','/login','username=admin&password=test-only-password',h)[0],429)

class StoreTests(unittest.TestCase):
    def test_atomic_persistence_conflict_and_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            s=RouteStore(folder); original, revision=s.get()
            changed=b'{"version":1,"routes":[{"host":"example.test"}]}'
            new=s.put_validated(changed,revision)
            self.assertEqual(RouteStore(folder).get(),(changed,new))
            self.assertEqual((Path(folder)/'routes.previous.json').read_bytes(), original)
            with self.assertRaises(Conflict): s.put_validated(original,revision)
            self.assertEqual(s.get(),(changed,new))
            self.assertEqual((Path(folder)/'routes.json').stat().st_mode & 0o777,0o600)

    def test_api_auth_validation_and_revision(self):
        class MockBlood(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                data=self.rfile.read(int(self.headers['Content-Length']))
                code=200 if data.startswith(b'{"version":1,"routes":') else 422
                self.send_response(code);self.end_headers();self.wfile.write(b'validated' if code==200 else b'invalid')
            def log_message(self,*args): pass
        backend=http.server.HTTPServer(('127.0.0.1',0),MockBlood)
        worker=threading.Thread(target=backend.serve_forever,daemon=True);worker.start()
        try:
            a=AuthTests();a.setUp()
            try:
                a.s.backend_port=backend.server_port
                self.assertEqual(a.req('GET','/api/routes')[0],401)
                h={'Origin':'https://example.test:9080','Content-Type':'application/x-www-form-urlencoded'}
                code,hd,_=a.req('POST','/login','username=admin&password=test-only-password',h);self.assertEqual(code,303)
                h={'Cookie':hd['Set-Cookie'].split(';',1)[0],'Origin':'https://example.test:9080','Content-Type':'application/json'}
                code,hd,_=a.req('GET','/api/routes',headers=h);self.assertEqual(code,200);h['If-Match']=hd['ETag']
                self.assertEqual(a.req('POST','/api/routes','{}',h)[0],422)
                body='{"version":1,"routes":[{"host":"example.test"}]}'
                self.assertEqual(a.req('POST','/api/routes',body,h)[0],200)
                self.assertEqual(a.req('POST','/api/routes','{"version":1,"routes":[]}',h)[0],409)
                self.assertEqual(a.req('GET','/api/routes',headers=h)[2],body.encode())
                self.assertIn(b'Saved draft routes',a.req('GET','/')[2])
            finally: a.tearDown()
        finally: backend.shutdown();backend.server_close();worker.join()

if __name__=='__main__': unittest.main()
