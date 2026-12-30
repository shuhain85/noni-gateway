'use strict';
const el = id => document.getElementById(id);
let routes=[], groups=[], revision='', editing=null, groupEditing=null, preview='', busy=true, networkRevision='', networkBusy=false;
const collapsed=new Set(), selectedHosts=new Set();
function status(message,error=false){el('status').textContent=message;el('status').classList.toggle('error',error);}
function invalidate(){preview='';el('output').textContent='No preview generated for current saved routes.';el('download').disabled=true;}
function cell(row,value,cls=''){const td=document.createElement('td');td.textContent=value;if(cls)td.className=cls;row.append(td);return td;}
function action(label,handler){const b=document.createElement('button');b.type='button';b.className='secondary';b.textContent=label;b.disabled=busy;b.addEventListener('click',handler);return b;}
function groupOf(host){return groups.find(g=>g.hosts.includes(host))?.name??'';}
function groupList(next=routes,current=groups){const hosts=new Set(next.map(r=>r.host));return current.map(g=>({name:g.name,hosts:g.hosts.filter(h=>hosts.has(h))}));}
function drawRoute(tbody,r){
  const i=routes.indexOf(r),row=document.createElement('tr');
  const hostCell=cell(row,'','host'),check=document.createElement('input');
  check.type='checkbox';check.checked=selectedHosts.has(r.host);check.disabled=busy;
  check.setAttribute('aria-label','Select '+r.host);
  check.onchange=()=>{if(check.checked)selectedHosts.add(r.host);else selectedHosts.delete(r.host);drawMove();};
  const label=document.createElement('label');label.className='route-select';label.append(check,document.createTextNode(r.host));hostCell.append(label);
  cell(row,r.address);cell(row,`${r.http_port} / ${r.https_port}`);
  const state=cell(row,''),badge=document.createElement('span');
  badge.className='state'+(r.enabled?'':' off');badge.textContent=r.enabled?'Enabled':'Disabled';state.append(badge);
  const buttons=cell(row,'');
  buttons.append(action('Edit',()=>openEditor(i)),action(r.enabled?'Disable':'Enable',()=>commit(routes.map((x,j)=>i===j?{...x,enabled:!x.enabled}:x))),action('Remove',()=>{if(confirm(`Remove ${r.host} from saved draft?`))commit(routes.filter((_,j)=>j!==i));}));tbody.append(row);
}
function drawGroup(tbody,name,members){
  const row=document.createElement('tr');row.className='group-row';
  const th=document.createElement('th');th.colSpan=5;
  const head=document.createElement('div');head.className='group-head';
  const title=document.createElement('div');title.className='group-title';
  const toggle=action(collapsed.has(name)?'▸':'▾',()=>{if(collapsed.has(name))collapsed.delete(name);else collapsed.add(name);draw();});
  toggle.setAttribute('aria-label',(collapsed.has(name)?'Expand ':'Collapse ')+(name||'Ungrouped'));
  toggle.setAttribute('aria-expanded',String(!collapsed.has(name)));
  const label=document.createElement('strong');label.textContent=name||'Ungrouped';
  const info=document.createElement('small');const addresses=[...new Set(members.map(r=>r.address))];
  info.textContent=`${members.length} route${members.length===1?'':'s'} · ${members.filter(r=>r.enabled).length} enabled`+(addresses.length===1?' · '+addresses[0]:'');
  title.append(toggle,label,info);
  const actions=document.createElement('div');actions.className='actions';
  actions.append(action('Add route',()=>openEditor(null,name)));
  if(name)actions.append(action('Rename',()=>openGroup(name)),action('Remove group',()=>{if(confirm(`Remove group "${name}"? Its domains will remain as ungrouped routes.`))commit(routes,groups.filter(g=>g.name!==name));}));
  head.append(title,actions);th.append(head);row.append(th);tbody.append(row);
  if(collapsed.has(name))return;
  if(members.length)members.forEach(r=>drawRoute(tbody,r));
  else{const empty=document.createElement('tr'),td=cell(empty,'No routes in this group.','group-empty');td.colSpan=5;tbody.append(empty);}
}
function drawMove(){
  const previous=el('move-group').value;
  const select=el('move-group');select.replaceChildren();
  for(const name of ['',...groups.map(g=>g.name)]){const option=document.createElement('option');option.value=name;option.textContent=name||'Ungrouped';select.append(option);}
  if(['',...groups.map(g=>g.name)].includes(previous))select.value=previous;
  el('move-form').hidden=selectedHosts.size===0;
  el('move-count').textContent='Move '+selectedHosts.size+' selected route(s) to';
  el('move-form').querySelector('[type=submit]').disabled=busy;
}
function draw(){
  const tbody=el('rows');tbody.replaceChildren();drawMove();
  groups.forEach(g=>drawGroup(tbody,g.name,routes.filter(r=>g.hosts.includes(r.host))));
  const ungrouped=routes.filter(r=>!groupOf(r.host));
  if(ungrouped.length)drawGroup(tbody,'',ungrouped);
  el('empty').hidden=routes.length>0||groups.length>0;
  el('total').textContent=routes.length;el('enabled').textContent=routes.filter(r=>r.enabled).length;el('disabled').textContent=routes.filter(r=>!r.enabled).length;
  el('count-label').textContent=`${groups.length} group${groups.length===1?'':'s'} · ${routes.length} route${routes.length===1?'':'s'}`;
  for(const id of ['add','empty-add','import','export','generate','apply-test','new-group','apply-public'])el(id).disabled=busy;
  el('auto-group').disabled=busy||!ungrouped.length;
  el('route-form').querySelector('[type=submit]').disabled=busy;
  el('group-form').querySelector('[type=submit]').disabled=busy;
  if(el('network-save'))el('network-save').disabled=busy||networkBusy||!networkRevision;
}
function openEditor(i=null,group=''){
  if(busy)return;
  editing=i;
  if(i!==null)group=groupOf(routes[i].host);
  const defaults=routes.filter(r=>group&&groupOf(r.host)===group);
  const same=key=>defaults.length&&defaults.every(r=>r[key]===defaults[0][key])?defaults[0][key]:null;
  const r=i===null?{host:'',address:same('address')??'',http_port:same('http_port')??80,https_port:same('https_port')??443,enabled:true}:routes[i];
  const select=el('route-group');select.replaceChildren();
  for(const name of ['',...groups.map(g=>g.name)]){const option=document.createElement('option');option.value=name;option.textContent=name||'Ungrouped';select.append(option);}
  select.value=group;
  el('form-title').textContent=i===null?'Add route':'Edit route';el('host').value=r.host;el('address').value=r.address;el('http').value=r.http_port;el('https').value=r.https_port;el('route-enabled').checked=r.enabled;el('editor').hidden=false;el('host').focus();
}
function closeEditor(){editing=null;el('editor').hidden=true;}
function openGroup(name=null){if(busy)return;groupEditing=name;el('group-form-title').textContent=name===null?'New group name':'Rename group';el('group-name').value=name??'';el('group-form').hidden=false;el('group-name').focus();}
function closeGroup(){groupEditing=null;el('group-form').hidden=true;}
function validHost(host){const core=host.startsWith('*.')?host.slice(2):host;return host.length<=253&&core.split('.').length>=2&&core.split('.').every(x=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(x));}
function validIp(ip){const p=ip.split('.');if(p.length!==4||!p.every(x=>/^(0|[1-9][0-9]{0,2})$/.test(x)&&Number(x)<=255))return false;const [a,b]=p.map(Number);return a===10||(a===172&&b>=16&&b<=31)||(a===192&&b===168);}
function validPort(p){return Number.isInteger(p)&&p>=1&&p<=65535;}
function validRoute(r){return r&&typeof r==='object'&&!Array.isArray(r)&&Object.keys(r).sort().join(',')==='address,enabled,host,http_port,https_port'&&typeof r.host==='string'&&validHost(r.host)&&typeof r.address==='string'&&validIp(r.address)&&validPort(r.http_port)&&validPort(r.https_port)&&typeof r.enabled==='boolean';}
function validGroupName(name){return typeof name==='string'&&name.length>0&&name.length<=64&&name.trim()===name&&!/[\u0000-\u001f\u007f]/.test(name);}
function validConfig(c){
  if(!c||!['routes,version','groups,routes,version'].includes(Object.keys(c).sort().join(','))||c.version!==1||!Array.isArray(c.routes)||c.routes.length>256||!c.routes.every(validRoute))return false;
  const hosts=new Set(c.routes.map(r=>r.host));if(hosts.size!==c.routes.length)return false;
  if(!('groups' in c))return true;
  if(!Array.isArray(c.groups)||c.groups.length>64)return false;
  const names=new Set(),members=new Set();
  for(const g of c.groups){
    if(!g||Object.keys(g).sort().join(',')!=='hosts,name'||!validGroupName(g.name)||names.has(g.name.toLowerCase())||!Array.isArray(g.hosts))return false;
    names.add(g.name.toLowerCase());
    for(const host of g.hosts){if(!hosts.has(host)||members.has(host))return false;members.add(host);}
  }
  return true;
}
function config(next=routes,nextGroups=groups){return {version:1,routes:next,groups:nextGroups};}
async function checked(res){if(res.status===401){location.assign('/');throw Error('Session expired. Unlock editing again.');}if(!res.ok)throw Error(await res.text()||`HTTP ${res.status}`);return res;}
async function load(){busy=true;draw();try{const res=await checked(await fetch('/api/routes'));const saved=await res.json();revision=res.headers.get('ETag');if(!revision||!validConfig(saved))throw Error('Saved routes could not be validated.');routes=saved.routes;groups=saved.groups??[];busy=false;draw();}catch(e){status(e.message,true);}}
async function commit(next,nextGroups=groupList(next),raw=null){
  if(busy)return;busy=true;draw();
  try{
    const res=await checked(await fetch('/api/routes',{method:'POST',headers:{'Content-Type':'application/json','If-Match':revision},body:raw??JSON.stringify(config(next,nextGroups))}));
    const saved=await res.json(),newRevision=res.headers.get('ETag');
    if(!newRevision||!validConfig(saved))throw Error('Unexpected save response. Reload the page.');
    routes=saved.routes;groups=saved.groups??[];revision=newRevision;selectedHosts.clear();closeEditor();closeGroup();invalidate();status('Draft saved on the gateway. No live routing changed.');
  }catch(e){status(e.message,true);}finally{busy=false;draw();}
}
function saveFile(name,text,type){const url=URL.createObjectURL(new Blob([text],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
el('add').onclick=el('empty-add').onclick=()=>openEditor();el('close').onclick=el('cancel').onclick=closeEditor;
el('clear-selection').onclick=()=>{selectedHosts.clear();draw();};
el('move-form').onsubmit=e=>{
  e.preventDefault();if(busy||!selectedHosts.size)return;
  const selected=el('move-group').value;
  const next=groups.map(g=>({name:g.name,hosts:g.hosts.filter(h=>!selectedHosts.has(h))}));
  if(selected){const target=next.find(g=>g.name===selected);if(!target){status('Group unavailable. Reload the page.',true);return;}target.hosts.push(...routes.filter(r=>selectedHosts.has(r.host)).map(r=>r.host));}
  commit(routes,next);
};
el('new-group').onclick=()=>openGroup();el('group-cancel').onclick=closeGroup;
el('group-form').onsubmit=e=>{
  e.preventDefault();if(busy)return;
  const name=el('group-name').value.trim();
  if(!validGroupName(name)||groups.some(g=>g.name!==groupEditing&&g.name.toLowerCase()===name.toLowerCase())){status('Enter a unique group name (maximum 64 characters).',true);return;}
  if(groupEditing===null&&groups.length>=64){status('Maximum 64 groups.',true);return;}
  commit(routes,groupEditing===null?[...groups,{name,hosts:[]}]:groups.map(g=>g.name===groupEditing?{...g,name}:g));
};
el('auto-group').onclick=()=>{
  if(busy)return;
  const next=groups.map(g=>({name:g.name,hosts:[...g.hosts]}));
  for(const r of routes.filter(r=>!groupOf(r.host))){
    const name='Server '+r.address;let g=next.find(g=>g.name.toLowerCase()===name.toLowerCase());
    if(!g){g={name,hosts:[]};next.push(g);}g.hosts.push(r.host);
  }
  if(next.length>64){status('Grouping would exceed 64 groups. Create groups manually.',true);return;}
  commit(routes,next);
};
el('route-form').addEventListener('submit',e=>{
  e.preventDefault();if(busy)return;
  const r={host:el('host').value.trim().toLowerCase(),address:el('address').value.trim(),http_port:Number(el('http').value),https_port:Number(el('https').value),enabled:el('route-enabled').checked};
  if(!validRoute(r)){status('Enter a valid hostname, private IPv4 address and ports.',true);return;}
  if(routes.some((x,i)=>i!==editing&&x.host===r.host)){status('That domain already exists.',true);return;}
  if(editing===null&&routes.length>=256){status('Maximum 256 routes.',true);return;}
  const oldHost=editing===null?null:routes[editing].host,selected=el('route-group').value;
  const nextGroups=groups.map(g=>({name:g.name,hosts:g.hosts.filter(h=>h!==oldHost&&h!==r.host)}));
  if(selected){const group=nextGroups.find(g=>g.name===selected);if(!group){status('Group unavailable. Reload the page.',true);return;}group.hosts.push(r.host);}
  commit(editing===null?[...routes,r]:routes.map((x,i)=>i===editing?r:x),nextGroups);
});
el('import').onclick=()=>el('file').click();
el('file').onchange=async()=>{const f=el('file').files[0];el('file').value='';if(!f||busy)return;if(f.size>262144){status('File too large.',true);return;}if((routes.length||groups.length)&&!confirm('Replace all saved draft routes and groups?'))return;const initial=revision;try{const raw=await f.text();const parsed=JSON.parse(raw);if(!validConfig(parsed))throw Error('Invalid route configuration.');if(initial!==revision||busy)throw Error('Routes changed while importing. Try again.');await commit(parsed.routes,parsed.groups??[],raw);}catch(e){status(e.message,true);}};
el('export').onclick=()=>saveFile('routes.local.json',JSON.stringify(config(),null,2)+'\n','application/json');
el('generate').onclick=async()=>{if(busy)return;busy=true;draw();try{const res=await checked(await fetch('/api/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(config())}));preview=await res.text();el('output').textContent=preview;el('download').disabled=false;status('Blood validated the saved routes and generated a preview. Nothing was applied.');}catch(e){status(e.message,true);}finally{busy=false;draw();}};
el('download').onclick=()=>{if(preview)saveFile('gateway-preview.cfg',preview,'text/plain');};
if(el('apply-form')){
el('show-apply-password').onchange=()=>{el('apply-password').type=el('show-apply-password').checked?'text':'password';};
el('apply-form').onsubmit=async e=>{e.preventDefault();if(busy)return;const password=el('apply-password').value;el('apply-password').value='';el('show-apply-password').checked=false;el('apply-password').type='password';if(!confirm('Apply the saved routes to LAN test ports only?'))return;busy=true;draw();status('Validating and starting the LAN test router…');try{const res=await checked(await fetch('/api/apply-test',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password,revision})}));status(await res.text());}catch(e){status(e.message+' — Check the last applied overview before retrying.',true);}finally{busy=false;draw();}};
}
if(el('public-form')){
  el('show-public-password').onchange=()=>{el('public-password').type=el('show-public-password').checked?'text':'password';};
  el('public-form').onsubmit=async e=>{
    e.preventDefault();if(busy||!el('public-confirm').checked)return;
    const password=el('public-password').value;el('public-password').value='';el('public-password').type='password';el('show-public-password').checked=false;el('public-confirm').checked=false;
    if(!confirm('Enable or update public TCP 80/443? This may interrupt existing gateway connections.'))return;
    busy=true;draw();el('public-status').textContent='Validating public configuration…';
    try{const res=await checked(await fetch('/api/apply-public',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password,revision})}));el('public-status').textContent=await res.text();}
    catch(e){el('public-status').textContent=e.message+' — Check the overview before retrying.';}
    finally{busy=false;draw();}
  };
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
