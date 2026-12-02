/* Authenticated, filtered, non-overlapping panel refresh; no full-page fetch. */
(() => {
  const root=document.getElementById('klioPanelLive'), status=document.getElementById('klioPanelLiveStatus');
  if(!root)return;
  let busy=false, stopped=false, revision='', submitting=false;
  const show=(message)=>{if(status)status.textContent=message;};
  function focusKey(el){
    if(!el||!root.contains(el))return null;
    const card=el.closest('[data-lead-id]'), form=el.closest('form');
    return {lead:card?.dataset.leadId||'',href:el.getAttribute('href')||'',action:form?.querySelector('[name=action]')?.value||'',st:form?.querySelector('[name=st]')?.value||''};
  }
  function sameKey(a,b){return a&&b&&a.lead===b.lead&&a.href===b.href&&a.action===b.action&&a.st===b.st;}
  async function poll(){
    if(stopped||busy||submitting||document.hidden)return;
    busy=true;const ctl=new AbortController(), timer=setTimeout(()=>ctl.abort(),8000);
    try{
      const url=new URL(location.href);url.searchParams.set('live',root.dataset.kind);url.searchParams.delete('export');
      if(revision)url.searchParams.set('rev',revision);
      const response=await fetch(url,{cache:'no-store',credentials:'same-origin',signal:ctl.signal});
      if(response.status===401||response.status===403){
        stopped=true;root.replaceChildren();show('Сеанс завершён. Войдите снова.');
        const link=document.createElement('a');link.href='index.php';link.textContent=' Войти';status?.append(link);return;
      }
      if(!response.ok)throw Error('refresh');
      const data=await response.json();
      if(!data.ok||typeof data.revision!=='string')throw Error('refresh');
      if(submitting||stopped)return;
      if(typeof data.html==='string'&&data.html!==root.innerHTML){
        const key=focusKey(document.activeElement), x=window.scrollX,y=window.scrollY;
        root.innerHTML=data.html;
        if(key){const next=[...root.querySelectorAll('a,button')].find(el=>sameKey(key,focusKey(el)));next?.focus({preventScroll:true});}
        window.scrollTo(x,y);
      }
      revision=data.revision;show('Данные актуальны');
    }catch(_){if(!stopped)show('Нет связи с сервером. Показаны последние полученные данные.');}
    finally{clearTimeout(timer);busy=false;}
  }
  root.addEventListener('submit',e=>{if(!e.defaultPrevented)submitting=true;});
  window.addEventListener('pageshow',()=>{submitting=false;poll();});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();});
  setInterval(poll,5000);poll();
})();
