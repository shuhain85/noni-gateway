"""Root socket worker: accepts validated route and network settings JSON; manages isolated LAN test and public HAProxy instances."""
import fcntl
import grp
import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

APP=Path('/opt/noni-gateway-router')
CONF=Path('/etc/noni-gateway-router/settings.json')
STATE=Path('/var/lib/noni-gateway-router')
STATUS=Path('/var/lib/noni-gateway-router-status/active.json')
SERVICE='noni-gateway-test-router.service'
PUBLIC_SERVICE='noni-gateway-public-router.service'
LIMIT=262144
PRIVATE=[ipaddress.IPv4Network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')]

class Invalid(Exception): pass

def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d: raise Invalid('Duplicate JSON field.')
        d[k]=v
    return d

def ipv4(s):
    if type(s) is not str: raise Invalid('Invalid IPv4 address.')
    try: a=ipaddress.IPv4Address(s)
    except ValueError: raise Invalid('Invalid IPv4 address.') from None
    if str(a)!=s or not any(a in n for n in PRIVATE): raise Invalid('Only canonical private IPv4 destinations are allowed.')
    return a

def settings(raw):
    if type(raw) is not dict or set(raw)!= {'bind_ip','trusted_cidr'}: raise Invalid('Invalid router settings.')
    addr=ipv4(raw['bind_ip'])
    if type(raw['trusted_cidr']) is not str or '/' not in raw['trusted_cidr']: raise Invalid('Enter a subnet in CIDR format.')
    try: net=ipaddress.IPv4Network(raw['trusted_cidr'],strict=True)
    except ValueError: raise Invalid('Invalid subnet in CIDR format.') from None
    if not 8<=net.prefixlen<=30 or addr not in net or addr in (net.network_address,net.broadcast_address) or not any(net.subnet_of(n) for n in PRIVATE): raise Invalid('Invalid trusted LAN.')
    return str(addr),str(net)

def validate(data,local,net):
    if len(data)>LIMIT: raise Invalid('Configuration too large.')
    try: c=json.loads(data,object_pairs_hook=unique)
    except (ValueError,UnicodeError,RecursionError): raise Invalid('Invalid route JSON.') from None
    if type(c) is not dict or set(c)!={'version','routes'} or type(c['version']) is not int or c['version']!=1 or type(c['routes']) is not list or len(c['routes'])>256: raise Invalid('Invalid route configuration.')
    seen=set()
    for r in c['routes']:
        if type(r) is not dict or set(r)!={'host','address','http_port','https_port','enabled'}: raise Invalid('Invalid route fields.')
        h=r['host']
        if type(h) is not str or not 1<=len(h)<=253: raise Invalid('Invalid hostname.')
        core=h[2:] if h.startswith('*.') else h
        if len(core.split('.'))<2 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',x) for x in core.split('.')) or h in seen: raise Invalid('Invalid or duplicate hostname.')
        seen.add(h); address=ipv4(r['address'])
        # The password-confirmed route is the destination approval; no static IP list.
        if str(address) in local: raise Invalid('Destination points back to the gateway.')
        if address in (net.network_address,net.broadcast_address): raise Invalid('Destination must be a host address.')
        if type(r['enabled']) is not bool or any(type(r[p]) is not int or not 1<=r[p]<=65535 for p in ('http_port','https_port')): raise Invalid('Invalid port or enabled state.')
    return c

def cfg_for_lan(rendered,addr,net):
    if not rendered.startswith('# NONI Gateway preview ONLY\n'): raise Invalid('Unexpected Blood renderer output.')
    for port in (18080,18443):
        old=f'    bind 127.0.0.1:{port}\n'
        if rendered.count(old)!=1: raise Invalid('Unexpected preview listener.')
        rendered=rendered.replace(old,f'    bind {addr}:{port}\n    tcp-request connection reject unless {{ src {net} }}\n')
    if sum(x.lstrip().startswith('bind ') for x in rendered.splitlines())!=2: raise Invalid('Unexpected extra listener.')
    return rendered.encode()

def cfg_for_public(rendered,addr):
    if not rendered.startswith('# NONI Gateway preview ONLY\n'): raise Invalid('Unexpected Blood renderer output.')
    for test_port,public_port in ((18080,80),(18443,443)):
        old=f'    bind 127.0.0.1:{test_port}\n'
        if rendered.count(old)!=1: raise Invalid('Unexpected preview listener.')
        rendered=rendered.replace(old,f'    bind {addr}:{public_port}\n')
    if sum(x.lstrip().startswith('bind ') for x in rendered.splitlines())!=2: raise Invalid('Unexpected extra listener.')
    return rendered.replace('# NONI Gateway preview ONLY','# NONI Gateway public HTTP/TLS',1).encode()

def command(args,timeout=15,**kw):
    return subprocess.run(args,check=True,capture_output=True,timeout=timeout,**kw)

def atomic(path,data,group,mode=0o640):
    fd,tmp=tempfile.mkstemp(prefix='.new-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchown(f.fileno(),0,grp.getgrnam(group).gr_gid);os.fchmod(f.fileno(),mode)
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def interfaces():
    nodes=json.loads(command(['/usr/sbin/ip','-j','-4','addr','show']).stdout)
    return {x['local']: ipaddress.IPv4Interface(f"{x['local']}/{x['prefixlen']}").network
            for n in nodes for x in n.get('addr_info',[]) if 'local' in x and 'prefixlen' in x}

def local_addresses():
    return set(interfaces())

def validate_binding(raw, assigned):
    addr,net=settings(raw)
    if addr not in assigned: raise Invalid('Gateway IP must already be assigned to a local interface.')
    if not ipaddress.IPv4Network(net).subnet_of(assigned[addr]):
        raise Invalid('Trusted subnet must be within the gateway interface subnet.')
    return addr,net

def detect_settings(management_host, assigned):
    # The existing management address identifies the intended LAN on multi-NIC hosts.
    addr=management_host.removesuffix(':9080')
    if addr not in assigned: raise Invalid('Management LAN address is not assigned; check existing setup.')
    # Default to at most a /24 even on a larger interface; settings can explicitly expand it.
    connected=assigned[addr]
    net=connected if connected.prefixlen>=24 else ipaddress.IPv4Interface(f'{addr}/24').network
    raw={'bind_ip':addr,'trusted_cidr':str(net)}
    validate_binding(raw,assigned)
    return raw

def network_revision(data):
    return hashlib.sha256(data).hexdigest()

def save_network(request):
    if set(request)!= {'network','revision'} or type(request['revision']) is not str:
        raise Invalid('Invalid network settings request.')
    raw=request['network']
    addr,net=validate_binding(raw,interfaces())
    with (STATE/'apply.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise Invalid('Another configuration is being applied.') from None
        if network_revision(CONF.read_bytes())!=request['revision']:
            raise Invalid('Network settings changed. Reload before saving.')
        atomic(CONF,json.dumps({'bind_ip':addr,'trusted_cidr':net}).encode(),'noni-gateway-auth')
    return {'ok':True,'message':'Network settings saved. Apply LAN test to activate them.'}


def health(addr,ports=(18080,18443)):
    # Verify both test listeners and that a random, unregistered HTTP hostname is rejected.
    for _ in range(8):
        try:
            conn=http.client.HTTPConnection(addr,ports[0],timeout=1)
            try:
                conn.request('GET','/',headers={'Host':f'probe-{secrets.token_hex(8)}.invalid'})
                res=conn.getresponse();res.read(4096)
                if res.status!=403: raise OSError('Unexpected default route')
            finally: conn.close()
            with socket.create_connection((addr,ports[1]),timeout=1): pass
            return
        except (OSError,http.client.HTTPException): time.sleep(.3)
    raise Invalid('New test listeners failed their health check.')

def active(service=SERVICE):
    return subprocess.run(['/usr/bin/systemctl','is-active','--quiet',service],timeout=5).returncode==0

def require_test_match(c,addr,net,manifest):
    if manifest.get('mode')!='lan-test' or manifest.get('routes')!=c['routes'] or manifest.get('bind_ip')!=addr or manifest.get('trusted_cidr')!=net:
        raise Invalid('Apply and verify the current LAN test configuration first.')

def apply(data,public=False):
    service=PUBLIC_SERVICE if public else SERVICE
    status_file=STATUS.with_name('public.json') if public else STATUS
    config_name='public.cfg' if public else 'active.cfg'
    previous_name='public.previous.cfg' if public else 'previous.cfg'
    ports=(80,443) if public else (18080,18443)

    # Serialize concurrent socket activations. Root only manages this isolated instance.
    with (STATE/'apply.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise Invalid('Another configuration is being applied.') from None
        assigned=interfaces()
        addr,net=validate_binding(json.loads(CONF.read_text()),assigned)
        c=validate(data,set(assigned),ipaddress.IPv4Network(net))
        if public:
            try: manifest=json.loads(STATUS.read_text())
            except (OSError,ValueError): raise Invalid('No successful LAN test configuration found.') from None
            require_test_match(c,addr,net,manifest)
            if not active(SERVICE): raise Invalid('LAN test service must be running before public activation.')
        with tempfile.TemporaryDirectory(dir=STATE) as temp:
            t=Path(temp);os.chown(t,0,grp.getgrnam('noni-gateway-route').gr_gid);os.chmod(t,0o750)
            source=t/'routes.json';atomic(source,data,'noni-gateway-route')
            result=command(['/usr/sbin/runuser','-u','noni-gateway-route','--',str(APP/'noni-gateway'), 'preview',str(source)],timeout=10)
            candidate=cfg_for_public(result.stdout.decode('utf-8'),addr) if public else cfg_for_lan(result.stdout.decode('utf-8'),addr,net)
            staged=t/'candidate.cfg';atomic(staged,candidate,'noni-gateway-route')
            command(['/usr/sbin/haproxy','-c','-f',str(staged)])
            cfg=STATE/config_name;old=cfg.read_bytes() if cfg.exists() else None
            old_status=status_file.read_bytes() if status_file.exists() else None
            was_running=active(service)
            old_addr=json.loads(old_status)['bind_ip'] if old_status is not None else None
            if old is not None: atomic(STATE/previous_name,old,'noni-gateway-route')
            try:
                atomic(cfg,candidate,'noni-gateway-route')
                command(['/usr/bin/systemctl','restart',service],timeout=20)
                health(addr,ports)
                manifest={'mode':'public' if public else 'lan-test','revision':'"'+hashlib.sha256(data).hexdigest()+'"','routes':c['routes'],'bind_ip':addr,'trusted_cidr':net,'applied_at':int(time.time())}
                atomic(status_file,json.dumps(manifest).encode(),'noni-gateway-auth')
                command(['/usr/bin/systemctl','enable',service],timeout=10)
            except Exception:
                # Restore the prior file and restart the prior instance if it was running.
                try:
                    command(['/usr/bin/systemctl','stop',service],timeout=15)
                    if old is None: cfg.unlink(missing_ok=True)
                    else: atomic(cfg,old,'noni-gateway-route')
                    if old_status is None: status_file.unlink(missing_ok=True)
                    else: atomic(status_file,old_status,'noni-gateway-auth')
                    if was_running and old is not None:
                        command(['/usr/bin/systemctl','restart',service],timeout=20);health(old_addr,ports)
                    elif old is None:
                        command(['/usr/bin/systemctl','disable',service],timeout=10)
                except Exception:
                    subprocess.run(['/usr/bin/systemctl','stop',service],timeout=15,capture_output=True)
                    raise Invalid('Apply failed and rollback could not be verified. Affected router stopped.') from None
                raise Invalid('Apply failed. Previous router configuration restored.') from None
    return {'ok':True,'message':'Public TCP 80/443 enabled. MikroTik is unchanged.' if public else 'Test configuration applied. Public ports and routers unchanged.'}

def dispatch(data):
    if len(data)>LIMIT: raise Invalid('Configuration too large.')
    try: request=json.loads(data,object_pairs_hook=unique)
    except (ValueError,UnicodeError,RecursionError): raise Invalid('Invalid JSON request.') from None
    if type(request) is dict and 'network' in request:
        return save_network(request)
    if type(request) is dict and set(request)=={'public_routes'}:
        return apply(json.dumps(request['public_routes'],separators=(',',':')).encode(),public=True)
    return apply(data)

if __name__=='__main__':
    try: result=dispatch(sys.stdin.buffer.read(LIMIT+1))
    except Invalid as e: result={'ok':False,'message':str(e)}
    except Exception: result={'ok':False,'message':'Test router preflight failed. Check the gateway journal.'}
    print(json.dumps(result),flush=True)
