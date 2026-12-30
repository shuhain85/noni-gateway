"""Atomic storage for Blood-validated route drafts. Never applies configurations."""
import hashlib
import json
import os
import tempfile
import threading
from pathlib import Path

LIMIT = 256 * 1024
EMPTY = b'{"version":1,"routes":[]}'

def _unique(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError('Duplicate configuration field')
        result[key]=value
    return result

def routing_payload(data):
    """Validate optional presentation groups; never send metadata to Blood or HAProxy."""
    raw=json.loads(data,object_pairs_hook=_unique)
    if type(raw) is not dict or set(raw) not in ({'version','routes'},{'version','routes','groups'}):
        raise ValueError('Invalid route configuration')
    if 'groups' not in raw:
        return data
    routes=raw['routes']; groups=raw['groups']
    if type(routes) is not list or type(groups) is not list or len(groups)>64:
        raise ValueError('Invalid groups')
    hosts=set()
    for route in routes:
        if type(route) is not dict or type(route.get('host')) is not str:
            raise ValueError('Invalid route')
        hosts.add(route['host'])
    names=set(); members=set()
    for group in groups:
        if type(group) is not dict or set(group)!={'name','hosts'}:
            raise ValueError('Invalid group')
        name=group['name']; listed=group['hosts']
        if type(name) is not str or not 1<=len(name)<=64 or name!=name.strip() or not name.isprintable() or name.lower() in names:
            raise ValueError('Invalid or duplicate group name')
        names.add(name.lower())
        if type(listed) is not list or len(listed)>256:
            raise ValueError('Invalid group membership')
        for host in listed:
            if type(host) is not str or host not in hosts or host in members:
                raise ValueError('Unknown or repeated group member')
            members.add(host)
    return json.dumps({'version':raw['version'],'routes':routes},separators=(',',':')).encode()

class Conflict(Exception): pass

class RouteStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.file = self.directory / 'routes.json'
        self.previous = self.directory / 'routes.previous.json'
        self.lock = threading.Lock()

    @staticmethod
    def revision(data):
        return '"' + hashlib.sha256(data).hexdigest() + '"'

    def _read(self):
        try:
            with self.file.open('rb') as f:
                data = f.read(LIMIT+1)
        except FileNotFoundError:
            return EMPTY
        if len(data)>LIMIT:
            raise ValueError('Stored routes exceed size limit')
        c=json.loads(data)
        if not isinstance(c,dict) or c.get('version') != 1 or not isinstance(c.get('routes'),list):
            raise ValueError('Invalid stored route file')
        return data

    def get(self):
        with self.lock:
            data=self._read()
            return data,self.revision(data)

    def _atomic(self,path,data):
        fd, temp = tempfile.mkstemp(prefix='.routes-',dir=self.directory)
        try:
            with os.fdopen(fd,'wb') as f:
                f.write(data);f.flush();os.fsync(f.fileno())
            os.replace(temp,path)
            dirfd=os.open(self.directory,os.O_RDONLY|os.O_DIRECTORY)
            try: os.fsync(dirfd)
            finally: os.close(dirfd)
        finally:
            if os.path.exists(temp): os.unlink(temp)

    def put_validated(self,data,expected):
        # Caller must first obtain successful validation from the Blood engine.
        with self.lock:
            current=self._read()
            if expected != self.revision(current): raise Conflict()
            if data!=current:
                self._atomic(self.previous,current)
                self._atomic(self.file,data)
            return self.revision(data)
