const tg = window.Telegram?.WebApp;
const $ = id => document.getElementById(id);
if (tg) { tg.ready(); tg.expand(); }
async function refresh() {
  $('refresh').disabled = true;
  try {
    if (!tg?.initData) throw new Error('Открой панель кнопкой /start в личном чате с ботом.');
    const r = await fetch('/api/dashboard', {headers:{Authorization:'tma '+tg.initData},cache:'no-store'});
    const data = await r.json();
    if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Ошибка авторизации.');
    $('greeting').textContent = 'Привет, '+(data.owner.name || 'владелец')+'. Доступ подтверждён.';
    $('status').textContent = 'ДОСТУП OK'; $('status').classList.add('ok');
    $('botstate').textContent = data.bot_connected ? 'Online' : 'Offline';
    $('botstate').classList.toggle('good',data.bot_connected);
    $('botname').textContent = data.bot_username ? '@'+data.bot_username : 'Нет соединения';
    $('ownerid').textContent = 'ID '+data.owner.id;
    $('accounts').textContent = data.accounts;
    $('error').hidden = true; $('dashboard').hidden = false;
  } catch (e) {
    $('error').textContent = e.message || 'Ошибка соединения.'; $('error').hidden = false; $('dashboard').hidden = true;
    $('status').textContent = 'НЕТ ДОСТУПА'; $('status').classList.remove('ok'); $('greeting').textContent = 'Панель доступна только владельцу.';
  } finally { $('refresh').disabled = false; }
}
$('refresh').addEventListener('click',refresh); refresh();
