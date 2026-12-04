<?php
/* Management-only, read-only customer projection. Never match by phone/name. */
if(!defined('KLIO_ACCESS')){http_response_code(403);exit;}
require_once __DIR__.'/lead-status.php';
require_once __DIR__.'/master-catalog.php';
require_once __DIR__.'/loyalty.php';
function klio_cp_id($v){return is_string($v)&&preg_match('/^[a-f0-9]{32}$/D',$v)?$v:null;}
function klio_cp_ref($kind,$id){
    return in_array($kind,['lead','booking'],true)&&is_string($id)&&preg_match('/^[A-Za-z0-9_-]{1,100}$/D',$id);
}
function klio_cp_account($id){
    $result=['status'=>'unavailable','account'=>null,'coupons'=>[],'coupon_status'=>'unavailable'];
    $p=dirname(__DIR__,2).'/.klio-client-'.substr(hash('sha256',__DIR__),0,16).'/clients.sqlite';
    if(!is_file($p)||!is_readable($p))return $result;
    try{
        $d=new PDO('sqlite:'.$p,null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC,PDO::SQLITE_ATTR_OPEN_FLAGS=>PDO::SQLITE_OPEN_READONLY]);
        $d->exec('PRAGMA busy_timeout=3000; PRAGMA query_only=ON;');
        $cols=array_column($d->query('PRAGMA table_info(clients)')->fetchAll(),'name');
        $fields=['id','phone','name','created','consent_at'];
        foreach(['birthday','reminders'] as $f)if(in_array($f,$cols,true))$fields[]=$f;
        $q=$d->prepare('SELECT '.implode(',',$fields).' FROM clients WHERE id=?');$q->execute([$id]);$row=$q->fetch();
        if(!$row){$result['status']='not_found';return $result;}
        $result['status']='available';$result['account']=$row;
        $table=$d->query("SELECT name FROM sqlite_master WHERE type='table' AND name='client_gift_coupons'")->fetchColumn();
        if(!$table){$result['coupon_status']='not_initialized';return $result;}
        $q=$d->prepare('SELECT campaign,service,title,created_at,expires,status FROM client_gift_coupons WHERE client_id=? ORDER BY created_at DESC,service');$q->execute([$id]);
        $today=(new DateTimeImmutable('now',new DateTimeZone('Europe/Moscow')))->format('Y-m-d');
        $book=klio_av_book(__DIR__.'/data');
        foreach($q->fetchAll() as $c){
            $c['effective_status']=klio_loy_effective($book,$id,$c['campaign'],$c);
            $c['test_campaign']=$c['campaign']==='christmas-2026';
            $result['coupons'][]=$c;
        }
        $result['coupon_status']='available';
    }catch(Throwable $e){error_log('CLIO profile: private account read unavailable');}
    return $result;
}
function klio_cp_build($dir,$kind,$id){
    if(!klio_cp_ref($kind,$id))throw new InvalidArgumentException('Некорректная ссылка на клиента.');
    $book=klio_lead_json($dir.'/bookings.json');
    $leads=klio_lead_latest($dir.'/leads.jsonl');$map=klio_lead_statuses($dir,$book);
    $byId=[];foreach($book['items']??[] as $it)if(is_array($it)&&is_string($it['id']??null))$byId[$it['id']]=$it;
    $anchor=$kind==='lead'?($leads[$id]??null):($byId[$id]??null);
    if(!$anchor)throw new OutOfBoundsException('Запись или заявка не найдена.');
    $cid=klio_cp_id($anchor['client_id']??null);
    $anchorLead=$kind==='lead'?$id:($anchor['source_lead']??null);
    // Recover the original linked ID for older entries with missing client_id.
    if(!$cid&&is_string($anchorLead))$cid=klio_cp_id($leads[$anchorLead]['client_id']??null);
    $result=['identity'=>$cid?'account':'unlinked','account_status'=>$cid?'unavailable':'unlinked','coupon_status'=>'unlinked',
        'customer'=>['id'=>$cid,'name'=>$anchor['name']??$anchor['client']??'','phone'=>$anchor['phone']??''],
        'requests'=>[],'visits'=>[],'coupons'=>[],'summary'=>['completed'=>0,'paid'=>0,'upcoming'=>0]];
    if($cid){
        $a=klio_cp_account($cid);$result['account_status']=$a['status'];$result['coupon_status']=$a['coupon_status'];$result['coupons']=$a['coupons'];
        if($a['account'])$result['customer']=$a['account'];
    }
    $matched=[];
    foreach($leads as $lid=>$l){
        if($cid?klio_cp_id($l['client_id']??null)!==$cid:$lid!==$anchorLead)continue;
        $matched[$lid]=true;$status=$map[$lid]??[];
        $result['requests'][]=['id'=>$lid,'created'=>(int)($l['ts']??0),'date'=>$l['date']??'','source'=>$l['source']??(($l['page']??'')==='app'?'app':'site'),
            'service'=>$l['fields']['Услуга']??$l['type']??'','master'=>klio_lead_master_view($l)['fields']['Мастер']??'',
            'requested_date'=>$l['booking']['requested_date']??$l['fields']['Желаемая дата']??'',
            'requested_time'=>$l['booking']['requested_time']??$l['fields']['Желаемое время']??'',
            'status'=>$status['s']??'new','booking_id'=>$status['booking_id']??null,'booking_state'=>$status['booking_state']??null];
    }
    $deleted=[];
    foreach($byId as $bid=>$it){
        $own=klio_cp_id($it['client_id']??null);
        $linked=isset($matched[$it['source_lead']??'']);
        if($cid?($own!==$cid&&($own!==null||!$linked)):(!$linked&&!($kind==='booking'&&$bid===$id)))continue;
        if(!empty($it['deleted']))$deleted[$bid]=true;
        $row=['id'=>$bid,'source_lead'=>$it['source_lead']??null,'date'=>$it['date']??'','start'=>$it['start']??'','end'=>$it['end']??'',
            'service'=>$it['service']??'','services'=>$it['services']??[],'master'=>klio_master_label($it['spec_id']??'',$it['spec']??''),
            'state'=>klio_lead_booking_state($it),'price'=>$it['price']??null,'paid'=>$it['amount']??null];
        $result['visits'][$bid]=$row;
    }
    // Restore display-only details for linked tombstones from their deletion event.
    if($deleted&&is_file($dir.'/manage-history.jsonl')){
        $f=fopen($dir.'/manage-history.jsonl','rb');if(!$f)throw new RuntimeException('History unavailable');
        try{while(($line=fgets($f))!==false){
            $ev=json_decode($line,true);$bid=$ev['oid']??'';
            if(!isset($deleted[$bid])||($ev['obj']??'')!=='booking'||($ev['type']??'')!=='delete')continue;
            $s=$ev['snap']??[];
            foreach(['date','start','end','service','services','price'] as $k)if(isset($s[$k]))$result['visits'][$bid][$k]=$s[$k];
            $result['visits'][$bid]['master']=klio_master_label($s['spec_id']??'',$s['spec']??'');
            $result['visits'][$bid]['paid']=$s['amount']??null;
        }}finally{fclose($f);}
    }
    $today=(new DateTimeImmutable('now',new DateTimeZone('Europe/Moscow')))->format('Y-m-d H:i');
    foreach($result['visits'] as $v){
        if($v['state']==='completed'){$result['summary']['completed']++;$result['summary']['paid']+=max(0,(int)($v['paid']??0));}
        if($v['state']==='confirmed'&&$v['date'].' '.$v['start']>=$today)$result['summary']['upcoming']++;
    }
    $result['visits']=array_values($result['visits']);
    usort($result['visits'],fn($a,$b)=>strcmp($b['date'].' '.$b['start'],$a['date'].' '.$a['start']));
    usort($result['requests'],fn($a,$b)=>$b['created']<=>$a['created']);
    return $result;
}
