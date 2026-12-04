(function(g){
'use strict';
var data={services:[],masters:[]},pending=null,ready=false;
function norm(s){return String(s||'').toLowerCase().trim();}
function categoriesFor(s){
 var d=norm(s.dir),n=norm(s.name);
 if(d==='ногтевой сервис'){
   if(/педикюр|стоп|пальчик/.test(n))return ['Педикюр'];
   if(/маникюр|наращивание|моделирование|укрепление/.test(n))return ['Маникюр'];
   return ['Дополнительные услуги ногтевого сервиса'];
 }
 return [s.dir];
}
function matches(category,s){
 var c=norm(category),d=norm(s.dir);
 if(c==='маникюр'||c==='педикюр'||c==='дополнительные услуги ногтевого сервиса')return categoriesFor(s).some(x=>norm(x)===c);
 if(c==='макияж / брови'||c==='макияж и брови')return d==='визаж'||d==='брови, ресницы';
 if(c==='массаж'||c==='массаж / спа'||c==='спа-программы')return d==='массаж и спа';
 if(c==='парикмахерские услуги')return d==='парикмахерский зал';
 return c===d;
}
function groups(list){
 var m=new Map();list.forEach(s=>categoriesFor(s).forEach(c=>{if(!m.has(c))m.set(c,[]);m.get(c).push(s);}));
 return Array.from(m,([cat,services])=>({cat,services}));
}
function categories(){return groups(data.services).map(g=>g.cat);}
function refresh(){
 if(pending)return pending;
 pending=fetch('/api/masters.php',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('catalog');return r.json();}).then(j=>{
 if(!j.ok||!Array.isArray(j.services)||!Array.isArray(j.masters))throw Error('catalog');
 if(JSON.stringify(j)!==JSON.stringify(data)&&typeof KlioPhoto!=='undefined'&&KlioPhoto.invalidate)KlioPhoto.invalidate();
 data=j;ready=true;return true;
 }).catch(()=>{data={services:[],masters:[]};ready=false;return false;}).finally(()=>{pending=null;});return pending;
}
function rows(category,id){return data.services.filter(s=>matches(category,s)&&(!id||data.masters.some(m=>m.id===id&&m.services.some(x=>x.dir===s.dir&&x.name===s.name))));}
function masters(category,row){return data.masters.filter(m=>m.services.some(s=>row?s.dir===row.dir&&s.name===row.name:matches(category,s)));}
function selectRows(select,category,id,keep){
 var list=rows(category,id),sig=JSON.stringify(list);
 if(select.dataset.catalogRows!==sig){select.replaceChildren(new Option('Уточнить при записи',''));list.forEach(s=>select.add(new Option(s.name+(s.price?' · '+s.price:''),JSON.stringify([s.dir,s.name]))));select.dataset.catalogRows=sig;}
 select.value=keep&&Array.from(select.options).some(o=>o.value===keep)?keep:'';
}
function row(select){try{var a=JSON.parse(select.value);return {dir:a[0],name:a[1]};}catch(e){return null;}}
function fillMasters(select,category,detail,keep){
 var list=masters(category,detail),sig=JSON.stringify([category,list.map(m=>[m.id,m.name])]);
 if(select.dataset.catalogMasters!==sig){select.replaceChildren(new Option(category==='Солярий'?'Без мастера':'Любой мастер',''));list.forEach(m=>select.add(new Option(m.name,m.id)));select.dataset.catalogMasters=sig;}
 select.value=keep&&Array.from(select.options).some(o=>o.value===keep)?keep:'';
}
function message(category,list){return !ready?'Справочник мастеров временно недоступен.':category==='Солярий'?'':!list.length?'Для выбранной услуги пока нет назначенных специалистов. Администратор поможет с записью.':'';}
function bind(category,detail,master){
 var preview=document.createElement('div');preview.className='klio-booking-masters';master.closest('label').after(preview);
 function paint(){
 var d=row(detail),list=masters(category.value,d);fillMasters(master,category.value,d,master.value);
 var sig=JSON.stringify([ready,category.value,list.map(m=>[m.id,m.name,m.card_revision]),data.version]);
 if(preview.dataset.signature!==sig){
 preview.replaceChildren();preview.dataset.signature=sig;
 var msg=message(category.value,list);if(msg){var p=document.createElement('p');p.className='klio-master-note';p.textContent=msg;preview.append(p);}
 if(typeof KlioPhoto!=='undefined')list.forEach(m=>{
 var item=document.createElement('div');item.className='klio-booking-person';
 var b=document.createElement('button');b.type='button';b.className='klio-master-select';b.textContent=m.name;b.onclick=()=>{master.value=m.id;master.dispatchEvent(new Event('change',{bubbles:true}));};
 item.append(b);var card=document.createElement('div');card.innerHTML=KlioPhoto.card(m.name,m.id);item.append(card);preview.append(item);
 });
 }
 }
 category.addEventListener('change',()=>{master.value='';selectRows(detail,category.value,'','');paint();});
 detail.addEventListener('change',paint);
 return function(){var keep=category.value;categories().forEach(c=>{if(!Array.from(category.options).some(o=>norm(o.value)===norm(c)))category.add(new Option(c,c));});category.value=keep;selectRows(detail,category.value,'',detail.value);paint();};
}
g.KlioBooking={refresh,rows,masters,selectRows,row,fillMasters,bind,groups,categories,matches,message,version:()=>data.version,ready:()=>ready,allRows:()=>data.services.slice(),revision:()=>JSON.stringify([data.version,data.masters.map(m=>[m.id,m.card_revision])])};
})(window);
