"""Apply loyalty wallet projection to the exact V4/V4.1 archive sources at final merge.
Never apply to live data. Refuse missing or ambiguous anchors."""
import pathlib,sys
root=pathlib.Path(sys.argv[1])
def edit(path,replacements):
    p=root/path;s=p.read_text()
    for a,b in replacements:
        if s.count(a)!=1:raise RuntimeError(f"{path}: unexpected anchor {a[:60]}")
        s=s.replace(a,b)
    p.write_text(s)
edit('api/client-account.php',[
("    $seen=ca_query($d,'SELECT 1 FROM client_gift_seen",
"""    require_once __DIR__.'/loyalty.php';
    $book=klio_av_book(__DIR__.'/data');
    foreach($rows as &$row)$row['status']=klio_loy_effective($book,$c['id'],CA_GIFT_CAMPAIGN,$row);
    unset($row);
    $seen=ca_query($d,'SELECT 1 FROM client_gift_seen""")])
edit('account/site-account-christmas-v41.js',[
("const prizes=giftState.prizes||[];const used=new Set(prizes.map(x=>x.service));","const allPrizes=giftState.prizes||[];const prizes=allPrizes.filter(x=>x.status==='active'||x.status==='reserved');const used=new Set(allPrizes.map(x=>x.service));"),
("prizes.find(x=>x.service===id).title","allPrizes.find(x=>x.service===id).title"),
("c.status==='active'?'Не использован':esc(c.status||'Сохранён')","c.status==='active'?'Не использован':c.status==='reserved'?'Закреплён за записью':esc(c.status||'Сохранён')"),
("if(giftOwner===owner&&giftState)return;",""),
("giftState=j;giftError='';if(tab==='subscription'||tab==='home')dashboard();","const changed=JSON.stringify(giftState)!==JSON.stringify(j)||!!giftError;giftState=j;giftError='';if(changed&&(tab==='subscription'||tab==='home'))dashboard();"),
("autoValues.clear();}","autoValues.clear();window.dispatchEvent(new Event('klio-client-session-changed'));}"),
("bookingProfile={id:client.id,name:client.name,phone:client.phone};fillBooking();","bookingProfile={id:client.id,name:client.name,phone:client.phone};fillBooking();window.dispatchEvent(new Event('klio-client-session-changed'));"),
("document.addEventListener('visibilitychange',async()=>{if(!demo&&me&&!document.hidden)","setInterval(()=>{if(!demo&&me&&!document.hidden&&location.hash==='#page-account'&&tab==='subscription'&&!$('#giftDialog'))loadGifts();},15000);\ndocument.addEventListener('visibilitychange',async()=>{if(!demo&&me&&!document.hidden)"),
])
p=root/'index.html';s=p.read_text()
if '/account/loyalty-preview.js' not in s:
    if s.count('</body>')!=1:raise RuntimeError('Unexpected V4.1 index')
    p.write_text(s.replace('</body>','<script defer src="/account/loyalty-preview.js?v=5.2"></script>\n</body>'))
