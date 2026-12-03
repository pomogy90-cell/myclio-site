/* Stage 8 shared account UI. Same V4 identity and gift lifecycle on site and app.
 * Server is authoritative; no localStorage token, password, name or phone. */
(() => {
'use strict';
const host=document.getElementById('klio-client-account');if(!host)return;
const root=host.attachShadow({mode:'open'});
const native=location.pathname.startsWith('/app/');
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const css=document.createElement('style');
css.textContent=':host{display:block;color:#3c352f;font:16px/1.45 system-ui,sans-serif;--wine:#7d2a35;--gold:#e8c98a;--line:#d3c7b4}*{box-sizing:border-box} .wrap{max-width:920px;margin:auto;padding:16px 0 24px}.hero{background:linear-gradient(135deg,#58202d,#7d2a35);color:#f8f3e9;padding:24px;border-radius:18px;margin-bottom:14px}.tag{font-size:11px;letter-spacing:.16em;color:#e8c98a;text-transform:uppercase}h2,h3,p{margin:0 0 12px}h2{font-size:24px}h3{font-size:17px}.card{background:#f8f3e9;border:1px solid var(--line);border-radius:16px;padding:16px;margin:12px 0}.muted{color:#817467;font-size:13px}.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}button{font:inherit;border:1px solid var(--line);border-radius:12px;padding:10px 14px;background:#fffaf0;color:#58202d;cursor:pointer}button.primary,button.on{background:var(--wine);color:white;border-color:var(--wine)}button:disabled{opacity:.55;cursor:default}label{display:block;font-size:13px;margin:12px 0 4px}input:not([type=checkbox]){display:block;width:100%;padding:12px;font:inherit;color:#3c352f;border:1px solid var(--line);border-radius:10px;background:#fffdfa}input[type=checkbox]{accent-color:#7d2a35}form button{margin-top:14px} .phone{display:flex;align-items:center;background:#fffdfa;border:1px solid var(--line);border-radius:10px;padding-left:12px}.phone input{border:0;border-radius:10px;min-width:0}.notice{min-height:20px;color:#a12743;font-size:14px}.visit{border-top:1px solid var(--line);padding:12px 0}.visit b{display:block}.pill{display:inline-block;background:#e9dfcd;color:#58202d;border-radius:16px;padding:4px 10px;font-size:12px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.gift{border:1px solid var(--line);border-radius:14px;padding:12px;background:#fffaf0}.gift button{width:100%;margin-top:8px}.nav{display:flex;gap:6px;overflow:auto;padding:4px 0}.nav button{font-size:13px;white-space:nowrap}.full{width:100%}@media(min-width:700px){.grid{grid-template-columns:repeat(4,minmax(0,1fr))}}';
root.append(css);
const view=document.createElement('div');view.className='wrap';root.append(view);
let snapshot=null,gifts=null,tab='home',mode='login',busy=false,epoch=0,pending=null,loaded=false,errorText='';
const ids=['zapis','bk','ct','cert','b','sh','a'];
const nativePush=native?window.KlioClientPush:null;
let pushBusy=false,pushKey='',pushAt=0;
function clearPush(){pushKey='';pushAt=0;try{nativePush?.clear();}catch(e){}}
async function syncPush(){
 if(!nativePush||!snapshot?.client||pushBusy)return;
 const id=snapshot.client.id,stamp=epoch;let fcm;try{fcm=nativePush.token();}catch(e){return;}
 if(!fcm)return;
 const key=id+'|'+fcm;if(pushKey===key&&Date.now()-pushAt<60000)return;
 pushBusy=true;
 try{const j=await api('push_register',{fcm});if(epoch===stamp&&snapshot?.client?.id===id&&nativePush.token()===fcm){nativePush.bind(j.binding);pushKey=key;pushAt=Date.now();}}catch(e){if(e.status===401)clearPush();}finally{pushBusy=false;}
}
const requestKeys=new Map();
function keyFor(type,fields){const k=JSON.stringify([snapshot?.client?.id||'guest',type,fields]);if(!requestKeys.has(k)){if(requestKeys.size>=32)requestKeys.delete(requestKeys.keys().next().value);requestKeys.set(k,crypto.randomUUID());}return requestKeys.get(k);}
function accepted(type,fields){requestKeys.delete(JSON.stringify([snapshot?.client?.id||'guest',type,fields]));window.dispatchEvent(new Event('klio-client-booking-accepted'));}
const labels={pending_confirmation:'Ожидает подтверждения',confirmed:'Подтверждена',planned:'Подтверждена',completed:'Услуга оказана',canceled:'Отменена',noshow:'Неявка',deleted:'Удалена',processed:'Обработана',active:'Доступен',reserved:'Закреплён за записью',used:'Использован',expired:'Истёк'};
const services=[['hair','Парикмахерский зал'],['manicure','Маникюр'],['pedicure','Педикюр'],['massage','Массаж'],['cosmetology','Косметология'],['brows','Макияж и брови'],['tan','Солярий'],['spa','СПА']];
const visible=()=>native?host.closest('.screen')?.classList.contains('active'):location.hash==='#page-account';
async function api(action,body={}){
 const r=await fetch('/api/client-account.php',{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,...body})});
 const j=await r.json().catch(()=>({}));if(!r.ok)throw Object.assign(new Error(j.error||'Сервис временно недоступен'),{status:r.status});return j;
}
function clearFields(){
 for(const p of ids)for(const suffix of ['Name','Phone']){
   const el=document.getElementById(p+suffix);if(!el||el.dataset.klioAccount!=='1')continue;
   el.value='';el.readOnly=false;delete el.dataset.klioAccount;
 }
 try{localStorage.removeItem('klio_prof');}catch(e){}
 if(native&&typeof renderQuick==='function')renderQuick();
}
function fill(){
 const c=snapshot?.client;if(!c)return;
 for(const p of ids)for(const [suffix,value] of [['Name',c.name],['Phone',c.phone]]){
   const el=document.getElementById(p+suffix);if(!el)continue;
   el.value=value;el.dataset.klioAccount='1';el.readOnly=true;
 }
}
function changed(){window.dispatchEvent(new Event('klio-client-session-changed'));}
function install(j){
 const old=snapshot?.client;const c=j?.client;
 if(old?.id!==c?.id){clearPush();clearFields();requestKeys.clear();gifts=null;tab='home';}
 snapshot=j;loaded=true;
 if(c){fill();syncPush();}else{clearPush();if(old)clearFields();}
 if(old?.id!==c?.id||old?.name!==c?.name||old?.phone!==c?.phone)changed();
}
function msg(s){errorText=s;const el=root.querySelector('[role=status]');if(el)el.textContent=s;}
function render(force=false){
 if(!visible()&&!force)return;
 if(busy&&!force)return;
 const c=snapshot?.client;
 if(!loaded){view.innerHTML='<div class="card">Загрузка личного кабинета…</div>';return;}
 const hero='<div class="hero"><div class="tag">Клуб КЛИО</div><h2>'+esc(c?'Здравствуйте, '+c.name:'Красота начинается с заботы о себе')+'</h2><p>Ваш личный кабинет, записи и подарки</p></div>';
 if(!c){
   view.innerHTML=hero+'<div class="card"><div class="row"><button data-mode="login" class="'+(mode==='login'?'on':'')+'">Вход</button><button data-mode="register" class="'+(mode==='register'?'on':'')+'">Регистрация</button></div><form id="auth">'+(mode==='register'?'<label>Имя<input name="name" autocomplete="name" minlength="2" maxlength="80" required></label><label>Телефон</label><div class="phone"><span>+7</span><input name="phone" type="tel" inputmode="numeric" autocomplete="tel-national" pattern="9[0-9]{9}" maxlength="10" required placeholder="9000000000"></div>':'')+'<label>Логин<input name="login" autocomplete="username" required maxlength="32" '+(mode==='register'?'pattern="[a-zA-Z][a-zA-Z0-9_.\\-]{2,31}"':'')+'></label><label>Пароль<input name="password" type="password" autocomplete="'+(mode==='register'?'new-password':'current-password')+'" minlength="8" maxlength="72" required></label>'+(mode==='register'?'<label><input name="consent" type="checkbox" required> Согласен на обработку персональных данных</label>':'')+'<button class="primary full" type="submit">'+(mode==='register'?'Создать личный кабинет':'Войти')+'</button></form><p class="notice" role="status">'+esc(errorText)+'</p><p class="muted">Вход без SMS. Номер телефона не подтверждён и не открывает доступ к старым записям.</p></div>';
   const phone=root.querySelector('[name=phone]');if(phone){phone.addEventListener('input',()=>{phone.value=phone.value.replace(/\D/g,'').replace(/^[78]/,'').slice(0,10);});}
   return;
 }
 if(!c.login){view.innerHTML=hero+'<form id="choose-login" class="card"><h3>Придумайте уникальный логин</h3><label>Логин<input name="login" required minlength="3" maxlength="32"></label><button class="primary">Сохранить</button></form><button data-action="logout">Выйти</button><p role="status" class="notice">'+esc(errorText)+'</p>';return;}
 const tabs=[['home','Главная'],['requests','Заявки'],['visits','Посещения'],['gifts','Подарки и скидки'],['profile','Профиль']];
 const nav='<div class="nav">'+tabs.map(([id,t])=>'<button data-tab="'+id+'" class="'+(id===tab?'on':'')+'">'+t+'</button>').join('')+'</div>';
 const rows=list=>list.length?list.map(v=>'<article class="visit"><b>'+esc(v.service||'Посещение салона')+'</b><p class="muted">'+esc([v.date,v.start,v.end?'– '+v.end:'',v.master].filter(Boolean).join(' · '))+'</p><span class="pill">'+esc(labels[v.status]||'Запись')+'</span>'+(v.loyalty?'<p class="muted">'+esc(v.loyalty.title)+(v.loyalty.total!=null?' · '+esc(v.loyalty.total)+' ₽':'')+'</p>':'')+'</article>').join(''):'<p class="muted">Пока нет записей.</p>';
 const historyUnavailable=snapshot.history_status!=='available';
 const history=(list)=>historyUnavailable?'<p class="notice">История временно недоступна. Попробуйте обновить.</p>':rows(list);
 let inner='';
 if(tab==='home')inner='<div class="card"><h3>Мои предстоящие посещения</h3>'+history((snapshot.visits||[]).filter(x=>x.upcoming))+'<button class="primary full" data-action="book">Новая запись</button></div><div class="card"><h3>Мои заявки</h3>'+history((snapshot.requests||[]).filter(x=>x.status==='pending_confirmation'))+'<p class="muted">Администратор свяжется с вами для подтверждения.</p></div>';
 if(tab==='requests')inner='<div class="card"><h3>Заявки</h3>'+history(snapshot.requests||[])+'</div>';
 if(tab==='visits')inner='<div class="card"><h3>Предстоящие записи</h3>'+history((snapshot.visits||[]).filter(x=>x.upcoming))+'</div><div class="card"><h3>История посещений</h3>'+history((snapshot.visits||[]).filter(x=>!x.upcoming))+'</div>';
 if(tab==='gifts')inner='<div class="card"><h3>Декабрь подарков</h3><p class="muted">Тестовая акция. Реальные условия требуют утверждения салоном.</p>'+(gifts?'<div class="grid">'+services.map(([id,t])=>{const p=gifts.prizes.find(x=>x.service===id);return '<div class="gift"><b>'+esc(t)+'</b>'+(p?'<p>'+esc(p.title)+'</p><span class="pill">'+esc(labels[p.status]||p.status)+'</span><p class="muted">До '+esc(p.expires)+'</p>':gifts.active?'<button data-draw="'+id+'">Открыть подарок</button>':'<p class="muted">Акция не активна</p>')+'</div>';}).join('')+'</div>':'<p class="muted">Загрузка подарков…</p><button data-action="refresh">Обновить</button>')+'</div>';
 if(tab==='profile')inner='<form id="profile" class="card"><h3>Мой профиль</h3><label>Имя<input name="name" required minlength="2" maxlength="80" value="'+esc(c.name)+'"></label><label>Телефон<input readonly value="'+esc(c.phone)+'"></label><label>Логин<input readonly value="'+esc(c.login)+'"></label><label>Дата рождения<input name="birthday" type="date" value="'+esc(c.birthday)+'"></label><label><input name="reminders" type="checkbox" '+(c.reminders?'checked':'')+'> Напоминания о посещениях</label><button class="primary">Сохранить</button></form>';
 if(tab==='profile'&&nativePush)inner+='<div class="card"><button data-action="enable-push">Подключить уведомления</button><p class="muted">Подтверждения и изменения записи. Напоминания — по настройке профиля.</p></div>';
 view.innerHTML=hero+nav+inner+'<p class="notice" role="status">'+esc(errorText)+'</p><div class="row"><button data-action="refresh">Обновить</button><button data-action="logout">Выйти</button></div>';
}
async function refresh(force=false){
 if(busy)return;if(pending)return pending;
 const stamp=epoch;
 pending=(async()=>{
  try{
   const j=await api('me');if(stamp!==epoch)return;
   const old=JSON.stringify(snapshot);install(j);errorText='';
   if(force||old!==JSON.stringify(snapshot)){if(tab!=='profile'||force)render();}
   if(tab==='gifts'){const g=await api('gift_state');if(stamp!==epoch)return;const same=JSON.stringify(gifts)===JSON.stringify(g);gifts=g;if(!same||force)render();}
  }catch(e){
   if(stamp!==epoch)return;
   if(e.status===401){const shouldRender=!loaded||!!snapshot;install(null);errorText='';if(shouldRender||force)render();}
   else {if(snapshot){snapshot={client:snapshot.client,history_status:'unavailable',requests:[],visits:[]};gifts=null;}loaded=true;errorText=e.message;render();}
  }finally{if(stamp===epoch)pending=null;}
 })();
 return pending;
}
async function execute(fn){
 if(busy)return;busy=true;const previous=pending;if(previous)await previous;epoch++;pending=null;errorText='';view.querySelectorAll('button').forEach(b=>b.disabled=true);
 try{await fn();}catch(e){errorText=e.message;}
 finally{busy=false;render(true);}
}
root.addEventListener('click',e=>{
 const b=e.target.closest('button');if(!b||busy)return;
 if(b.dataset.mode){mode=b.dataset.mode;errorText='';render();return;}
 if(b.dataset.tab){tab=b.dataset.tab;errorText='';render();if(tab==='gifts')refresh(true);return;}
 if(b.dataset.draw){execute(async()=>{const j=await api('gift_draw',{service:b.dataset.draw});gifts=j.state;changed();});return;}
 if(b.dataset.action==='logout'){execute(async()=>{await api('logout');install(null);mode='login';});return;}
 if(b.dataset.action==='enable-push'){try{nativePush?.enable();pushAt=0;syncPush();msg('Разрешите уведомления в настройках Android.');}catch(e){}return;}
 if(b.dataset.action==='refresh'){refresh(true);return;}
 if(b.dataset.action==='book'){fill();if(native&&typeof go==='function')go('s-book');else location.hash='#page-zapis';}
});
root.addEventListener('submit',e=>{
 e.preventDefault();const f=e.target;if(!f.reportValidity())return;const v=Object.fromEntries(new FormData(f));
 execute(async()=>{
  if(f.id==='auth'){
   const j=await api(mode,{login:v.login,password:v.password,...(mode==='register'?{name:v.name,phone:'+7'+v.phone,consent:v.consent==='on'}:{})});install(j);tab='home';
  }else if(f.id==='profile'){install(await api('update_profile',{name:v.name,birthday:v.birthday,reminders:v.reminders==='on'}));}
  else if(f.id==='choose-login'){install(await api('set_login',{login:v.login}));}
 });
});
if(location.protocol==='file:'){loaded=true;errorText='Для личного кабинета откройте приложение через защищённый HTTPS-адрес.';render(true);return;}
window.KlioClientAccount={fill,refresh,keyFor,accepted};
try{localStorage.removeItem('klio_prof');}catch(e){}
window.addEventListener('hashchange',()=>{fill();if(visible())render();refresh(visible());});
window.addEventListener('pageshow',()=>{fill();refresh(visible());});
window.addEventListener('klio-client-booking-accepted',()=>refresh(true));
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh(visible());});
document.addEventListener('click',()=>{fill();if(visible()&&!loaded)render();},true);
if(native){new MutationObserver(()=>{if(visible()){render();refresh(true);}else fill();}).observe(host.closest('.screen'),{attributes:true,attributeFilter:['class']});}
setInterval(()=>{if(!document.hidden)refresh(false);},15000);
render();refresh(true);
})();
