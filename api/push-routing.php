<?php
/* Device bindings are private. Staging uses a dedicated Firebase project only. */
if (!defined('KLIO_ACCESS')) {http_response_code(403);exit;}
function kp_read($path) {
    if (!is_file($path)) return [];
    $v=json_decode((string)file_get_contents($path),true);
    if(!is_array($v))throw new RuntimeException('Invalid push storage');
    return $v;
}
function kp_devices($write,$fn) {
    $dir=__DIR__.'/data';$path=$dir.'/push-tokens.json';
    $lock=fopen($dir.'/push-devices.lock','c+b');
    if(!$lock)throw new RuntimeException('Push storage unavailable');
    try {
        if(!flock($lock,$write?LOCK_EX:LOCK_SH))throw new RuntimeException('Push lock unavailable');
        $rows=kp_read($path);$result=$fn($rows);
        if($write){
            $tmp=tempnam($dir,'push-');if($tmp===false)throw new RuntimeException('Push storage unavailable');
            try{
                $raw=json_encode($rows,JSON_THROW_ON_ERROR);
                if(file_put_contents($tmp,$raw)!==strlen($raw)||!chmod($tmp,0600)||!rename($tmp,$path))throw new RuntimeException('Push storage unavailable');
            }finally{if(is_file($tmp))unlink($tmp);}
        }
        return $result;
    }finally{flock($lock,LOCK_UN);fclose($lock);}
}
function kp_register($me,$fcm) {
    if(!is_string($fcm)||!preg_match('/^[A-Za-z0-9_:\-]{20,300}$/D',$fcm))throw new InvalidArgumentException('Invalid device token');
    kp_devices(true,function(&$rows)use($me,$fcm){
        // Rebinding the same installation replaces its previous account.
        $rows[$fcm]=['uid'=>$me['id'],'token_hash'=>$me['token_hash'],'role'=>$me['role'],'t'=>time()];
    });
}
function kp_unregister($me,$fcm) {
    kp_devices(true,function(&$rows)use($me,$fcm){
        if(($rows[$fcm]['uid']??'')===$me['id']&&($rows[$fcm]['token_hash']??'')===$me['token_hash'])unset($rows[$fcm]);
    });
}
function kp_logout($me) {
    kp_devices(true,function(&$rows)use($me){
        foreach($rows as $fcm=>$row)if(($row['token_hash']??'')===$me['token_hash'])unset($rows[$fcm]);
    });
}
function kp_event_masters($ev) {
    return array_values(array_unique(array_filter(array_merge(is_array($ev['master_ids']??null)?$ev['master_ids']:[],[
        $ev['spec_id']??'', $ev['previous_spec_id']??'', $ev['snap']['spec_id']??'',
        $ev['after']['spec_id']??'', $ev['before']['spec_id']??'',
        $ev['snap']['master_id']??'', $ev['snap']['fields']['ID мастера']??''
    ]),function($s){return is_string($s)&&$s!=='';})));
}
function kp_client_session_hash($hash):?array{
    if(!is_string($hash)||!preg_match('/^[a-f0-9]{64}$/D',$hash))return null;
    $path=dirname(__DIR__,2).'/.klio-client-'.substr(hash('sha256',__DIR__),0,16).'/clients.sqlite';
    if(!is_file($path))return null;
    $d=new PDO('sqlite:'.$path,null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC,PDO::SQLITE_ATTR_OPEN_FLAGS=>PDO::SQLITE_OPEN_READONLY]);
    $d->exec('PRAGMA busy_timeout=3000;PRAGMA query_only=ON;');
    $q=$d->prepare("SELECT c.id,c.reminders FROM clients c JOIN sessions s ON s.client_id=c.id WHERE s.token_hash=? AND s.expires>? AND c.password_hash IS NOT NULL AND c.consent_at IS NOT NULL AND c.name<>''");$q->execute([$hash,time()]);
    $u=$q->fetch();return $u?['id'=>$u['id'],'role'=>'client','active'=>true,'reminders'=>(bool)$u['reminders'],'token_hash'=>$hash]:null;
}
function kp_client_recipient(array $ev):?string{
    $obj=$ev['obj']??'';
    if($obj!=='client_reminder'&&($obj!=='booking'||!in_array($ev['type']??'',['create','cancel','delete','reschedule','return'],true)))return null;
    $id=$ev['client_id']??$ev['snap']['client_id']??$ev['after']['client_id']??$ev['before']['client_id']??null;
    return is_string($id)&&preg_match('/^[a-f0-9]{32}$/D',$id)?$id:null;
}
function kp_can_receive($u,$ev) {
    if(empty($u['active']))return false;
    $role=$u['role']??'';
    $obj=$ev['obj']??'';
    if($role==='client')return $u['id']===kp_client_recipient($ev)&&($obj!=='client_reminder'||(!empty($u['reminders'])&&kp_reminder_current($ev,time())));
    if($obj==='comms')return isset($ev['recipient'])&&$u['id']===$ev['recipient'];
    if($role==='owner')return in_array($obj,['booking','lead','cash','access','finance'],true);
    if($role==='administrator')return in_array($obj,['booking','lead'],true);
    if($role!=='employee'||$obj!=='booking')return false;
    return !empty($u['master_id'])&&in_array($u['master_id'],kp_event_masters($ev),true);
}
function kp_payload($ev,$u,$binding) {
    $type=(string)($ev['type']??'event');$obj=$ev['obj']??'';
    if($u['role']==='client'){
        $title=match($type){'create'=>'Запись подтверждена','cancel','delete'=>'Запись отменена','reschedule'=>'Время записи изменено','return'=>'Запись восстановлена','reminder'=>'Напоминание о посещении',default=>'КЛИО · обновление'};
        return ['title'=>$title,'body'=>'Откройте личный кабинет для просмотра.','kind'=>'event','type'=>$type,'open'=>'account','role'=>'client','binding'=>$binding,'event_id'=>$obj==='client_reminder'?'reminder:'.$ev['reminder_key']:'event:'.($ev['seq']??'0'),'call_id'=>'','expires'=>(string)($obj==='client_reminder'?(int)$ev['appointment']:((int)($ev['t']??time())+86400))];
    }
    $kind=$obj==='comms'?($type==='call_offer'?'call':($type==='call_end'?'call_end':'message')):'event';
    $title=$kind==='call'?'Входящий звонок КЛИО':($kind==='message'?'Новое сообщение КЛИО':($kind==='call_end'?'Звонок завершён':'КЛИО · обновление'));
    // Never put customer information, money, message content or SDP into a lock-screen payload.
    $open=$obj==='comms'?'comms':($obj==='lead'?'lead:'.($ev['oid']??''):($obj==='booking'?($ev['oid']??''):'hist'));
    if(in_array($type,['delete','lead_delete'],true))$open='hist';
    return ['title'=>$title,'body'=>$kind==='call'?'Откройте приложение, чтобы ответить.':'Откройте приложение для просмотра.',
        'kind'=>$kind,'type'=>$type,'open'=>$open,'role'=>$u['role'],'binding'=>$binding,
        'event_id'=>$obj==='comms'?'comms:'.($ev['oid']??''):'event:'.($ev['seq']??'0'),
        'call_id'=>(string)($ev['call_id']??''),'expires'=>(string)((int)($ev['t']??time())+(in_array($kind,['call','call_end'],true)?55:86400))];
}
function kp_targets($ev) {
    $out=[];$rows=kp_devices(false,function($s){return $s;});
    foreach($rows as $fcm=>$row){
        try{$u=($row['role']??'')==='client'?kp_client_session_hash($row['token_hash']??''):ka_token_hash($row['token_hash']??'');}catch(Throwable $e){continue;}
        if(!$u||$u['id']!==($row['uid']??'')||!kp_can_receive($u,$ev))continue;
        $out[$fcm]=kp_payload($ev,$u,$row['token_hash']);
    }
    return $out;
}

/* Only an opt-in reminder for a current confirmed future booking can be routed. */
function kp_reminder_time(array $it):int{
    if(!empty($it['deleted'])||!empty($it['done'])||!empty($it['state']))return 0;
    $d=(string)($it['date']??'').' '.(string)($it['start']??'');
    $dt=DateTimeImmutable::createFromFormat('!Y-m-d H:i',$d,new DateTimeZone('Europe/Moscow'));
    return $dt&&$dt->format('Y-m-d H:i')===$d?$dt->getTimestamp():0;
}
function kp_reminder_current(array $ev,int $now):bool{
    $at=(int)($ev['appointment']??0);
    if($at<=$now||$at>$now+86400||!is_string($ev['oid']??null)||!is_string($ev['reminder_key']??null))return false;
    $book=kp_read(__DIR__.'/data/bookings.json');
    foreach($book['items']??[] as $it)if(($it['id']??null)===$ev['oid']&&($it['client_id']??null)===($ev['client_id']??null)){
        return kp_reminder_time($it)===$at&&hash_equals(hash('sha256',$it['id'].'|'.$at),$ev['reminder_key']);
    }
    return false;
}
