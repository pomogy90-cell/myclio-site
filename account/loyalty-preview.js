/* Same-origin authenticated quote, no client ID or phone supplied. */
(() => {
  if(location.protocol==='file:')return; // native account integration is stage 8
  const slots=new Map();
  const money=n=>Number(n).toLocaleString('ru-RU')+' ₽';
  function attach(el,get){
    if(!el)return;let box=document.createElement('div');
    box.setAttribute('role','status');box.style.cssText='display:none;padding:12px;border:1px solid #c4a170;border-radius:10px;color:inherit;font-size:14px';
    el.parentNode.insertBefore(box,el.nextSibling);slots.set(el,{box,get,last:'',epoch:0});
  }
  async function refresh(force=false){
    for(const [el,slot] of slots.entries()){
      if(!el.getClientRects().length){slot.epoch++;slot.last='';slot.box.style.display='none';continue;}
      let fields;try{fields=slot.get()}catch(e){continue;}
      if(!fields||!fields.direction||!fields.service){slot.epoch++;slot.last='';slot.box.hidden=true;slot.box.style.display='none';continue;}
      const key=JSON.stringify(fields);if(!force&&key===slot.last)continue;slot.last=key;
      const epoch=++slot.epoch;slot.box.style.display='none';
      try{
        const res=await fetch('/api/loyalty-quote.php',{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json'},body:key});
        const j=await res.json();if(epoch!==slot.epoch)continue;
        if(!res.ok){slot.last='';continue;}
        const q=j.quote;if(!q)continue;
        slot.box.textContent=q.total==null?q.title+' · условия уточнит администратор':q.title+': '+money(q.base)+' − '+money(q.discount)+' = '+money(q.total)+' · предварительно, до подтверждения';
        if(q.test)slot.box.textContent+=' · тестовая акция';
        slot.box.hidden=false;slot.box.style.display='block';
      }catch(e){slot.last='';}
    }
  }
  function mount(){
    for(const p of ['zapis','bk','ct']){
      const el=document.getElementById(p+'Detail');
      if(el&&typeof siteBooking==='function')attach(el,()=>{const d=siteBooking(p);return {direction:d.dir,service:d.service,date:document.getElementById(p+'DateD')?.value||''}});
    }
    for(const p of ['b','sh']){
      const el=document.getElementById(p+'Masters');
      if(el&&typeof detailFor==='function')attach(el,()=>{const d=KlioBooking.row(detailFor('#'+p+'Masters'));return d?{direction:d.dir,service:d.name,date:document.getElementById(p+'Date')?.value||''}:null});
    }
    let timer;const schedule=(force=false)=>{clearTimeout(timer);timer=setTimeout(()=>refresh(force),150);};
    document.addEventListener('change',()=>schedule());
    document.addEventListener('click',()=>schedule());
    window.addEventListener('hashchange',()=>schedule(true));
    window.addEventListener('focus',()=>schedule(true));
    window.addEventListener('klio-client-session-changed',()=>{
      for(const slot of slots.values()){slot.epoch++;slot.last='';slot.box.style.display='none';}
      schedule(true);
    });
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)schedule(true);});
    setInterval(()=>{if(!document.hidden)schedule(true);},15000);
    schedule(true);
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount);else mount();
})();
