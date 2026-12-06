const tg=window.Telegram?.WebApp;
const $=id=>document.getElementById(id);
if(tg){tg.ready();tg.expand();}
let tab='dashboard', editing=null, busy=false, authenticated=false, profiles=[];
const tabs=['dashboard','manager','actions','events','settings','maintenance','channels','scheduler','realaccounts'];
async function api(path,method='GET',body){
  if(!tg?.initData)throw new Error('Открой Mini App через Telegram.');
  const headers={Authorization:'tma '+tg.initData};
  if(body!==undefined)headers['Content-Type']='application/json';
  const r=await fetch('/api/'+path,{method,headers,cache:'no-store',body:body===undefined?undefined:JSON.stringify(body)});
  if(r.status===204)return;
  if(r.status===401||r.status===403){
    if(r.status===401){authenticated=false;showTab(tab);$('navigation').hidden=true;$('status').classList.remove('ok');$('status').textContent='ВХОД ИСТЁК';$('error').textContent='Открой Mini App заново.';$('error').hidden=false;}
  }
  let data;try{data=await r.json();}catch(e){throw new Error('Сервер вернул некорректный ответ.');}
  if(!r.ok)throw new Error(typeof data.detail==='string'?data.detail:'Проверь данные и повтори.');
  return data;
}
function el(tag,text,cls){const node=document.createElement(tag);node.textContent=text;if(cls)node.className=cls;return node;}
function showError(message){$('actionerror').textContent=message;$('actionerror').hidden=!message;}
const screenTitles={dashboard:'Командный центр',manager:'Мои профили',actions:'Действия',events:'Центр событий',settings:'Настройки',maintenance:'Автоматизация',channels:'Мои каналы',scheduler:'Планировщик',realaccounts:'Личные аккаунты'};
function showTab(next){
  const changed=tab!==next;
  tab=next;
  for(const id of tabs)$(id).hidden=id!==tab||!authenticated;
  const active=tab==='realaccounts'?'manager':['maintenance','channels','scheduler'].includes(tab)?'actions':tab;
  for(const b of $('navigation').querySelectorAll('button')){
    const selected=b.dataset.tab===active;b.classList.toggle('selected',selected);
    if(selected)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');
  }
  $('screenname').textContent=screenTitles[tab]||'PabloFarm';
  $('screenname').append(el('span','.'));
  $('screenkicker').textContent=tab==='dashboard'?'PRIVATE WORKSPACE / 01':'CONTROL CENTER / '+String(tabs.indexOf(tab)+1).padStart(2,'0');
  if(changed){window.scrollTo(0,0);const node=$(tab);node.classList.remove('enter');void node.offsetWidth;node.classList.add('enter');}
}
async function refresh(){
  const data=await api('dashboard');
  $('greeting').textContent='Привет, '+(data.owner.name||'владелец')+'. Доступ подтверждён.';
  $('status').textContent='ДОСТУП OK';$('status').classList.add('ok');
  $('botstate').textContent=data.bot_connected?'Online':'Offline';
  $('botstate').classList.toggle('good',data.bot_connected);
  $('botname').textContent=data.bot_username?'@'+data.bot_username:'Нет соединения';
  $('ownerid').textContent='ID '+data.owner.id;$('accounts').textContent=data.accounts;
  $('systemstate').textContent=data.bot_connected?'Система в сети':'Бот не в сети';
  $('systemsignal').classList.toggle('online',data.bot_connected);
  $('lastsync').textContent='Проверено '+new Date().toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'});
  authenticated=true;$('error').hidden=true;$('navigation').hidden=false;showTab(tab);
}
function profileBody(p){return {name:p.name,username:p.username,enabled:p.enabled,telegram_id:p.telegram_id||'',category:p.category||'',notes:p.notes||'',avatar_color:p.avatar_color||'violet'};}
async function loadProfiles(){
  profiles=await api('profiles');
  $('totalprofiles').textContent=profiles.length;
  $('enabledprofiles').textContent=profiles.filter(p=>p.enabled).length;
  const filter=$('filtercategory'),previous=filter.value;
  filter.replaceChildren(new Option('Все категории',''));
  for(const category of [...new Set(profiles.map(p=>p.category).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'ru')))filter.add(new Option(category,category));
  if([...filter.options].some(o=>o.value===previous))filter.value=previous;
  renderProfiles();
}
function renderProfiles(){
  const q=$('searchprofiles').value.trim().replace(/^@/,'').toLowerCase(),cat=$('filtercategory').value,status=$('filterstatus').value;
  const list=$('profilelist');list.replaceChildren();
  const shown=profiles.filter(p=>(!q||[p.name,p.username,p.telegram_id,p.category,p.notes].some(v=>String(v||'').toLowerCase().includes(q)))&&(!cat||p.category===cat)&&(!status||(status==='enabled')===p.enabled));
  if(!shown.length)list.append(el('p',profiles.length?'По запросу ничего не найдено.':'Пока нет сохранённых профилей.'));
  for(const p of shown){
    const card=el('article','','profile');
    const head=el('div','','profile-head');
    const initial=Array.from(p.name.trim())[0]?.toUpperCase()||'?';
    const avatar=el('div',initial,'avatar '+(['violet','blue','green','amber','rose'].includes(p.avatar_color)?p.avatar_color:'violet'));
    const info=el('div','','profile-info');
    info.append(el('h3',p.name),el('small',p.username?'@'+p.username:'Username не указан'));
    if(p.telegram_id)info.append(el('small','ID '+p.telegram_id));
    head.append(avatar,info);card.append(head);
    const tags=el('div','','profile-tags');
    tags.append(el('span',p.enabled?'Включён':'Отключён',p.enabled?'tag enabled':'tag'),el('span','Нет сессии','tag'));
    if(p.category)tags.append(el('span',p.category,'tag category'));
    card.append(tags);
    if(p.notes)card.append(el('p',p.notes,'profile-note'));
    const actions=el('div','','actions');
    const edit=el('button','Изменить','secondary'),toggle=el('button',p.enabled?'Отключить':'Включить','secondary'),del=el('button','Удалить','secondary danger');
    edit.onclick=()=>{if(!busy)openForm(p)};
    toggle.onclick=()=>run(async()=>{await api('profiles/'+p.id,'PUT',{...profileBody(p),enabled:!p.enabled});closeForm();await loadProfiles();await refresh()});
    del.onclick=()=>{if(!busy&&confirm('Удалить профиль «'+p.name+'»?'))run(async()=>{await api('profiles/'+p.id,'DELETE');closeForm();await loadProfiles();await refresh()})};
    actions.append(edit,toggle,del);card.append(actions);list.append(card);
  }
}
function openForm(p){
  editing=p?.id??null;$('formtitle').textContent=p?'РЕДАКТИРОВАНИЕ':'НОВЫЙ ПРОФИЛЬ';
  $('profilename').value=p?.name??'';$('profileusername').value=p?.username??'';
  $('profiletelegramid').value=p?.telegram_id??'';$('profilecategory').value=p?.category??'';
  $('profilenotes').value=p?.notes??'';$('profilecolor').value=p?.avatar_color??'violet';
  $('profileenabled').checked=p?.enabled??true;$('profileform').hidden=false;
  $('profileform').scrollIntoView({block:'start',behavior:'smooth'});$('profilename').focus();
}
function closeForm(){editing=null;$('profileform').hidden=true;}
let journalItems=[], journalLimit=30;
const journalSources={profiles:'Профили',maintenance:'Диагностика',channels:'Каналы',scheduler:'Планировщик'};
const journalStatuses={success:'Успешно',error:'Ошибка',unknown:'Не подтверждено',cancelled:'Отменено',info:'Информация'};
function renderJournal(){
  const q=$('jsearch').value.trim().toLowerCase(), source=$('jsource').value,status=$('jstatus').value;
  const filtered=journalItems.filter(i=>(!source||i.source===source)&&(!status||i.status===status)&&(!q||[i.title,i.detail,journalSources[i.source],journalStatuses[i.status]].some(v=>String(v||'').toLowerCase().includes(q))));
  const list=$('eventlist');list.replaceChildren();
  $('jmatched').textContent='Показано '+Math.min(journalLimit,filtered.length)+' из '+filtered.length;
  if(!filtered.length)list.append(el('p','Событий по запросу нет.'));
  for(const item of filtered.slice(0,journalLimit)){
    const row=el('article','','profile journal-row');
    const head=el('div','','journal-head');
    head.append(el('span',journalSources[item.source]||item.source,'tag category'),
      el('span',journalStatuses[item.status]||item.status,'tag j-'+item.status));
    row.append(head,el('strong',item.title),el('small',new Date(item.at).toLocaleString('ru-RU')),el('p',item.detail,'profile-note'));
    list.append(row);
  }
  $('jmore').hidden=filtered.length<=journalLimit;
}
async function loadEvents(){
  const data=await api('journal');
  journalItems=data.events;journalLimit=30;
  $('jtotal').textContent=data.stats.total;$('jsuccess').textContent=data.stats.success;$('jerrors').textContent=data.stats.error;
  $('jcounts').textContent='Профили: '+data.counts.profiles+' · Каналы: '+data.counts.channels+' · Ожидающие задачи: '+data.counts.pending_tasks+' · Не подтверждено: '+data.stats.unknown;
  renderJournal();
}
function resetJournalFilter(){journalLimit=30;renderJournal();}
$('jsearch').oninput=resetJournalFilter;
$('jsource').onchange=resetJournalFilter;
$('jstatus').onchange=resetJournalFilter;
$('jmore').onclick=()=>{journalLimit+=30;renderJournal();};
$('jrefresh').onclick=()=>run(loadEvents);
async function run(fn){if(busy)return;busy=true;$('busyline').hidden=false;showError('');try{await fn()}catch(e){showError(e.message||'Ошибка запроса.')}finally{busy=false;$('busyline').hidden=true;}}
$('addprofile').onclick=()=>{if(!busy)openForm(null)};
$('cancelprofile').onclick=closeForm;
$('profileform').onsubmit=e=>{e.preventDefault();run(async()=>{const body={name:$('profilename').value,username:$('profileusername').value,enabled:$('profileenabled').checked,telegram_id:$('profiletelegramid').value.trim(),category:$('profilecategory').value,notes:$('profilenotes').value,avatar_color:$('profilecolor').value};await api(editing===null?'profiles':'profiles/'+editing,editing===null?'POST':'PUT',body);closeForm();await loadProfiles();await refresh();})};
async function navigate(next){closeForm();showTab(next);if(next==='manager')await loadProfiles();if(next==='events')await loadEvents();if(next==='actions')await diagnostics();if(next==='dashboard')await refresh();if(next==='maintenance')await loadMaintenance();if(next==='channels')await loadChannels();if(next==='scheduler'){resetTask();await loadScheduler();}}
for(const b of $('navigation').querySelectorAll('button'))b.onclick=()=>run(()=>navigate(b.dataset.tab));
for(const b of document.querySelectorAll('[data-go]'))b.onclick=()=>run(()=>navigate(b.dataset.go));
$('searchprofiles').oninput=renderProfiles;
$('filtercategory').onchange=renderProfiles;
$('filterstatus').onchange=renderProfiles;
async function diagnostics(){
  const target=$('diagnosticresult');target.hidden=false;target.replaceChildren(el('p','Проверяем...'));
  try{
    const d=await api('actions/diagnostics');
    target.replaceChildren();
    for(const [label,value] of [['Сервер',d.server_ok?'Online':'Offline'],['SQLite',d.database_ok?'OK':'Ошибка'],['Управляющий бот',d.bot_connected?'Online':'Offline'],['Всего профилей',d.profiles],['Включено в каталоге',d.enabled],['Отключено',d.disabled],['Подключённые сессии',d.connected]]){
      const row=el('div','','diag-row');row.append(el('span',label),el('strong',String(value)));target.append(row);
    }
  }catch(e){target.replaceChildren(el('p','Проверка не выполнена: '+e.message));throw e;}
}
$('diagnose').onclick=()=>run(diagnostics);
$('testnotice').onclick=()=>run(async()=>{
  const result=$('noticeresult');result.hidden=false;result.textContent='Отправляем...';
  try{await api('actions/test-notification','POST');result.textContent='Уведомление отправлено в твой личный чат.';}
  catch(e){result.textContent='Не отправлено: '+e.message;throw e;}
});
$('openprofiles').onclick=()=>run(async()=>{showTab('manager');await loadProfiles();});
$('openevents').onclick=()=>run(async()=>{showTab('events');await loadEvents();});
function renderMaintenance(data){
  const c=data.config;
  $('autoenabled').checked=c.enabled;$('autointerval').value=c.interval_minutes;
  $('autodb').checked=c.check_database;$('autobot').checked=c.check_bot;$('autonotify').checked=c.notify_errors;
  $('autostatus').textContent=c.enabled?'Включено · Следующая проверка: '+new Date(data.next_run*1000).toLocaleString('ru-RU'):'Автоматизация выключена';
  const list=$('autoruns');list.replaceChildren();
  if(!data.history.length)list.append(el('p','Проверок пока нет.'));
  const status={ok:'Успешно',error:'Ошибка',skipped:'Пропущено'};
  const notice={sent:'Уведомление отправлено',failed:'Уведомление не доставлено',limited:'Уведомление ограничено по частоте',not_needed:'Без уведомления'};
  for(const item of data.history){
    const row=el('article','','profile');
    row.append(el('strong',status[item.status]||item.status,item.status==='ok'?'good':''),
      el('small',new Date(item.created_at).toLocaleString('ru-RU')),
      el('p',item.detail),el('small',notice[item.notification]||item.notification));
    list.append(row);
  }
}
async function loadMaintenance(){renderMaintenance(await api('maintenance'));}
$('openmaintenance').onclick=()=>run(async()=>{showTab('maintenance');await loadMaintenance();});
$('autoback').onclick=()=>run(async()=>{showTab('actions');await diagnostics();});
$('autorefresh').onclick=()=>run(loadMaintenance);
$('maintenanceform').onsubmit=e=>{e.preventDefault();run(async()=>{
  const body={enabled:$('autoenabled').checked,interval_minutes:Number($('autointerval').value),check_database:$('autodb').checked,check_bot:$('autobot').checked,notify_errors:$('autonotify').checked};
  renderMaintenance(await api('maintenance','PUT',body));
});};
function renderChannels(data){
  const list=$('channellist');list.replaceChildren();
  if(!data.channels.length)list.append(el('p','Каналы пока не подключены.'));
  for(const c of data.channels){
    const row=el('article','','profile');
    row.append(el('h3',c.title),el('small',(c.username?'@'+c.username+' · ':'')+c.chat_id),
      el('small',(c.enabled?'Мониторинг включён':'Мониторинг выключен')+' · '+(c.notify?'Уведомления включены':'Без уведомлений')));
    const actions=el('div','','actions');
    const toggle=el('button',c.enabled?'Пауза':'Включить','secondary');
    const notify=el('button',c.notify?'Без звука':'Уведомлять','secondary');
    const remove=el('button','Удалить','secondary danger');
    toggle.onclick=()=>run(async()=>renderChannels(await api('channels/'+encodeURIComponent(c.chat_id),'PUT',{enabled:!c.enabled,notify:c.notify})));
    notify.onclick=()=>run(async()=>renderChannels(await api('channels/'+encodeURIComponent(c.chat_id),'PUT',{enabled:c.enabled,notify:!c.notify})));
    remove.onclick=()=>{if(!busy&&confirm('Удалить канал и его историю?'))run(async()=>renderChannels(await api('channels/'+encodeURIComponent(c.chat_id),'DELETE')));};
    actions.append(toggle,notify,remove);row.append(actions);list.append(row);
  }
  const posts=$('channelposts');posts.replaceChildren();
  if(!data.posts.length)posts.append(el('p','Новых публикаций пока нет.'));
  const labels={sent:'Уведомление отправлено',failed:'Ошибка доставки',disabled:'Уведомления выключены',pending:'Отправка не подтверждена'};
  for(const p of data.posts){
    const row=el('article','','profile');
    row.append(el('strong',p.title),el('small','Публикация №'+p.message_id+' · '+new Date(p.created_at).toLocaleString('ru-RU')),el('small',labels[p.notification]||p.notification));
    posts.append(row);
  }
}
async function loadChannels(){renderChannels(await api('channels'));}
$('openchannels').onclick=()=>run(async()=>{showTab('channels');await loadChannels();});
$('channelback').onclick=()=>run(async()=>{showTab('actions');await diagnostics();});
$('channelrefresh').onclick=()=>run(loadChannels);
$('channelform').onsubmit=e=>{e.preventDefault();run(async()=>{renderChannels(await api('channels','POST',{reference:$('channelreference').value}));$('channelreference').value='';});};
let taskEditing=null;
function taskKindChanged(){
  const post=$('taskkind').value==='publication';
  $('taskchannelwrap').hidden=!post;
  $('taskchannel').required=post;
  $('taskrepeat').disabled=post;
  if(post)$('taskrepeat').value='once';
}
function localDate(seconds){
  const d=new Date(seconds*1000), pad=n=>String(n).padStart(2,'0');
  return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())+'T'+pad(d.getHours())+':'+pad(d.getMinutes());
}
function resetTask(){
  taskEditing=null;$('scheduleform').reset();$('tasksave').textContent='Создать задачу';
  $('taskreset').hidden=true;$('taskdate').value=localDate(Math.ceil(Date.now()/60000)*60+120);taskKindChanged();
}
function editTask(t){
  taskEditing=t.id;$('taskkind').value=t.kind;taskKindChanged();
  $('taskchannel').value=t.chat_id;$('taskdate').value=localDate(t.due_at);
  $('taskrepeat').value=t.repeat;$('tasktext').value=t.text;
  $('tasksave').textContent='Сохранить изменения';$('taskreset').hidden=false;
  $('scheduleform').scrollIntoView({block:'start'});
}
function renderScheduler(data){
  const select=$('taskchannel'),prev=select.value;
  select.replaceChildren(new Option('Выбери канал',''));
  for(const c of data.channels)select.add(new Option(c.title,c.chat_id));
  if([...select.options].some(o=>o.value===prev))select.value=prev;
  const labels={pending:'Ожидает',running:'Выполняется',done:'Выполнено',error:'Ошибка',unknown:'Доставка не подтверждена',cancelled:'Отменено'};
  const list=$('tasklist');list.replaceChildren();
  if(!data.tasks.length)list.append(el('p','Задач пока нет.'));
  for(const t of data.tasks){
    const row=el('article','','profile');
    const channel=data.channels.find(c=>c.chat_id===t.chat_id);
    row.append(el('strong',t.kind==='reminder'?'Напоминание':'Публикация · '+(channel?.title||t.chat_id)),
      el('small',new Date(t.due_at*1000).toLocaleString('ru-RU')+' · '+(labels[t.status]||t.status)),
      el('p',t.text,'profile-note'),el('small',({once:'Однократно',daily:'Каждые 24 часа',weekly:'Каждые 7 суток'})[t.repeat]));
    if(t.status==='pending'){
      const actions=el('div','','actions'),edit=el('button','Изменить','secondary'),cancel=el('button','Отменить','secondary danger');
      edit.onclick=()=>{if(!busy)editTask(t);};
      cancel.onclick=()=>{if(!busy&&confirm('Отменить задачу?'))run(async()=>{renderScheduler(await api('scheduler/'+t.id,'DELETE'));resetTask();});};
      actions.append(edit,cancel);row.append(actions);
    }
    list.append(row);
  }
  const runs=$('taskruns');runs.replaceChildren();
  if(!data.runs.length)runs.append(el('p','История пока пуста.'));
  for(const r of data.runs){
    const row=el('article','','profile');
    row.append(el('strong','Задача №'+r.task_id+' · '+(labels[r.status]||r.status)),el('small',new Date(r.at*1000).toLocaleString('ru-RU')),el('p',r.detail));runs.append(row);
  }
}
async function loadScheduler(){renderScheduler(await api('scheduler'));}
$('openscheduler').onclick=()=>run(async()=>{showTab('scheduler');resetTask();await loadScheduler();});
$('scheduleback').onclick=()=>run(async()=>{showTab('actions');await diagnostics();});
$('schedulerefresh').onclick=()=>run(loadScheduler);
$('taskkind').onchange=taskKindChanged;
$('taskreset').onclick=resetTask;
$('scheduleform').onsubmit=e=>{e.preventDefault();run(async()=>{
  const due=Math.floor(new Date($('taskdate').value).getTime()/1000);
  if(!Number.isFinite(due)||due<=Date.now()/1000)throw new Error('Выбери дату в будущем.');
  const body={kind:$('taskkind').value,chat_id:$('taskkind').value==='publication'?$('taskchannel').value:'',due_at:due,repeat:$('taskrepeat').value,text:$('tasktext').value};
  if(body.kind==='publication'&&!confirm('Запланировать публикацию в выбранном канале?'))return;
  renderScheduler(await api(taskEditing===null?'scheduler':'scheduler/'+taskEditing,taskEditing===null?'POST':'PUT',body));resetTask();
});};
let selectedAccount=null, selectedPeer=null;
async function loadRealAccounts(){
  const data=await api('real-accounts');
  selectedAccount=null;selectedPeer=null;
  $('realdialogpanel').hidden=true;$('realmessagepanel').hidden=true;
  $('realchecks').replaceChildren();$('realtext').value='';
  $('realstatus').textContent=data.configured?'Подключение нового аккаунта: python enroll_account.py в закрытой консоли.':'Модуль не настроен. Нужны TG_API_ID, TG_API_HASH и SESSION_KEY.';
  $('realcheck').disabled=!data.configured||!data.accounts.length;
  const list=$('realaccountlist');list.replaceChildren();
  for(const a of data.accounts){
    const row=el('article','','profile');
    row.append(el('strong',a.name),el('small',a.username?'@'+a.username:'ID '+a.id));
    const actions=el('div','','actions'),open=el('button','Диалоги','secondary'),revoke=el('button','Отозвать сессию','secondary danger');
    open.onclick=()=>run(async()=>{
      selectedAccount=a;selectedPeer=null;$('realmessagepanel').hidden=true;$('realdialogpanel').hidden=true;
      const dialogs=await api('real-accounts/'+a.id+'/dialogs');
      $('realchosen').textContent='Аккаунт: '+a.name;$('realdialogpanel').hidden=false;
      const list=$('realdialogs');list.replaceChildren();
      for(const d of dialogs){
        const button=el('button',d.title+' · '+({channel:'Канал',group:'Группа',private:'Личка'}[d.kind]),'secondary');
        button.onclick=()=>run(async()=>{selectedPeer=d;$('realtext').value='';await loadRealMessages();$('realmessagepanel').scrollIntoView({block:'start'});});
        list.append(button);
      }
    });
    revoke.onclick=()=>{if(confirm('Отозвать сессию '+a.name+' в Telegram?'))run(async()=>{await api('real-accounts/'+a.id,'DELETE');await loadRealAccounts();});};
    actions.append(open,revoke);row.append(actions);list.append(row);
  }
  if(!data.accounts.length)list.append(el('p','Нет подключённых аккаунтов.'));
}
async function loadRealMessages(){
  if(!selectedAccount||!selectedPeer)return;
  $('realmessagepanel').hidden=true;
  const history=await api('real-accounts/'+selectedAccount.id+'/dialogs/'+selectedPeer.id+'/messages');
  $('realpeer').textContent=selectedAccount.name+' → '+selectedPeer.title;
  const list=$('realmessages');list.replaceChildren();
  for(const m of [...history].reverse()){
    const row=el('article','','profile '+(m.out?'outgoing':''));
    row.append(el('small',(m.out?'Исходящее':'Входящее')+' · '+(m.date?new Date(m.date).toLocaleString('ru-RU'):'')),el('p',m.text,'profile-note'));
    list.append(row);
  }
  $('realmessagepanel').hidden=false;
}
$('realopen').onclick=()=>run(async()=>{showTab('realaccounts');await loadRealAccounts();});
$('realrefresh').onclick=()=>run(loadRealAccounts);
$('realhistory').onclick=()=>run(loadRealMessages);
$('realcheck').onclick=()=>run(async()=>{
  const results=await api('real-accounts/check','POST'),list=$('realchecks');list.replaceChildren();
  for(const r of results)list.append(el('p','ID '+r.id+' · '+(r.status==='authorized'?'Авторизован':r.detail)));
});
$('realsend').onsubmit=e=>{e.preventDefault();run(async()=>{
  if(!selectedAccount||!selectedPeer)return;
  const message=$('realtext').value.trim();if(!message)return;
  if(!confirm('Отправить от '+selectedAccount.name+' в «'+selectedPeer.title+'»?'))return;
  await api('real-accounts/'+selectedAccount.id+'/dialogs/'+selectedPeer.id+'/messages','POST',{text:message});
  $('realtext').value='';await loadRealMessages();
});};
$('refresh').onclick=()=>run(refresh);
refresh().catch(e=>{$('error').textContent=e.message;$('error').hidden=false;$('status').textContent='НЕТ ДОСТУПА';$('greeting').textContent='Панель доступна только владельцу.';});
