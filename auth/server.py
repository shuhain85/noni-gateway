"""LAN preview authentication boundary; no Blood cryptography or live apply."""
import crypt
import hmac
import hashlib
import html
import socket
import json
import http.client
import http.cookies
import http.server
import os
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from route_store import RouteStore, Conflict, routing_payload

COOKIE = '__Host-noni_session'
IDLE = 30 * 60
ABSOLUTE = 8 * 60 * 60
LIMIT = 256 * 1024
LOCK = threading.Lock()
SESSIONS = {}
FAILURES = []
PAGE = Path(__file__).resolve().parent
SECURITY = {
    'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY', 'Referrer-Policy': 'same-origin',
    'Content-Security-Policy': "default-src 'none'; img-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
}


def prune(now):
    for token, (created, last) in list(SESSIONS.items()):
        if now - created >= ABSOLUTE or now - last >= IDLE:
            del SESSIONS[token]
    FAILURES[:] = [x for x in FAILURES if now - x < 60]


def verify_password(username, password, stored):
    if not 1 <= len(password) <= 128 or '\x00' in password:
        return False
    try:
        actual = crypt.crypt(password, stored)
    except (ValueError, OSError):
        return False
    return bool(actual and hmac.compare_digest(actual, stored) and username == 'admin')


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'
    server_version = 'NONI Gateway'
    sys_version = ''
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *args):
        pass  # No cookies, credentials, query strings, or route payloads in logs.

    def send(self, code, body=b'', kind='text/plain; charset=utf-8', extra=None):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        for k, v in SECURITY.items():
            self.send_header(k, v)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)
        self.close_connection = True

    def redirect(self, location, cookie=None):
        extra = {'Location': location}
        if cookie is not None:
            extra['Set-Cookie'] = cookie
        self.send(303, extra=extra)

    def host_ok(self):
        return self.headers.get_all('Host') == [self.server.host_name]

    def origin_ok(self):
        return self.headers.get_all('Origin') == ['https://' + self.server.host_name]

    def token(self):
        try:
            jar = http.cookies.SimpleCookie()
            jar.load(self.headers.get('Cookie', ''))
            val = jar[COOKIE].value if COOKIE in jar else ''
            return val if re.fullmatch(r'[A-Za-z0-9_-]{43}', val) else ''
        except http.cookies.CookieError:
            return ''

    def authenticated(self):
        token = self.token()
        with LOCK:
            now = time.monotonic()
            prune(now)
            if token not in SESSIONS:
                return False
            SESSIONS[token] = (SESSIONS[token][0], now)
            return True

    def login_page(self, error='', code=200):
        # Only fixed error strings are supplied; no username or password echoed.
        page = self.server.login_page.replace('<!--LOGIN_ERROR-->', error)
        self.send(code, page, 'text/html; charset=utf-8')

    def read_body(self, max_length):
        lengths = self.headers.get_all('Content-Length') or []
        if self.headers.get('Transfer-Encoding') or len(lengths) != 1 or not lengths[0].isdigit():
            self.send(400, 'Invalid request framing.')
            return None
        if len(lengths[0]) > 8 or int(lengths[0]) > max_length:
            self.send(413, 'Request too large.')
            return None
        n = int(lengths[0]); data = self.rfile.read(n)
        if len(data) != n:
            self.send(400, 'Incomplete request.')
            return None
        return data

    def do_GET(self):
        if not self.host_ok():
            return self.send(403, 'Forbidden host.')
        path = urlsplit(self.path).path
        if path == '/login':
            return self.redirect('/') if self.authenticated() else self.login_page()
        if path == '/favicon.png':
            return self.send(200, self.server.favicon, 'image/png')
        if path == '/login.css':
            return self.send(200, self.server.login_css, 'text/css; charset=utf-8')
        if path == '/login.js':
            return self.send(200, self.server.login_js, 'text/javascript; charset=utf-8')
        if not self.authenticated():
            return self.send(200, self.server.overview(), 'text/html; charset=utf-8') if path == '/' else self.send(401, 'Unlock editing first.')
        if path == '/':
            return self.send(200, self.server.panel_page, 'text/html; charset=utf-8')
        if path == '/api/network':
            try:
                cfg=self.server.network_path.read_bytes()
                raw=json.loads(cfg)
                raw['revision']=hashlib.sha256(cfg).hexdigest()
                return self.send(200,json.dumps(raw),'application/json; charset=utf-8')
            except (OSError,ValueError,TypeError):
                return self.send(503,'Network settings unavailable.')
        if path == '/api/routes':
            try:
                data, revision = self.server.store.get()
                return self.send(200, data, 'application/json; charset=utf-8', {'ETag': revision})
            except (OSError, ValueError):
                return self.send(500, 'Stored route data is unavailable.')
        if path == '/panel.js':
            return self.send(200, self.server.panel_js, 'text/javascript; charset=utf-8')
        if path == '/panel.css' and self.server.panel_css is not None:
            return self.send(200,self.server.panel_css,'text/css; charset=utf-8')
        if path in ('/panel.css', '/healthz'):
            return self.forward('GET', path)
        return self.send(404, 'Not found.')

    def do_POST(self):
        if not self.host_ok() or not self.origin_ok():
            return self.send(403, 'Forbidden origin or host.')
        path = urlsplit(self.path).path
        if path == '/login':
            if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                return self.send(415, 'Form required.')
            data = self.read_body(4096)
            if data is None: return
            try:
                form = parse_qs(data.decode('utf-8'), strict_parsing=True, max_num_fields=2)
                if set(form) != {'username', 'password'} or any(len(v) != 1 for v in form.values()):
                    raise ValueError()
            except (ValueError, UnicodeError):
                return self.login_page('<p class="error">Invalid sign-in request.</p>', 400)
            with LOCK:
                now = time.monotonic(); prune(now)
                if len(FAILURES) >= 8:
                    outcome = 429
                elif not verify_password(form['username'][0], form['password'][0], self.server.password_hash):
                    FAILURES.append(now); outcome = 401
                else:
                    SESSIONS.pop(self.token(), None)
                    if len(SESSIONS) >= 32:
                        SESSIONS.pop(min(SESSIONS, key=lambda t: SESSIONS[t][1]))
                    token = secrets.token_urlsafe(32)
                    SESSIONS[token] = (now, now); outcome = 303
            if outcome == 429:
                return self.login_page('<p class="error">Too many attempts. Wait one minute.</p>', 429)
            if outcome == 401:
                return self.login_page('<p class="error">Incorrect username or password.</p>', 401)
            return self.redirect('/', f'{COOKIE}={token}; Path=/; Secure; HttpOnly; SameSite=Strict')
        if not self.authenticated():
            return self.send(401, 'Session expired. Sign in again.')
        if path == '/logout':
            with LOCK:
                SESSIONS.pop(self.token(), None)
            return self.redirect('/', f'{COOKIE}=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0')
        if path not in ('/api/preview', '/api/routes', '/api/apply-test', '/api/network', '/api/apply-public'):
            return self.send(404, 'Not found.')
        if self.headers.get_content_type() != 'application/json':
            return self.send(415, 'JSON required.')
        data = self.read_body(4096 if path in ('/api/apply-test','/api/network','/api/apply-public') else LIMIT)
        if data is None: return
        if path in ('/api/apply-test','/api/network','/api/apply-public'):
            return self.apply_test(data,network=(path=='/api/network'),public=(path=='/api/apply-public'))
        if path == '/api/routes':
            expected = self.headers.get_all('If-Match') or []
            if len(expected) != 1: return self.send(428, 'Route revision required.')
            try:
                payload=routing_payload(data)
            except (ValueError,UnicodeError,RecursionError):
                return self.send(422,'Invalid route groups or configuration.')
            code, preview = self.backend('POST', '/api/preview', payload)
            if code != 200: return self.send(code, preview)
            if not self.authenticated(): return self.send(401, 'Session expired.')
            try:
                revision = self.server.store.put_validated(data, expected[0])
            except Conflict:
                return self.send(409, 'Routes changed in another browser. Reload before saving.')
            except (OSError, ValueError):
                return self.send(500, 'Could not save route data.')
            return self.send(200, data, 'application/json; charset=utf-8', {'ETag': revision})
        if path=='/api/preview':
            try: data=routing_payload(data)
            except (ValueError,UnicodeError,RecursionError):
                return self.send(422,'Invalid route groups or configuration.')
        return self.forward('POST', path, data)

    def apply_test(self, body, network=False, public=False):
        try:
            request = json.loads(body)
            fields={'password','revision','bind_ip','trusted_cidr'} if network else {'password','revision'}
            if not isinstance(request, dict) or set(request) != fields or not all(isinstance(v, str) for v in request.values()):
                raise ValueError()
        except (ValueError, UnicodeError, RecursionError):
            return self.send(400, 'Invalid apply request.')
        with LOCK:
            now = time.monotonic()
            prune(now)
            if len(FAILURES) >= 8:
                outcome = 429
            elif not verify_password('admin', request['password'], self.server.password_hash):
                FAILURES.append(now)
                outcome = 403
            else:
                outcome = 200
        if outcome == 429: return self.send(429, 'Too many attempts. Wait one minute.')
        if outcome == 403: return self.send(403, 'Incorrect password.')
        if not self.authenticated(): return self.send(401, 'Session expired.')
        try:
            if network:
                data=json.dumps({'network':{'bind_ip':request['bind_ip'],'trusted_cidr':request['trusted_cidr']},'revision':request['revision']}).encode()
            else:
                data, revision = self.server.store.get()
                if revision != request['revision']:
                    return self.send(409, 'Saved routes changed. Reload before applying.')
                data=routing_payload(data)
                if public: data=json.dumps({'public_routes':json.loads(data)},separators=(',',':')).encode()
            # Only route data or network settings cross the root-owned socket; never credentials.
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(175)
                conn.connect(str(self.server.apply_socket))
                conn.sendall(data)
                conn.shutdown(socket.SHUT_WR)
                response = b''
                while True:
                    chunk = conn.recv(4096)
                    if not chunk: break
                    response += chunk
                    if len(response) > 16384: raise ValueError()
            result = json.loads(response)
            if type(result.get('ok')) is not bool or not isinstance(result.get('message'), str):
                raise ValueError()
            return self.send(200 if result['ok'] else 422, result['message'])
        except (OSError, ValueError, AttributeError):
            return self.send(503, 'Test apply unavailable or response lost. Check the last applied overview before retrying.')

    def backend(self, method, path, body=None):
        # Closed allowlist; no caller-supplied target, headers, cookies or credentials forwarded.
        conn = http.client.HTTPConnection('127.0.0.1', self.server.backend_port, timeout=5)
        headers = {'Host': '127.0.0.1:9080'}
        if method == 'POST':
            headers.update({'Origin': 'http://127.0.0.1:9080', 'Content-Type': 'application/json'})
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse(); data = response.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024:
                return 502, b'Preview response too large.'
            code = response.status
        except (OSError, http.client.HTTPException):
            return 502, b'Preview service unavailable.'
        finally:
            conn.close()
        return code, data

    def forward(self, method, path, body=None):
        code,data = self.backend(method,path,body)
        kind = 'text/css; charset=utf-8' if path == '/panel.css' else 'text/plain; charset=utf-8'
        return self.send(code,data,kind)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, addr, host, stored, backend_port=9080, state_dir='/var/lib/noni-gateway-auth', apply_socket='/run/noni-gateway-router.sock', active_path='/var/lib/noni-gateway-router-status/active.json', network_path='/etc/noni-gateway-router/settings.json'):
        if not re.fullmatch(r'\$6\$[./0-9A-Za-z$=]+', stored):
            raise ValueError('Unsupported password hash')
        self.host_name = host; self.password_hash = stored; self.backend_port = backend_port
        self.store = RouteStore(state_dir)
        self.apply_socket = Path(apply_socket)
        self.active_path = Path(active_path)
        self.network_path = Path(network_path)
        self.panel_js = (PAGE / 'panel.js').read_bytes()
        self.panel_css = (PAGE / 'panel.css').read_bytes() if (PAGE / 'panel.css').exists() else None
        self.status_page = (PAGE / 'status.html').read_text()
        self.favicon = (PAGE / 'favicon.png').read_bytes()
        self.login_page = (PAGE / 'login.html').read_text()
        self.login_css = (PAGE / 'login.css').read_bytes()
        self.login_js = (PAGE / 'login.js').read_bytes()
        page = (PAGE / 'panel.html').read_text()
        marker = '<span class="preview-badge">Preview mode</span>'
        if page.count(marker) != 1: raise ValueError('Panel template changed')
        page = page.replace('</head>', '<link rel="icon" type="image/png" href="/favicon.png"></head>').replace('<small>Domain routing</small>', '<small>v0.1.0-dev</small>').replace('<span class="mark">N</span>', '<img src="/favicon.png" class="mark" alt="">')
        self.panel_page = page.replace(marker, '<div class="actions"><span class="preview-badge">Preview mode</span><form method="post" action="/logout"><button class="secondary" type="submit">Lock editing</button></form></div>')
        super().__init__(addr, Handler)

    @staticmethod
    def draft_overview(config, applied):
        routes=config['routes']
        if not routes:
            return '<div class="empty-state">No saved domains yet.</div>'
        def esc(value): return html.escape(str(value))
        # Metadata reflects saved grouping only. Applied state is based on
        # the exact route data in the last successful manifest, not health.
        last=None if applied is None else {r['host']:r for r in applied}
        def table(name, members):
            rows=[]
            for r in members:
                host=r['host']
                if last is None: state,cls='Unknown','pending'
                elif host not in last: state,cls='Not applied','pending'
                elif r==last[host]: state,cls='Matches last apply','matched'
                else: state,cls='Pending changes','pending'
                enabled='Enabled' if r['enabled'] else 'Disabled'
                rows.append('<tr><td class="domain">'+esc(host)+'</td><td>'+esc(r['address'])+'</td><td>'+esc(r['http_port'])+' / '+esc(r['https_port'])+'</td><td>'+enabled+'</td><td><span class="route-status '+cls+'">'+state+'</span></td></tr>')
            return ('<details class="overview-group" open><summary><strong>'+esc(name)+'</strong><span>'+str(len(members))+' routes</span></summary><div class="overview-table"><table><thead><tr><th scope="col">Domain</th><th scope="col">Destination</th><th scope="col">HTTP / TLS</th><th scope="col">Saved state</th><th scope="col">Test configuration</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></div></details>')
        sections=[]; grouped=set()
        for g in config.get('groups',[]):
            hosts=set(g['hosts']);members=[r for r in routes if r['host'] in hosts]
            grouped.update(hosts)
            if members: sections.append(table(g['name'],members))
        rest=[r for r in routes if r['host'] not in grouped]
        if rest: sections.append(table('Ungrouped',rest))
        return ''.join(sections)

    def overview(self):
        applied=None
        try:
            manifest = json.loads(self.active_path.read_text())
            rows = manifest['routes']
            applied_network='<p>Listener: '+html.escape(manifest.get('bind_ip','Unknown'))+' · Trusted subnet: '+html.escape(manifest.get('trusted_cidr','Unknown'))+'</p>'
            rendered = '<ul>' + ''.join('<li><strong>'+html.escape(r['host'])+'</strong> → '+html.escape(r['address'])+' · '+('Enabled' if r['enabled'] else 'Disabled')+'</li>' for r in rows) + '</ul>' if rows else '<p>No routes in last applied configuration.</p>'
            rendered=applied_network+rendered
            applied=rows
        except FileNotFoundError:
            rendered = '<div class="empty-state">No test configuration applied yet.</div>'
            applied=[]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            rendered = '<p>Last applied configuration unavailable.</p>'
        try:
            data, _ = self.store.get()
            config=json.loads(data)
            count=str(len(config['routes']))
            draft=self.draft_overview(config,applied)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            count='Unavailable'
            draft='<p>Saved domain details unavailable.</p>'
        public_label='LAN test only';public_info='<p>No successful public configuration applied yet.</p>'
        try:
            public=json.loads(self.active_path.with_name('public.json').read_text())
            public_label='Public configured'
            public_info='<p>Listener: '+html.escape(public['bind_ip'])+' · TCP 80 / 443 · '+str(len(public['routes']))+' routes last applied. External forwarding and current health are not verified here.</p>'
        except FileNotFoundError: pass
        except (OSError,ValueError,TypeError,KeyError): public_info='<p>Public configuration unavailable.</p>'
        return self.status_page.replace('<!--SAVED_COUNT-->',count).replace('<!--DRAFT_ROUTES-->',draft).replace('<!--TEST_ROUTES-->',rendered).replace('<!--PUBLIC_MODE-->',public_label).replace('<!--PUBLIC_INFO-->',public_info)


if __name__ == '__main__':
    host = os.environ['NONI_PREVIEW_HOST']
    stored = Path('/etc/noni-gateway-auth/password.hash').read_text().strip()
    Server(('127.0.0.1', 9081), host, stored).serve_forever()
