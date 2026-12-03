(() => {
  'use strict';
  let token, cursor, identity, contacts=[], events=[], ice=[], peer, call, timer, pc, stream, incoming, candidates=[], overlay, polling=false, pendingLocal=[], announced=false;
  const media=new Audio(); media.autoplay=true;
  let muted=false, heartbeatAt=0, disconnectedAt=0, stopping=false;
  function account(){try{return location.pathname.startsWith('/employee/')?sessionStorage.getItem('klio_employee_token'):document.querySelector('#klioManage')?.dataset.token || JSON.parse(localStorage.getItem('klio_manage')||'{}').token;}catch(e){return null;}}
  async function api(body) {
    const url='/api/comms.php'+(!body&&cursor!==undefined?'?after='+cursor:'');
    const response=await fetch(url,{method:body?'POST':'GET',headers:{'X-Token':token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,cache:'no-store'});
    const data=await response.json(); if(!response.ok) throw Object.assign(Error(data.error||'Нет соединения'),{status:response.status}); return data;
  }
  const name=id=>contacts.find(x=>x.id===id)?.name||'Сотрудник';
  function signal(kind,more={}){return api({kind,to:peer,data:{call,...more}});}
  function end(){
    clearTimeout(timer); if(pc){pc.onicecandidate=null;pc.onconnectionstatechange=null;pc.close();} stream?.getTracks().forEach(t=>t.stop());
    pc=stream=call=peer=incoming=null; muted=false; heartbeatAt=0; disconnectedAt=0; candidates=[];pendingLocal=[];announced=false;media.srcObject=null;render();
  }
  async function stop(){if(stopping)return;stopping=true;const active=call;try{if(active)await signal('end');}finally{if(call===active)end();stopping=false;}}
  function expire(){clearTimeout(timer);timer=setTimeout(()=>stop().catch(end),60000);}
  async function connect(){
    const active=call; const captured=await navigator.mediaDevices.getUserMedia({audio:true});
    if(call!==active){captured.getTracks().forEach(t=>t.stop());throw Error('Вызов завершён');}
    stream=captured; pc=new RTCPeerConnection({iceServers:ice});
    stream.getTracks().forEach(t=>pc.addTrack(t,stream));pc.ontrack=e=>{media.srcObject=e.streams[0];media.play().catch(()=>{});};
    pc.onicecandidate=e=>{if(e.candidate&&call===active){const candidate=e.candidate.toJSON();if(!announced)pendingLocal.push(candidate);else signal('ice',{candidate}).catch(()=>{});}};
    pc.onconnectionstatechange=()=>{if(!pc)return;if(pc.connectionState==='connected'){clearTimeout(timer);disconnectedAt=0;}if(pc.connectionState==='disconnected'&&!disconnectedAt)disconnectedAt=Date.now();if(pc.connectionState==='failed'||pc.connectionState==='closed')stop().catch(end);render();};
  }
  async function announce(kind,description){
    await pc.setLocalDescription(description);
    await signal(kind,{sdp:pc.localDescription.sdp});
    announced=true;for(const candidate of pendingLocal.splice(0))await signal('ice',{candidate});
  }
  async function dial(to){
    if(call)return; if(!token||!identity||!contacts.some(c=>c.id===to))throw Error('Дождитесь подключения к сервису связи');peer=to;call=crypto.randomUUID();expire();render();
    try{await connect();const offer=await pc.createOffer();await announce('offer',offer);}
    catch(e){await stop().catch(end);throw e;}
  }
  async function drain(){while(candidates.length && pc?.remoteDescription) await pc.addIceCandidate(candidates.shift());}
  async function accept(){if(!incoming)return;const offer=incoming; incoming=null;
    try{await connect();await pc.setRemoteDescription({type:'offer',sdp:offer});await drain();const answer=await pc.createAnswer();await announce('answer',answer);render();}
    catch(e){await stop().catch(end);throw e;}
  }
  async function handle(e,initial){
    const data=JSON.parse(e.payload);
    if(e.kind==='message'){events.push({...e,text:data});if(!initial&&e.dest===identity&&!overlay)notice('Сообщение от '+name(e.sender));return;}
    if(e.dest!==identity)return;
    if(e.kind==='offer' && !call && Date.now()/1000-e.ts<55){
      peer=e.sender;call=data.call;incoming=data.sdp;expire();show();overlay.querySelector('select').value=peer;render();notice('Входящий вызов: '+name(peer));return;
    }
    if(data.call!==call||e.sender!==peer)return;
    if(e.kind==='end')end();
    if(e.kind==='answer'&&pc&&!pc.remoteDescription){await pc.setRemoteDescription({type:'answer',sdp:data.sdp});await drain();}
    if(e.kind==='ice'){candidates.push(data.candidate);await drain();}
  }
  function notice(text){let n=document.getElementById('klioNotice');if(!n){n=document.createElement('button');n.id='klioNotice';n.onclick=()=>{n.remove();show();};document.body.append(n);}n.textContent=text;setTimeout(()=>n.remove(),8000);}
  async function poll(){
    if(polling)return;polling=true;
    try{const current=account();if(current!==token){if(call)end();token=current;cursor=undefined;events=[];contacts=[];identity=null;overlay?.remove();overlay=null;}if(!token)return;
      const saved=token,initial=cursor===undefined,data=await api();if(saved!==account())return;
      identity=data.me;contacts=data.contacts;ice=data.ice;cursor??=0;
      const ended=new Set(data.events.filter(e=>e.kind==='end').map(e=>JSON.parse(e.payload).call));
      for(const e of data.events){cursor=Math.max(cursor,+e.id);if(e.kind!=='message'){const cid=JSON.parse(e.payload).call;if(initial&&(ended.has(cid)||!data.active_calls?.[cid]))continue;if(e.kind==='offer'&&data.active_calls?.[cid]!=='ringing')continue;}await handle(e,initial);}
      if(call&&pc?.connectionState==='connected'&&Date.now()-heartbeatAt>25000){const active=call;try{await signal('heartbeat');heartbeatAt=Date.now();}catch(e){if(call===active&&[401,403,409].includes(e.status))end();}}
      if(disconnectedAt&&Date.now()-disconnectedAt>20000)stop().catch(end);
      render();
    }catch(e){if([401,403].includes(e.status)){end();events=[];contacts=[];identity=null;overlay?.remove();overlay=null;}if(overlay)overlay.querySelector('output').textContent=e.message;}finally{polling=false;}
  }
  function show(){if(!overlay){overlay=document.createElement('dialog');overlay.id='klioComms';
    overlay.innerHTML='<header><b>Сообщения и звонки</b><button data-act="close">Закрыть</button></header><select aria-label="Собеседник"></select><section></section><textarea placeholder="Сообщение" aria-label="Сообщение"></textarea><footer><button data-act="send">Отправить</button><button data-act="dial">Позвонить в КЛИО</button><button data-act="tel">Позвонить по телефону</button><button data-act="phone">Мой номер</button></footer><aside></aside><output></output>';
    document.body.append(overlay);overlay.showModal();overlay.oncancel=e=>{e.preventDefault();close();};overlay.querySelector('select').onchange=render;
    overlay.onclick=async e=>{const act=e.target.dataset.act;if(!act)return;const to=overlay.querySelector('select').value,box=overlay.querySelector('textarea');
      try{if(act==='close')return close();if(act==='accept')return await accept();if(act==='end')return await stop();
        if(act==='mute'&&stream){muted=!muted;stream.getAudioTracks().forEach(t=>{t.enabled=!muted;});render();return;}
        if(act==='phone'){const num=prompt('Ваш номер для обычных звонков');if(num)await api({kind:'phone',data:num.replace(/[ ()-]/g,'')});return;}
        if(!to)throw Error('Выберите собеседника');
        if(act==='send'&&box.value.trim()){await api({kind:'message',to,data:box.value.trim()});box.value='';await poll();}
        if(act==='dial')await dial(to);
        if(act==='tel'){const phone=contacts.find(x=>x.id===to)?.phone||prompt('Номер телефона '+name(to));if(phone){const n=phone.replace(/[ ()-]/g,'');if(!/^\+?\d{7,15}$/.test(n))throw Error('Проверьте номер');location.href='tel:'+n;}}
      }catch(err){if(overlay)overlay.querySelector('output').textContent=err.message;}
    };}render();poll();}
  function close(){if(call){notice('Сначала завершите звонок');return;}overlay?.remove();overlay=null;}
  function render(){if(!overlay)return;const select=overlay.querySelector('select'),selected=select.value;
    select.replaceChildren(...contacts.map(c=>new Option(c.name,c.id)));if(contacts.some(c=>c.id===selected))select.value=selected;
    const list=overlay.querySelector('section');list.replaceChildren(...events.filter(e=>e.sender===select.value||e.dest===select.value).map(e=>{const p=document.createElement('p');p.textContent=(e.sender===identity?'Вы':name(e.sender))+': '+e.text;return p;}));
    const status=overlay.querySelector('aside');status.replaceChildren();if(call){status.append((incoming?'Входящий звонок':pc?.connectionState==='connected'?'Идёт разговор':'Соединение')+' · '+name(peer)+' ');for(const [act,label] of [...(incoming?[['accept','Ответить']]:[]),...(stream?[['mute',muted?'Включить микрофон':'Выключить микрофон']]:[]),['end',incoming?'Отклонить':'Завершить']]){const b=document.createElement('button');b.dataset.act=act;b.textContent=label;status.append(b);}}
  }
  document.addEventListener('click',e=>{if(e.target.closest('[data-klio-comms]'))show();});
  window.addEventListener('klio-open-comms',()=>{if(account())show();});
  let deepLink=new URLSearchParams(location.search).get('open')==='comms';
  setInterval(()=>{if(deepLink&&account()){deepLink=false;show();}poll();},2000);poll();
})();
