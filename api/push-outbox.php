<?php
/* Persistent staging outbox. No notification text, customer data, credentials or raw device token stored here.
 * Provider accepted != delivered to device. Worker uses leases and revalidates live binding on every attempt. */
if(!defined('KLIO_ACCESS')){http_response_code(403);exit;}
function kp_outbox_db():PDO{
    $dir=dirname(__DIR__,2).'/.klio-push-'.substr(hash('sha256',__DIR__),0,16);
    if(!is_dir($dir)&&!mkdir($dir,0700)&&!is_dir($dir))throw new RuntimeException('Outbox unavailable');
    $p=$dir.'/outbox.sqlite';$db=new PDO('sqlite:'.$p,null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION]);chmod($p,0600);
    $db->exec("PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS delivery(id TEXT PRIMARY KEY,event TEXT NOT NULL,device_hash TEXT NOT NULL,binding TEXT NOT NULL,expires INTEGER NOT NULL,state TEXT NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,due INTEGER NOT NULL,lease TEXT NOT NULL DEFAULT '',http INTEGER NOT NULL DEFAULT 0); CREATE INDEX IF NOT EXISTS delivery_due ON delivery(state,due);");
    return $db;
}
function kp_outbox_q(PDO $db,string $sql,array $args=[]):PDOStatement{$s=$db->prepare($sql);$s->execute($args);return $s;}
function kp_outbox_event(array $ev):array{
    $e=array_intersect_key($ev,array_flip(['obj','type','seq','oid','recipient','t','call_id','reminder_key','appointment']));
    // Only routing identifiers retained, never customer name, phone, message body or financial data.
    $e['master_ids']=kp_event_masters($ev);
    if($client=kp_client_recipient($ev))$e['client_id']=$client;
    return $e;
}
function kp_outbox_enqueue(PDO $db,array $ev,int $now):int{
    $e=kp_outbox_event($ev);$count=0;
    $key=($e['obj']??'')==='client_reminder'?'reminder:'.($e['reminder_key']??''):(($e['obj']??'')==='comms'?'comms:'.($e['oid']??''):'event:'.($e['seq']??''));
    if(!preg_match('/^(?:(comms|event):[1-9][0-9]*|reminder:[a-f0-9]{64})$/D',$key))throw new InvalidArgumentException('Missing durable event identity');
    foreach(kp_targets($e) as $token=>$payload){
        $expiry=(int)$payload['expires'];if($expiry<=$now)continue;
        $device=hash('sha256',$token);$binding=$payload['binding'];$id=hash('sha256',$key.'|'.$device.'|'.$binding);
        $count+=kp_outbox_q($db,"INSERT OR IGNORE INTO delivery(id,event,device_hash,binding,expires,state,due) VALUES(?,?,?,?,?,'pending',?)",[$id,json_encode($e,JSON_THROW_ON_ERROR),$device,$binding,$expiry,$now])->rowCount();
    }
    return $count;
}
function kp_outbox_claim(PDO $db,int $now):?array{
    $db->exec('BEGIN IMMEDIATE');
    try{
        kp_outbox_q($db,"UPDATE delivery SET state='expired',lease='' WHERE state IN ('pending','retry','sending') AND expires<=?",[$now]);
        $row=kp_outbox_q($db,"SELECT * FROM delivery WHERE state IN ('pending','retry','sending') AND due<=? AND expires>? ORDER BY CASE WHEN json_extract(event,'$.obj')='comms' THEN 0 ELSE 1 END,due LIMIT 1",[$now,$now])->fetch(PDO::FETCH_ASSOC);
        if($row){
            $row['lease']=bin2hex(random_bytes(16));$row['attempts']=(int)$row['attempts']+1;
            kp_outbox_q($db,"UPDATE delivery SET state='sending',due=?,lease=?,attempts=? WHERE id=?",[$now+60,$row['lease'],$row['attempts'],$row['id']]);
        }
        $db->exec('COMMIT');return $row?:null;
    }catch(Throwable $e){$db->exec('ROLLBACK');throw $e;}
}
function kp_call_still_ringing(array $ev,int $now):bool{
    if(($ev['obj']??'')!=='comms'||($ev['type']??'')!=='call_offer')return true;
    $path=dirname(__DIR__,2).'/.clio-comms-staging-'.substr(hash('sha256',__DIR__),0,16).'/messages.sqlite';
    if(!is_file($path))return false;
    $d=new PDO('sqlite:'.$path,null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::SQLITE_ATTR_OPEN_FLAGS=>PDO::SQLITE_OPEN_READONLY]);
    $d->exec('PRAGMA busy_timeout=3000;PRAGMA query_only=ON;');
    return (bool)kp_outbox_q($d,"SELECT 1 FROM calls_v18 WHERE call_id=? AND callee=? AND state='ringing' AND expires>?",[$ev['call_id']??'',$ev['recipient']??'',$now])->fetchColumn();
}
function kp_outbox_drain(PDO $db,callable $send,int $now,int $limit=12):array{
    $stats=['accepted'=>0,'retry'=>0,'failed'=>0,'expired'=>0,'revoked'=>0];
    $stats['expired']=kp_outbox_q($db,"UPDATE delivery SET state='expired',lease='' WHERE state IN ('pending','retry','sending') AND expires<=?",[$now])->rowCount();
    for($i=0;$i<max(0,min(50,$limit));$i++){
        $clock=max($now,time());$row=kp_outbox_claim($db,$clock);if(!$row)break;
        $ev=json_decode($row['event'],true,512,JSON_THROW_ON_ERROR);$match=null;$token=null;
        foreach(kp_targets($ev) as $device=>$p){
            if(hash_equals($row['device_hash'],hash('sha256',$device))&&hash_equals($row['binding'],$p['binding'])){$match=$p;$token=$device;break;}
        }
        $state='revoked';$code=0;$due=$clock;
        if($match&&!kp_call_still_ringing($ev,$clock)){$state='expired';$match=null;}
        if($match){
            $match['expires']=(string)$row['expires'];
            // Retry only within original TTL; native receiver deduplicates event_id.
            try{[$code,$raw]=$send($token,$match,$clock);}catch(Throwable $e){$code=0;$raw='';}
            $code=(int)$code;
            if($code===200)$state='accepted';
            elseif($code===404&&strpos((string)$raw,'UNREGISTERED')!==false){
                kp_devices(true,function(&$rows)use($token,$row){if(($rows[$token]['token_hash']??'')===$row['binding'])unset($rows[$token]);});$state='failed';
            }elseif($code===0||in_array($code,[401,408,429,500,502,503,504],true)){
                $due=$clock+min(300,5*(2**min(6,$row['attempts']-1)));
                $state=$row['attempts']<7&&$due<(int)$row['expires']?'retry':'expired';
            }else $state='failed';
        }
        if(kp_outbox_q($db,"UPDATE delivery SET state=?,due=?,lease='',http=? WHERE id=? AND lease=?",[$state,$due,$code,$row['id'],$row['lease']])->rowCount())$stats[$state]++;
    }
    return $stats;
}

function kp_enqueue_reminders(PDO $db,int $now):int{
    $book=kp_read(__DIR__.'/data/bookings.json');$count=0;
    foreach($book['items']??[] as $it){
        $cid=$it['client_id']??null;$at=kp_reminder_time($it);$id=$it['id']??null;
        if(!$at||$at<=$now||$at>$now+86400||!is_string($id)||!is_string($cid)||!preg_match('/^[a-f0-9]{32}$/D',$cid))continue;
        $count+=kp_outbox_enqueue($db,['obj'=>'client_reminder','type'=>'reminder','oid'=>$id,'client_id'=>$cid,'appointment'=>$at,'reminder_key'=>hash('sha256',$id.'|'.$at),'t'=>$now],$now);
    }
    return $count;
}
