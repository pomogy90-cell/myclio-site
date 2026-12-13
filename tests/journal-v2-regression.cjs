'use strict';
// JOURNAL-01 regression tests against the actual source, no server or customer data.
// Run from the repository root: node tests/journal-v2-regression.cjs
const fs=require('node:fs');
const path=require('node:path');
function run(src,css){
  let count=0;
  function check(name,value){if(!value)throw Error("FAIL "+name);count++;}
  new Function(src);check("complete manage.js parses",true);
  function range(a,b){const x=src.indexOf(a),y=src.indexOf(b,x+1);if(x<0||y<0)throw Error("Missing code range "+a);return src.slice(x,y);}
  const env={v2:true,scale:15};
  const S={items:{},date:"2026-12-20",ui:{compact:false},dirs:[{cat:"Массаж"},{cat:"Солярий"}],meta:{specialists:["А","Б","Солярий синий","Солярий оранжевый"]}};
  const factory=new Function("S","env",`
    var WORK_START=10,WORK_END=21,SOL_DIR='Солярий',SOL_SPECS=['Солярий синий','Солярий оранжевый'];
    function journalV2(){return env.v2;}
    function todayStr(){return '2026-12-13';}
    function t2m(t){var p=t.split(':');return +p[0]*60 + +p[1];}
    function hh(){return env.v2?1800/env.scale:64;}
    function journalStep(){return env.scale;}
    function m2t(m){return String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');}
    function dirInList(d){return S.dirs.some(function(x){return x.cat===d;});}
    function specInList(s){return !!s&&S.meta.specialists.indexOf(s)>=0;}
    function dirTint(){return 'rose';}
    function esc(s){return String(s==null?'':s);}
    function svcLine(it){return it.service||'';}
    ${range("function journalLegacyUrl(","var journalScale=15;")}
    ${range("function journalStateAccept(","function journalBeginWrite(")}
    function p2(n){return String(n).padStart(2,"0");}
    ${range("function addDays(d, n){","function t2m(t)")}
    ${range("function weekStart(d){","function miniCalPick(")}
    ${range("function journalMonthShift(","var journalSideMonth=")}
    ${range("function statusOf(it){","function openCard(")}
    ${range("function journalOverlap(items){","function journalTick(")}
    ${range("function journalGrabOffset(","function journalClearPreview(")}
    ${range("function journalResources(","function visSpecs(")}
    ${range("function evHtml(it,","function renderDay(")}
    return {journalStateAccept,journalLegacyUrl,journalScaleScroll,journalRecordCurrent,journalCanMove,journalDropStart,journalFits,freeSlots,journalTargetSpec,journalDurations,journalOverlap,evHtml,journalSlotStarts,journalAxisMinutes,journalAxisHtml,journalPrefill,journalGrabOffset,journalDragStartMinute,journalHoverMinute,journalNowOffset,journalResources,journalHeader,journalMonthShift,journalMonthDays,journalDayCounts};
  `);
  const a=factory(S,env);
  const item={date:S.date,spec:"А",dir:"Массаж",start:"10:00",end:"10:20",status:"planned",service:"Массаж"};
  S.items={x:item,y:{...item,start:"10:30",end:"11:00"},z:{...item,start:"11:00",end:"12:00",state:"canceled"},w:{...item,start:"12:00",end:"13:00",spec:"Б"}};
  let slots=a.freeSlots("А",S.date,5,"x");
  const record={id:"b1",v:12};
  const gate=new Function("S","location",range("function journalV2(){","function journalLegacyUrl(")+";return journalV2();");
  check("v2 enabled only by opt-in",gate({panel:true},{search:"?journal=v2"}));
  check("default remains legacy",!gate({panel:true},{search:""}));
  check("explicit rollback disables v2",!gate({panel:true},{search:"?journal=legacy"}));
  check("rollback overrides duplicated opt-in",!gate({panel:true},{search:"?journal=v2&journal=legacy"}));
  check("employee app cannot activate v2",!gate({panel:false},{search:"?journal=v2"}));
  const rollback=new URL(a.journalLegacyUrl("https://example.test/admin?journal=v2&journal=v2&tab=calendar#anchor"));
  check("rollback stays on same origin and path",rollback.origin==="https://example.test"&&rollback.pathname==="/admin");
  check("rollback preserves unrelated parameters",rollback.searchParams.get("tab")==="calendar"&&rollback.hash==="#anchor");
  check("rollback removes duplicate flags",rollback.searchParams.getAll("journal").join(",")==="legacy");
  check("rollback result actually disables v2",!gate({panel:true},{search:rollback.search}));
  check("rollback button is opt-in only",src.includes("if(journalV2())h+=")&&src.includes('id="journalLegacy"'));
  check("rollback does not reload normally",src.includes("history.replaceState(history.state,'',journalLegacyUrl(location.href))"));
  check("rollback protects open cards",src.includes("S.dirty||root.querySelector('#mngOvl,.journal-slot-overlay')"));
  check("zoom in keeps visible time",a.journalScaleScroll(240,15,5)===720);
  check("zoom out keeps visible time",a.journalScaleScroll(720,5,30)===120);
  check("invalid scale is safe",a.journalScaleScroll(100,0,15)===0&&a.journalScaleScroll(NaN,5,15)===0);
  check("negative scroll clamps",a.journalScaleScroll(-20,5,10)===0);
  const resources=["А","Б"];
  check("both cabins included when salon offers solarium",a.journalResources(resources,true).join(",")==="А,Б,Солярий синий,Солярий оранжевый");
  check("specialist metadata not mutated",resources.join(",")==="А,Б");
  check("existing cabin not duplicated",a.journalResources(["А","Солярий синий"],true).length===3);
  check("no cabins added without configured service",a.journalResources(resources,false).length===2);
  check("resource header contains name and avatar",a.journalHeader("Анна").includes('journal-avatar')&&a.journalHeader("Анна").includes('Анна'));
  check("unknown resource header readable",a.journalHeader("__nospec__").includes("Без мастера"));
  for(const scale of [5,10,15,30]){
    env.scale=scale;
    const d=new Date(2026,11,13,10,30,30);
    check("current line advances with seconds "+scale,Math.abs(a.journalNowOffset("2026-12-13",d)-30.5*30/scale)<1e-8);
  }
  env.scale=15;
  check("current line absent on other day",a.journalNowOffset("2026-12-14",new Date(2026,11,13,12))===null);
  check("current line absent before opening",a.journalNowOffset("2026-12-13",new Date(2026,11,13,9,59))===null);
  check("current line absent after closing",a.journalNowOffset("2026-12-13",new Date(2026,11,13,21))===null);
  check("clock updates without rendering grid",src.includes("journalTick();")&&src.includes("line.style.top=offset+'px'"));
  check("resource avatar reference geometry",css.includes(".journal-avatar{width:40px;height:40px"));
  check("calendar year rollover",a.journalMonthShift("2026-12-13",1)==="2027-01-01"&&a.journalMonthShift("2027-01-05",-1)==="2026-12-01");
  const leap=a.journalMonthDays("2024-02-13");
  check("mini calendar includes leap day",leap.includes("2024-02-29"));
  check("mini calendar begins Monday",new Date(leap[0]+"T12:00:00").getDay()===1);
  check("mini calendar six complete weeks",leap.length===42&&new Set(leap).size===42);
  const c=a.journalDayCounts({a:{...item},b:{...item,state:"canceled"},c:{...item,deleted:true},d:{...item,date:"2026-12-19"},e:{...item,state:"noshow"}},S.date);
  check("day summary excludes deleted and other days",c.total===3);
  check("day summary counts status independently",c.planned===1&&c.canceled===1&&c.noshow===1);
  check("sidebar shown only on new journal",src.includes("journalV2()?journalDayLayout():renderDay()"));
  const cv=a.evHtml({...item,client:"TEST CLIENT",service:"TEST SERVICE"},false,"",false);
  check("reference card time duration and client before service",cv.includes("journal-card-duration")&&cv.includes("20 мин")&&cv.indexOf("TEST CLIENT</b>")<cv.indexOf("TEST SERVICE</small>"));
  check("sidebar reference width and mobile adaptation",css.includes(".journal-side{flex:0 0 340px")&&css.includes("@media(max-width:1280px)")&&css.includes(".journal-layout.side-open{flex-direction:column}"));
  const req={token:"A",epoch:4};
  check("poll accepts current response",a.journalStateAccept(req,"A",4,12,13,0));
  check("poll accepts same version",a.journalStateAccept(req,"A",4,12,12,0));
  check("poll rejects old response version",!a.journalStateAccept(req,"A",4,12,11,0));
  check("poll rejects changed authentication",!a.journalStateAccept(req,"B",4,12,13,0));
  check("poll rejects prior write epoch",!a.journalStateAccept(req,"A",5,12,13,0));
  check("poll rejects while saving",!a.journalStateAccept(req,"A",4,12,13,1));
  check("poll rejects malformed version",!a.journalStateAccept(req,"A",4,12,"invalid",0));
  check("poll prevents overlapping state requests",src.includes("!journalStateRequest&&!journalWritePending"));
  check("journal save does not skip delta cursor",src.includes("if(!journalWrite)S.version = j.version;"));
  check("poll defers repaint while choosing a slot or dragging",src.includes("&&(journalDrag||root.querySelector('.journal-slot-overlay')))journalRefreshPending=true"));
  check("drag end and slot closure resume deferred repaint",src.includes("ev.ondragend=function(){journalDrag=null;journalClearPreview();journalFlushRefresh();}")&&src.includes("if(old)old.remove();\n  journalFlushRefresh();"));
  check("drag carries booking version",src.includes("journalDrag={id:ev.dataset.bid,v:it.v")&&src.includes("!journalRecordCurrent(drag,it)"));
  check("rollback rejects in-flight journal write",src.includes("if(journalWritePending){toast('Дождитесь сохранения записи перед переключением журнала')"));
  check("edit mode protected before field changes",src.includes("if(journalV2())markDirty(); renderFree();"));
  check("current record can be edited",a.journalRecordCurrent(record,{...record}));
  check("numeric string version is compatible",a.journalRecordCurrent(record,{id:"b1",v:"12"}));
  check("updated record cannot be overwritten",!a.journalRecordCurrent(record,{id:"b1",v:13}));
  check("older version is not current",!a.journalRecordCurrent(record,{id:"b1",v:11}));
  check("different record rejected",!a.journalRecordCurrent(record,{id:"b2",v:12}));
  check("deleted record rejected",!a.journalRecordCurrent(record,{...record,deleted:true}));
  check("missing record rejected",!a.journalRecordCurrent(record,undefined));
  check("missing version rejected",!a.journalRecordCurrent(record,{id:"b1"}));
  check("invalid version rejected",!a.journalRecordCurrent({id:"b1",v:"invalid"},{id:"b1",v:"invalid"}));
  check("save is guarded against stale booking",src.includes("if(!journalBeforeWrite())return;")&&src.includes("!journalRecordCurrent(it,S.items[it.id])"));
  check("duplicate write guarded",src.includes("modal.dataset.saving==='1'"));
  check("poll only refreshes current card on its own change",src.includes("changed.some(function(it){return String(it.id)===modal.dataset.bid;})"));
  check("failed write clears pending flag",src.includes("delete modal.dataset.saving"));
  check("exclude current",slots.includes(600)&&slots.includes(615));
  check("other booking remains busy",!slots.includes(630)&&!slots.includes(655));
  check("half-open endpoints",slots.includes(625)&&slots.includes(660));
  check("cancelled and other specialist ignored",slots.includes(665)&&slots.includes(720));
  check("5 minute slots",slots.includes(605)&&slots.includes(1255));
  check("all day beyond first 24",slots.length>24);
  check("new booking includes existing appointment",!a.freeSlots("А",S.date,5,"").includes(600));
  check("invalid duration",a.freeSlots("А",S.date,0).length===0&&a.freeSlots("А",S.date,661).length===0);
  check("no specialist",a.freeSlots("",S.date,5).length===0);
  env.v2=false;slots=a.freeSlots("А",S.date,5,"x");
  check("legacy 15min and cap",slots.length===24&&slots.every(m=>m%15===0)&&!slots.includes(600));
  env.v2=true;
  check("planned draggable",a.journalCanMove(item));
  for(const [name,props] of Object.entries({paid:{amount:100,pay:"cash"},amount:{amount:0},reward:{reward:0},pay:{pay:"sbp"},done:{done:1},cancel:{state:"canceled"},noshow:{state:"noshow"},deleted:{deleted:1},otherDay:{date:"2026-12-21"}}))check("protected "+name,!a.journalCanMove({...item,...props}));
  check("drop normal",a.journalDropStart(60,77)===675);
  check("drop before open",a.journalDropStart(60,-100)===600);
  check("drop after close",a.journalDropStart(60,900)===1200);
  check("7 min solarium aligns",a.journalDropStart(7,900)===1250);
  check("5 min final slot",a.journalDropStart(5,900)===1255);
  check("invalid drop",a.journalDropStart(0,0)===null&&a.journalDropStart(661,0)===null&&a.journalDropStart(5,NaN)===null);
  check("valid duration bounds",a.journalFits("20:55",5)&&a.journalFits("10:00",660)&&a.journalFits("20:50",7));
  check("reject clipping",!a.journalFits("20:55",7)&&!a.journalFits("09:55",5)&&!a.journalFits("20:99",1)&&!a.journalFits("10:00",0));
  const sol={spec:"Солярий синий",dir:"Солярий"};
  check("valid specialist",a.journalTargetSpec(item,"Б",false)==="Б");
  check("same specialist",a.journalTargetSpec(item,"А",false)==="А");
  check("no implicit unassignment",a.journalTargetSpec(item,"__nospec__",false)===null);
  check("unknown specialist rejected",a.journalTargetSpec(item,"unknown",false)===null);
  check("non-solarium to cabin rejected",a.journalTargetSpec(item,"Солярий синий",false)===null);
  check("cross-cabin requires explicit card edit",a.journalTargetSpec(sol,"Солярий оранжевый",false)===null);
  check("solarium to normal specialist rejected",a.journalTargetSpec(sol,"Б",false)===null);
  check("same cabin allowed",a.journalTargetSpec(sol,"Солярий синий",false)==="Солярий синий");
  check("same category",a.journalTargetSpec(item,"Массаж",true)==="А");
  check("different category rejected",a.journalTargetSpec(item,"Солярий",true)===null);
  check("archived category",a.journalTargetSpec({...item,dir:"архив"},"__other__",true)==="А");
  check("archived specialist",a.journalTargetSpec({...item,spec:"Архив"},"__nospec__",false)==="Архив");
  check("empty specialist rejected",a.journalTargetSpec({...item,spec:""},"Б",false)===null);
  const ds=a.journalDurations("Массаж",17);
  check("duration grid and preserved imported time",ds[0]===5&&ds.at(-1)===660&&ds.includes(17)&&ds.includes(45));
  check("no duplicate imported duration",ds.filter(d=>d===17).length===1);
  check("solarium duration range",a.journalDurations("Солярий",10).length===30);
  check("solarium one-minute granularity",a.journalDurations("Солярий",7).includes(7));
  check("preserve historic solarium duration",a.journalDurations("Солярий",35).at(-1)===35);
  check("all service durations",a.journalDurations("Массаж",0).length===132);
  const xs=[{...item,id:"a",start:"10:00",end:"10:30"},{...item,id:"b",start:"10:10",end:"10:40"},{...item,id:"c",start:"10:30",end:"11:00"},{...item,id:"d",start:"11:00",end:"11:30"}];
  const layout=a.journalOverlap(xs);
  check("connected overlap group",layout.slice(0,3).every(l=>l.cols===2));
  check("adjacent group independent",layout[3].cols===1&&layout[3].col===0);
  check("original bookings unchanged",xs.every(x=>!("col" in x)));
  const nested=a.journalOverlap(xs.slice(0,2).concat({...item,start:"10:15",end:"10:20"}));
  check("three lanes",nested.every(l=>l.cols===3)&&new Set(nested.map(l=>l.col)).size===3);
  for(const scale of [5,10,15,30]){
    env.scale=scale;
    for(const dur of [1,5,7,30,60]){
      const mins=600+dur;const end=String(Math.floor(mins/60)).padStart(2,"0")+":"+String(mins%60).padStart(2,"0");
      const card=a.evHtml({...item,end},false,"",false);
      const h=Number(card.match(/height:([\d.]+)px/)[1]);
      check("card height "+scale+"/"+dur,Math.abs(h-Math.max(1,dur/60*(1800/scale)-1))<1e-8);
    }
  }
  for(const scale of [5,10,15,30]){
    env.scale=scale;
    const axis=a.journalAxisMinutes(scale);
    check("axis opening and closing "+scale,axis[0]===600&&axis.at(-1)===1260);
    check("axis intervals "+scale,axis.length===660/scale+1&&axis.slice(1).every((m,i)=>m-axis[i]===scale));
    const left=a.journalAxisHtml(false),right=a.journalAxisHtml(true);
    check("both axes contain same labels "+scale,left.includes('10:00')&&right.includes('21:00')&&(left.match(/journal-axis-label/g)||[]).length===axis.length&&(right.match(/journal-axis-label/g)||[]).length===axis.length);
    check("axis matches grid height "+scale,left.includes('height:'+(660*30/scale)+'px'));
    const times=a.journalSlotStarts(659.9,scale);
    check("last cell offers valid five-minute starts "+scale,times.at(-1)===1255&&times.length===scale/5);
    check("first cell "+scale,a.journalSlotStarts(0,scale).every((m,i)=>m===600+i*5));
    check("exact cell boundary "+scale,a.journalSlotStarts(scale,scale)[0]===600+scale);
  }
  check("grab midpoint converts to minutes",a.journalGrabOffset(140,100,80,2)===20);
  check("grab before card clamps",a.journalGrabOffset(90,100,80,2)===0);
  check("grab beyond card clamps",a.journalGrabOffset(190,100,80,2)===40);
  check("invalid geometry safe",a.journalGrabOffset(130,100,80,0)===0);
  check("drag offset preserves grab",a.journalDragStartMinute(60,125,20)===705);
  check("drag cannot start before opening",a.journalDragStartMinute(60,10,20)===600);
  check("drag cannot end after closing",a.journalDragStartMinute(60,660,0)===1200);
  check("invalid drag offset rejected",a.journalDragStartMinute(60,125,61)===null);
  check("hover selects exact cell",a.journalHoverMinute(29.9,15)===615);
  check("hover outside day rejected",a.journalHoverMinute(660,15)===null);
  check("stale drag guarded",src.includes("drag.start!==it.start")&&src.includes("drag.end!==it.end")&&src.includes("drag.spec!==it.spec"));
  check("drag preview is non-interactive",css.includes(".journal-drag-preview{position:absolute")&&css.includes("pointer-events:none"));
  check("invalid slots rejected",[-1,660,Infinity,NaN].every(x=>a.journalSlotStarts(x,15).length===0)&&a.journalSlotStarts(30,7).length===0);
  check("quick slot starts at floor, not nearest",a.journalSlotStarts(29.9,15).join(',')==='615,620,625');
  check("prefill selected specialist",a.journalPrefill("А",false,625).spec==="А"&&a.journalPrefill("А",false,625).start==="10:25");
  check("prefill selected direction",a.journalPrefill("Массаж",true,625).dir==="Массаж");
  check("prefill cabin and service",a.journalPrefill("Солярий синий",false,625).dir==="Солярий"&&a.journalPrefill("Солярий синий",false,625).service==="Солярий синий"&&a.journalPrefill("Солярий синий",false,625).end==="10:35");
  check("closing limits new cabin duration",a.journalPrefill("Солярий оранжевая",false,1255).end==="21:00"&&a.journalPrefill("Солярий оранжевый",false,1255).end==="21:00");
  check("unknown direction is not stored as sentinel",!('dir' in a.journalPrefill("__other__",true,625)));
  check("chooser controls accessible",src.includes('aria-pressed=')&&src.includes('aria-modal="true"')&&src.includes("ev.key==='Escape'"));
  check("chooser has isolated styles",css.includes("#klioManage .journal-slot-pop"));
  env.v2=false;
  check("legacy min card height",a.evHtml({...item,end:"10:01"},false,"",false).includes("height:24px"));
  check("desktop scroll rule",css.includes("#klioManage .journal-v2{overflow-x:auto}"));
  check("grid minimum column width",css.includes(".journal-v2 .mng-gcol{min-width:150px}"));
  check("short card has no vertical padding",css.includes("padding:0 6px;min-height:0"));
  check("hour lines start on hour",css.includes(".mng-slot.hour{border-bottom:0;border-top:1px"));
  check("legacy opt-in gate",src.includes("journal=legacy")&&src.includes("journal=v2"));
  return count;
}
const root=path.resolve(__dirname,'..');
const n=run(fs.readFileSync(path.join(root,'manage/manage.js'),'utf8'),fs.readFileSync(path.join(root,'manage/manage.css'),'utf8'));
console.log('PASS: '+n+' JOURNAL-01 assertions');
