const tg=window.Telegram?.WebApp;
const $=id=>document.getElementById(id);
if(tg){tg.ready();tg.expand();}
let tab='dashboard', editing=null, busy=false, authenticated=false;
const tabs=['dashboard','manager','events','settings'];
async function api(path,method='GET',body){
  if(!tg?.initData)throw new Error('Открой Mini App через Telegram.');
  const headers={Authorization:'tma '+tg.initData};
  if(body!==undefined)headers['Content-Type']='application/json';
  const r=await fetch('/api/'+path,{method,headers,cache:'no-store',body:body===undefined?undefined:JSON.stringify(body)});
  if(r.status===204)return;
  const data=await r.json();
  if(!r.ok)throw new Error(typeof data.detail==='string'?data.detail:'Проверь данные и повтори.');
  return data;
}
function el(tag,text,cls){const node=document.createElement(tag);node.textContent=text;if(cls)node.className=cls;return node;}
function showError(message){$('actionerror').textContent=message;$('actionerror').hidden=!message;}
function showTab(next){tab=next;for(const id of tabs)$(id).hidden=id!==tab||!authenticated;for(const b of $('navigation').querySelectorAll('button'))b.classList.toggle('selected',b.dataset.tab===tab);}
async function refresh(){
  const data=await api('dashboard');
  $('greeting').textContent='Привет, '+(data.owner.name||'владелец')+'. Доступ подтверждён.';
  $('status').textContent='ДОСТУП OK';$('status').classList.add('ok');
  $('botstate').textContent=data.bot_connected?'Online':'Offline';
  $('botstate').classList.toggle('good',data.bot_connected);
  $('botname').textContent=data.bot_username?'@'+data.bot_username:'Нет соединения';
  $('ownerid').textContent='ID '+data.owner.id;$('accounts').textContent=data.accounts;
  authenticated=true;$('error').hidden=true;$('navigation').hidden=false;showTab(tab);
}
async function loadProfiles(){
  const profiles=await api('profiles'), list=$('profilelist');list.replaceChildren();
  if(!profiles.length)list.append(el('p','Пока нет сохранённых профилей.'));
  for(const p of profiles){
    const card=el('article','','profile');
    card.append(el('h3',p.name),el('small',(p.username?'@'+p.username+' · ':'')+(p.enabled?'Включён':'Отключён')+' · Не подключён к Telegram'));
    const actions=el('div','','actions');
    const edit=el('button','Изменить','secondary'),toggle=el('button',p.enabled?'Отключить':'Включить','secondary'),del=el('button','Удалить','secondary danger');
    edit.onclick=()=>{if(!busy)openForm(p)};
    toggle.onclick=()=>run(async()=>{await api('profiles/'+p.id,'PUT',{name:p.name,username:p.username,enabled:!p.enabled});closeForm();await loadProfiles();await refresh()});
    del.onclick=()=>{if(!busy&&confirm('Удалить профиль «'+p.name+'»?'))run(async()=>{await api('profiles/'+p.id,'DELETE');closeForm();await loadProfiles();await refresh()})};
    actions.append(edit,toggle,del);card.append(actions);list.append(card);
  }
}
function openForm(p){editing=p?.id??null;$('formtitle').textContent=p?'РЕДАКТИРОВАНИЕ':'НОВЫЙ ПРОФИЛЬ';$('profilename').value=p?.name??'';$('profileusername').value=p?.username??'';$('profileenabled').checked=p?.enabled??true;$('profileform').hidden=false;$('profilename').focus();}
function closeForm(){editing=null;$('profileform').hidden=true;}
async function loadEvents(){
  const events=await api('events'),list=$('eventlist');list.replaceChildren();
  if(!events.length)list.append(el('p','Событий пока нет.'));
  const labels={created:'Добавлен',updated:'Изменён',deleted:'Удалён'};
  for(const e of events){const node=el('article','','profile');node.append(el('strong',(labels[e.action]||e.action)+' · '+e.profile_name),el('small',e.created_at+' UTC'));list.append(node);}
}
async function run(fn){if(busy)return;busy=true;showError('');try{await fn()}catch(e){showError(e.message||'Ошибка запроса.')}finally{busy=false;}}
$('addprofile').onclick=()=>{if(!busy)openForm(null)};
$('cancelprofile').onclick=closeForm;
$('profileform').onsubmit=e=>{e.preventDefault();run(async()=>{const body={name:$('profilename').value,username:$('profileusername').value,enabled:$('profileenabled').checked};await api(editing===null?'profiles':'profiles/'+editing,editing===null?'POST':'PUT',body);closeForm();await loadProfiles();await refresh();})};
for(const b of $('navigation').querySelectorAll('button'))b.onclick=()=>run(async()=>{closeForm();showTab(b.dataset.tab);if(tab==='manager')await loadProfiles();if(tab==='events')await loadEvents();if(tab==='dashboard')await refresh();});
$('refresh').onclick=()=>run(refresh);
refresh().catch(e=>{$('error').textContent=e.message;$('error').hidden=false;$('status').textContent='НЕТ ДОСТУПА';$('greeting').textContent='Панель доступна только владельцу.';});
