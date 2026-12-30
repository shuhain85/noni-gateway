"""Root socket worker: accepts route JSON ONLY; manages a separate LAN test HAProxy."""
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
    addr=ipv4(raw['bind_ip']); net=ipaddress.IPv4Network(raw['trusted_cidr'],strict=True)
    if not 24<=net.prefixlen<=30 or addr not in net or addr in (net.network_address,net.broadcast_address) or not any(net.subnet_of(n) for n in PRIVATE): raise Invalid('Invalid trusted LAN.')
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

def local_addresses():
    nodes=json.loads(command(['/usr/sbin/ip','-j','-4','addr','show']).stdout)
    return {x['local'] for n in nodes for x in n.get('addr_info',[]) if 'local' in x}

def health(addr):
    # Verify both test listeners and that a random, unregistered HTTP hostname is rejected.
    for _ in range(8):
        try:
            conn=http.client.HTTPConnection(addr,18080,timeout=1)
            try:
                conn.request('GET','/',headers={'Host':f'probe-{secrets.token_hex(8)}.invalid'})
                res=conn.getresponse();res.read(4096)
                if res.status!=403: raise OSError('Unexpected default route')
            finally: conn.close()
            with socket.create_connection((addr,18443),timeout=1): pass
            return
        except (OSError,http.client.HTTPException): time.sleep(.3)
    raise Invalid('New test listeners failed their health check.')

def active():
    return subprocess.run(['/usr/bin/systemctl','is-active','--quiet',SERVICE],timeout=5).returncode==0

def apply(data):
    addr,net=settings(json.loads(CONF.read_text()))
    local=local_addresses()
    if addr not in local: raise Invalid('Configured LAN IP is not assigned locally.')
    c=validate(data,local,ipaddress.IPv4Network(net))
    # Serialize concurrent socket activations. Root only manages this isolated instance.
    with (STATE/'apply.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise Invalid('Another configuration is being applied.') from None
        with tempfile.TemporaryDirectory(dir=STATE) as temp:
            t=Path(temp);os.chown(t,0,grp.getgrnam('noni-gateway-route').gr_gid);os.chmod(t,0o750)
            source=t/'routes.json';atomic(source,data,'noni-gateway-route')
            result=command(['/usr/sbin/runuser','-u','noni-gateway-route','--',str(APP/'noni-gateway'), 'preview',str(source)],timeout=10)
            candidate=cfg_for_lan(result.stdout.decode('utf-8'),addr,net)
            staged=t/'candidate.cfg';atomic(staged,candidate,'noni-gateway-route')
            command(['/usr/sbin/haproxy','-c','-f',str(staged)])
            cfg=STATE/'active.cfg';old=cfg.read_bytes() if cfg.exists() else None
            old_status=STATUS.read_bytes() if STATUS.exists() else None
            was_running=active()
            if old is not None: atomic(STATE/'previous.cfg',old,'noni-gateway-route')
            try:
                atomic(cfg,candidate,'noni-gateway-route')
                command(['/usr/bin/systemctl','restart',SERVICE],timeout=20)
                health(addr)
                manifest={'mode':'lan-test','revision':'"'+hashlib.sha256(data).hexdigest()+'"','routes':c['routes'],'applied_at':int(time.time())}
                atomic(STATUS,json.dumps(manifest).encode(),'noni-gateway-auth')
                command(['/usr/bin/systemctl','enable',SERVICE],timeout=10)
            except Exception:
                # Restore the prior file and restart the prior instance if it was running.
                try:
                    command(['/usr/bin/systemctl','stop',SERVICE],timeout=15)
                    if old is None: cfg.unlink(missing_ok=True)
                    else: atomic(cfg,old,'noni-gateway-route')
                    if old_status is None: STATUS.unlink(missing_ok=True)
                    else: atomic(STATUS,old_status,'noni-gateway-auth')
                    if was_running and old is not None:
                        command(['/usr/bin/systemctl','restart',SERVICE],timeout=20);health(addr)
                    elif old is None:
                        command(['/usr/bin/systemctl','disable',SERVICE],timeout=10)
                except Exception:
                    subprocess.run(['/usr/bin/systemctl','stop',SERVICE],timeout=15,capture_output=True)
                    raise Invalid('Apply failed and rollback could not be verified. Test router stopped.') from None
                raise Invalid('Apply failed. Previous test configuration restored.') from None
    return {'ok':True,'message':'Test configuration applied. Public ports and routers unchanged.'}

if __name__=='__main__':
    try: result=apply(sys.stdin.buffer.read(LIMIT+1))
    except Invalid as e: result={'ok':False,'message':str(e)}
    except Exception: result={'ok':False,'message':'Test router preflight failed. Check the gateway journal.'}
    print(json.dumps(result),flush=True)
