/* Refresh the filtered lead list without changing page, forms or scroll. */
(() => {
  let busy=false;
  async function poll(){
    const root=document.getElementById('klioPanelLeads');
    if(!root||busy||document.hidden||root.contains(document.activeElement))return;
    busy=true;
    try{
      const response=await fetch(location.href,{cache:'no-store',credentials:'same-origin'});
      if(!response.ok)return;
      const next=new DOMParser().parseFromString(await response.text(),'text/html').getElementById(root.id);
      if(next&&!root.contains(document.activeElement)&&next.innerHTML!==root.innerHTML)root.replaceChildren(...next.childNodes);
    }catch(_){}finally{busy=false;}
  }
  setInterval(poll,5000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();});
})();
