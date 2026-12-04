const KlioPhoto=(()=>{
  const offline=document.documentElement.hasAttribute('data-local-klio');
  const initial='legacy-70a252325340171b88ddb888', angel='Ангелина Мастер маникюра';
  const cache=new Map(), names=new Map(), oldKey='klio-profile-';
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fresh=id=>({portrait:offline&&id===initial?'/app/img/angelina.jpg':'',specialty:offline&&id===initial?'Ногтевой сервис':'',techniques:'',status:'',since:'',works:[],docs:[],version:0});
  let db;
  function database(){return db ||= new Promise((resolve,reject)=>{const r=indexedDB.open('klio-master-cards',1);r.onupgradeneeded=()=>r.result.createObjectStore('cards');r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error);});}
  async function local(id,data){
    const base=await database();
    return new Promise((resolve,reject)=>{const tx=base.transaction('cards',data?'readwrite':'readonly'),store=tx.objectStore('cards'),r=store.get(id);let result;
      r.onsuccess=()=>{result=r.result||{...fresh(id),...JSON.parse(localStorage.getItem(oldKey+id)||'{}')};
        if(data){if(data.version!==result.version){tx.abort();return;}result={...data,version:data.version+1};store.put(result,id);}};
      tx.oncomplete=()=>resolve(result);tx.onabort=tx.onerror=()=>reject(Error('Не удалось сохранить. Откройте раздел заново и проверьте свободное место.'));});
  }
  async function access(id,data,token){
    let value;
    if(offline)value=await local(id,data);
    else{
      const r=await fetch('/api/master-card.php?id='+encodeURIComponent(id),{method:data?'POST':'GET',headers:{'Content-Type':'application/json','X-Token':token||''},body:data?JSON.stringify(data):undefined,cache:'no-store'});
      const j=await r.json();if(!r.ok)throw Error(j.error||'Не удалось открыть карточку');value={...fresh(id),...j};
    }
    cache.set(id,value);return value;
  }
  function register(list){list.forEach(p=>{if(p.id)names.set(p.name,p.id);});}
  if(offline){const saved=JSON.parse(localStorage.getItem('klio-roster')||'[]');register([{"name": "Ира Парикмахер", "id": "legacy-cab4727c1c363a99d63b754a", "active": true}, {"name": "Наталья Косметолог", "id": "legacy-68b3951ffd32914376216f35", "active": true}, {"name": "Ангелина Мастер маникюра", "id": "legacy-70a252325340171b88ddb888", "active": true}, {"name": "Роман масажист", "id": "legacy-97f3206a49bc87513a0fa5a8", "active": true}, {"name": "Дина Масажист", "id": "legacy-eb40a6998b82f6ceba3da718", "active": true}]);register(saved);}
  function roster(list){names.clear();register(list);if(offline)localStorage.setItem('klio-roster',JSON.stringify(list.map(({id,name,active,services,configured})=>({id,name,active,services,configured}))));}
  function identity(n,id){return id||names.get(n);}
  const loads=new Map();
  function image(n,size,id){
    id=identity(n,id);if(!id)return '';
    const url=cache.get(id)?.portrait||fresh(id).portrait;
    if(!cache.has(id)&&!loads.has(id)){
      loads.set(id,access(id).then(v=>{
        for(const img of document.querySelectorAll('[data-portrait-id]'))if(img.dataset.portraitId===id&&v.portrait){img.src=v.portrait;img.hidden=false;}
      }).catch(()=>{}).finally(()=>loads.delete(id)));
    }
    return '<img class="klio-portrait" data-portrait-id="'+esc(id)+'" '+(url?'src="'+esc(url)+'"':'hidden')+' alt="Портрет мастера" style="width:'+size+'px;height:'+size+'px;border-radius:50%;vertical-align:middle;object-fit:cover">';
  }
  function card(n,id){id=identity(n,id);if(!id)return '';return '<button type="button" class="staff-view" data-master-profile="'+esc(id)+'" data-staff-name="'+esc(n)+'">'+image(n,48,id)+' Посмотреть карточку мастера ›</button>';}
  function bindPreview(box,n,id){box.innerHTML=card(n,id);}
  const textFields=[['specialty','Специализация'],['techniques','Направления и техники'],['status','Квалификация / профессиональный статус'],['since','Год начала практики']];
  function view(n,id,data){
    const d=document.createElement('dialog');d.className='klio-file';d.setAttribute('aria-label','Карточка мастера');
    d.innerHTML='<header><div class="wm"></div><span class="brand">КЛИО</span><button type="button" class="x" aria-label="Закрыть">×</button><div class="hero">'+(data.portrait?'<img class="face" src="'+esc(data.portrait)+'" alt="Портрет мастера">':'')+'<div><h2>'+esc(n)+'</h2>'+esc(data.specialty||n)+'</div></div></header><nav></nav><main></main>';
    if(data.docs[0])d.querySelector('.wm').style.backgroundImage='url("'+data.docs[0].url+'")';
    const main=d.querySelector('main');
    function show(k){d.querySelectorAll('nav button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.k===k)));main.replaceChildren();
      if(k==='profile'){main.innerHTML='<h3>Профессиональный профиль</h3><dl>'+textFields.map(([key,label])=>'<div><dt>'+label+'</dt><dd>'+esc(data[key]||'Пока не указано')+'</dd></div>').join('')+'</dl>'+((data.services||[]).length?'<h3>Услуги специалиста</h3><ul>'+data.services.map(s=>'<li>'+esc(s.name)+'</li>').join('')+'</ul>':'');return;}
      const rows=data[k];if(!rows.length){main.textContent=k==='works'?'Работы пока не добавлены.':'Дипломы и сертификаты пока не добавлены.';return;}
      const grid=document.createElement('div');grid.className='gallery';main.append(grid);rows.forEach(x=>{const b=document.createElement('button');b.className='tile';b.innerHTML='<img alt="" src="'+esc(x.url)+'"><span>'+esc(x.title)+'</span>';b.onclick=()=>{main.innerHTML='<img class="expanded" src="'+esc(x.url)+'" alt="'+esc(x.title)+'"><p>'+esc(x.title)+'</p><button class="action">Назад</button>';main.querySelector('button').onclick=()=>show(k);};grid.append(b);});}
    for(const [k,label] of [['profile','Профиль'],['works','Работы'],['docs','Дипломы']]){const b=document.createElement('button');b.textContent=label;b.dataset.k=k;b.onclick=()=>show(k);d.querySelector('nav').append(b);}
    show('profile');d.querySelector('.x').onclick=()=>d.close();d.onclose=()=>d.remove();document.body.append(d);d.showModal();
  }
  document.addEventListener('click',async e=>{const b=e.target.closest('[data-master-profile]');if(!b)return;try{const data=await access(b.dataset.masterProfile);view(data.name||b.dataset.staffName,b.dataset.masterProfile,data);}catch{b.textContent='Не удалось открыть. Повторить';}});
  async function compress(file,longSide){
    const url=URL.createObjectURL(file);try{const im=new Image();im.src=url;await im.decode();const scale=Math.min(1,longSide/Math.max(im.width,im.height)),c=document.createElement('canvas');c.width=Math.max(1,Math.round(im.width*scale));c.height=Math.max(1,Math.round(im.height*scale));const ctx=c.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(im,0,0,c.width,c.height);return c.toDataURL('image/jpeg',.83);}finally{URL.revokeObjectURL(url);}
  }
  async function editor(host,p,token,saveAll){
    const box=document.createElement('div');box.className='staff-editor';host.querySelector('.sp-cats').after(box);
    let data=p._card;
    try{if(!data)data=p.id?await access(p.id,null,token):fresh('');}catch{box.textContent='Не удалось загрузить карточку. ';const retry=document.createElement('button');retry.textContent='Повторить';box.append(retry);retry.onclick=()=>{box.remove();editor(host,p,token,saveAll);};return;}
    data=typeof structuredClone==='function'?structuredClone(data):JSON.parse(JSON.stringify(data));p._card=data;
    box.innerHTML='<h3>Карточка специалиста</h3><section><h4>Портрет</h4><div class="staff-avatar"></div><label>Загрузить фото мастера<input type="file" accept="image/*"></label></section><section><h4>Профессиональный профиль</h4></section><section><h4>Фотографии работ</h4></section><section><h4>Дипломы и сертификаты</h4></section><button type="button" class="mng-btn gold staff-save">Сохранить карточку</button><output aria-live="polite"></output>';
    const sections=box.querySelectorAll('section'),output=box.querySelector('output'),save=box.querySelector('.staff-save');let busy=0;
    function status(msg){output.textContent=msg;}box.addEventListener('input',()=>p.cardDirty=true);box.addEventListener('change',()=>p.cardDirty=true);
    function preview(){box.querySelector('.staff-avatar').innerHTML=data.portrait?'<img alt="Портрет" src="'+esc(data.portrait)+'">':'';}preview();
    function upload(input,apply,limit){input.onchange=async()=>{if(!input.files[0])return;busy++;box.dataset.uploadBusy='1';save.disabled=true;try{const url=await compress(input.files[0],limit);apply(url,input.files[0].name);status('Изменения готовы к сохранению.');}catch{status('Не удалось прочитать изображение. Выберите JPEG или PNG.');}finally{input.value='';busy--;box.dataset.uploadBusy=busy?'1':'0';save.disabled=busy>0;}};}
    upload(sections[0].querySelector('input'),url=>{data.portrait=url;preview();},640);
    textFields.forEach(([key,label])=>{const l=document.createElement('label');l.textContent=label;const field=document.createElement('input');field.value=data[key];field.maxLength=180;field.name=key;if(key==='since'){field.type='number';field.min='1900';field.max=new Date().getFullYear();}field.oninput=()=>{data[key]=field.value;};l.append(field);sections[1].append(l);});
    for(const [k,node] of [['works',sections[2]],['docs',sections[3]]]){const list=document.createElement('div');node.append(list);
      function draw(){list.replaceChildren();data[k].forEach((row,i)=>{const entry=document.createElement('div');entry.className='staff-media';entry.innerHTML='<img alt="" src="'+esc(row.url)+'"><label>'+(k==='docs'?'Название, организация и год':'Название работы')+'<input maxlength="160"></label><button type="button">Убрать</button>';const inp=entry.querySelector('input');inp.value=row.title;inp.oninput=()=>row.title=inp.value;entry.querySelector('button').onclick=()=>{p.cardDirty=true;data[k].splice(i,1);draw();};list.append(entry);});}
      draw();const l=document.createElement('label');l.textContent=k==='docs'?'Загрузить диплом или сертификат':'Добавить фотографию работы';const input=document.createElement('input');input.type='file';input.accept='image/*';l.append(input);node.append(l);
      upload(input,(url,title)=>{data[k].push({url,title:title.replace(/\.[^.]+$/,'')});draw();},k==='docs'?1600:1200);}
    save.onclick=async()=>{if(!box.querySelector('[name=since]').reportValidity())return;if(saveAll){saveAll();return;}if(!p.id){status('Материалы подготовлены. Для нового сотрудника выберите услуги и нажмите «Сохранить список».');return;}
      save.disabled=true;try{const result=await access(p.id,data,token);data.version=result.version;p.cardDirty=false;status('Карточка сохранена.');}catch(e){status(e.message);}finally{save.disabled=false;}};
  }
  return {image,card,editor,roster,access,bindPreview,invalidate:()=>cache.clear()};
})();
