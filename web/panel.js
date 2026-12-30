'use strict';
const el = id => document.getElementById(id);
let routes=[], revision='', editing=null, preview='', busy=true, networkRevision='', networkBusy=false;
function status(message,error=false){el('status').textContent=message;el('status').classList.toggle('error',error);}
function invalidate(){preview='';el('output').textContent='No preview generated for current saved routes.';el('download').disabled=true;}
function cell(row,value,cls=''){const td=document.createElement('td');td.textContent=value;if(cls)td.className=cls;row.append(td);return td;}
function action(label,handler){const b=document.createElement('button');b.type='button';b.className='secondary';b.textContent=label;b.disabled=busy;b.addEventListener('click',handler);return b;}
function draw(){const tbody=el('rows');tbody.replaceChildren();routes.forEach((r,i)=>{const row=document.createElement('tr');cell(row,r.host,'host');cell(row,r.address);cell(row,`${r.http_port} / ${r.https_port}`);const state=cell(row,'');const badge=document.createElement('span');badge.className='state'+(r.enabled?'':' off');badge.textContent=r.enabled?'Enabled':'Disabled';state.append(badge);const buttons=cell(row,'');buttons.append(action('Edit',()=>openEditor(i)),action(r.enabled?'Disable':'Enable',()=>commit(routes.map((x,j)=>i===j?{...x,enabled:!x.enabled}:x))),action('Remove',()=>{if(confirm(`Remove ${r.host} from saved draft?`))commit(routes.filter((_,j)=>j!==i));}));tbody.append(row);});el('empty').hidden=routes.length>0;el('total').textContent=routes.length;el('enabled').textContent=routes.filter(r=>r.enabled).length;el('disabled').textContent=routes.filter(r=>!r.enabled).length;el('count-label').textContent=`${routes.length} route${routes.length===1?'':'s'}`;for(const id of ['add','empty-add','import','export','generate','apply-test'])el(id).disabled=busy;el('route-form').querySelector('[type=submit]').disabled=busy;if(el('network-save'))el('network-save').disabled=busy||networkBusy||!networkRevision;}
function openEditor(i=null){if(busy)return;editing=i;const r=i===null?{host:'',address:'',http_port:80,https_port:443,enabled:true}:routes[i];el('form-title').textContent=i===null?'Add route':'Edit route';el('host').value=r.host;el('address').value=r.address;el('http').value=r.http_port;el('https').value=r.https_port;el('route-enabled').checked=r.enabled;el('editor').hidden=false;el('host').focus();}
function closeEditor(){editing=null;el('editor').hidden=true;}
function validHost(host){const core=host.startsWith('*.')?host.slice(2):host;return host.length<=253&&core.split('.').length>=2&&core.split('.').every(x=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(x));}
function validIp(ip){const p=ip.split('.');if(p.length!==4||!p.every(x=>/^(0|[1-9][0-9]{0,2})$/.test(x)&&Number(x)<=255))return false;const [a,b]=p.map(Number);return a===10||(a===172&&b>=16&&b<=31)||(a===192&&b===168);}
function validPort(p){return Number.isInteger(p)&&p>=1&&p<=65535;}
function validRoute(r){return r&&typeof r==='object'&&!Array.isArray(r)&&Object.keys(r).sort().join(',')==='address,enabled,host,http_port,https_port'&&typeof r.host==='string'&&validHost(r.host)&&typeof r.address==='string'&&validIp(r.address)&&validPort(r.http_port)&&validPort(r.https_port)&&typeof r.enabled==='boolean';}
function validConfig(c){return c&&Object.keys(c).sort().join(',')==='routes,version'&&c.version===1&&Array.isArray(c.routes)&&c.routes.length<=256&&c.routes.every(validRoute)&&new Set(c.routes.map(r=>r.host)).size===c.routes.length;}
function config(next=routes){return {version:1,routes:next};}
async function checked(res){if(res.status===401){location.assign('/');throw Error('Session expired. Unlock editing again.');}if(!res.ok)throw Error(await res.text()||`HTTP ${res.status}`);return res;}
async function load(){busy=true;draw();try{const res=await checked(await fetch('/api/routes'));const saved=await res.json();revision=res.headers.get('ETag');if(!revision||!validConfig(saved))throw Error('Saved routes could not be validated.');routes=saved.routes;busy=false;draw();}catch(e){status(e.message,true);}}
async function commit(next,raw=null){if(busy)return;busy=true;draw();try{const res=await checked(await fetch('/api/routes',{method:'POST',headers:{'Content-Type':'application/json','If-Match':revision},body:raw??JSON.stringify(config(next))}));const saved=await res.json();const newRevision=res.headers.get('ETag');if(!newRevision||!validConfig(saved))throw Error('Unexpected save response. Reload the page.');routes=saved.routes;revision=newRevision;closeEditor();invalidate();status('Route draft saved on the gateway. Nothing was applied.');}catch(e){status(e.message,true);}finally{busy=false;draw();}}
function saveFile(name,text,type){const url=URL.createObjectURL(new Blob([text],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
el('add').onclick=el('empty-add').onclick=()=>openEditor();el('close').onclick=el('cancel').onclick=closeEditor;
el('route-form').addEventListener('submit',e=>{e.preventDefault();if(busy)return;const r={host:el('host').value.trim().toLowerCase(),address:el('address').value.trim(),http_port:Number(el('http').value),https_port:Number(el('https').value),enabled:el('route-enabled').checked};if(!validRoute(r)){status('Enter a valid hostname, private IPv4 address and ports.',true);return;}if(routes.some((x,i)=>i!==editing&&x.host===r.host)){status('That domain already exists.',true);return;}if(editing===null&&routes.length>=256){status('Maximum 256 routes.',true);return;}commit(editing===null?[...routes,r]:routes.map((x,i)=>i===editing?r:x));});
el('import').onclick=()=>el('file').click();el('file').onchange=async()=>{const f=el('file').files[0];el('file').value='';if(!f||busy)return;if(f.size>262144){status('File too large.',true);return;}if(routes.length&&!confirm('Replace all saved draft routes?'))return;const initial=revision;try{const raw=await f.text();const parsed=JSON.parse(raw);if(!validConfig(parsed))throw Error('Invalid route configuration.');if(initial!==revision||busy)throw Error('Routes changed while importing. Try again.');await commit(parsed.routes,raw);}catch(e){status(e.message,true);}};
el('export').onclick=()=>saveFile('routes.local.json',JSON.stringify(config(),null,2)+'\n','application/json');
el('generate').onclick=async()=>{if(busy)return;busy=true;draw();try{const res=await checked(await fetch('/api/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(config())}));preview=await res.text();el('output').textContent=preview;el('download').disabled=false;status('Blood validated the saved routes and generated a preview. Nothing was applied.');}catch(e){status(e.message,true);}finally{busy=false;draw();}};
el('download').onclick=()=>{if(preview)saveFile('gateway-preview.cfg',preview,'text/plain');};
if(el('apply-form')){
el('show-apply-password').onchange=()=>{el('apply-password').type=el('show-apply-password').checked?'text':'password';};
el('apply-form').onsubmit=async e=>{e.preventDefault();if(busy)return;const password=el('apply-password').value;el('apply-password').value='';el('show-apply-password').checked=false;el('apply-password').type='password';if(!confirm('Apply the saved routes to LAN test ports only?'))return;busy=true;draw();status('Validating and starting the LAN test router…');try{const res=await checked(await fetch('/api/apply-test',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password,revision})}));status(await res.text());}catch(e){status(e.message+' — Check the last applied overview before retrying.',true);}finally{busy=false;draw();}};
}
async function loadNetwork(){
  if(!el('network-form'))return;
  networkBusy=true;networkRevision='';draw();
  el('network-status').textContent='Loading network settings…';
  try{
    const res=await checked(await fetch('/api/network'));
    const data=await res.json();
    if(!validIp(data.bind_ip)||typeof data.trusted_cidr!=='string'||!data.revision)throw Error('Invalid settings response.');
    el('bind-ip').value=data.bind_ip;el('trusted-cidr').value=data.trusted_cidr;networkRevision=data.revision;
    el('network-status').textContent='Saved settings loaded.';
  }catch(e){el('network-status').textContent=e.message;}
  finally{networkBusy=false;draw();}
}
if(el('network-form')){
  el('network-reload').onclick=()=>{if(!networkBusy&&!busy)loadNetwork();};
  el('show-network-password').onchange=()=>{el('network-password').type=el('show-network-password').checked?'text':'password';};
  el('network-form').onsubmit=async e=>{
    e.preventDefault();if(busy||networkBusy||!networkRevision)return;
    const bind_ip=el('bind-ip').value.trim(),trusted_cidr=el('trusted-cidr').value.trim(),password=el('network-password').value;
    el('network-password').value='';el('show-network-password').checked=false;el('network-password').type='password';
    if(!validIp(bind_ip)||!/^([0-9.]+)\/[0-9]{1,2}$/.test(trusted_cidr)){el('network-status').textContent='Enter a private IPv4 and subnet in CIDR format.';return;}
    busy=true;networkBusy=true;draw();
    try{
      const res=await checked(await fetch('/api/network',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({bind_ip,trusted_cidr,password,revision:networkRevision})}));
      const message=await res.text();await loadNetwork();el('network-status').textContent=message;
    }catch(e){el('network-status').textContent=e.message;}
    finally{busy=false;networkBusy=false;draw();}
  };
}
load();loadNetwork();
