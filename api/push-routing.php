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
function kp_can_receive($u,$ev) {
    if(empty($u['active']))return false;
    $role=$u['role']??'';
    $obj=$ev['obj']??'';
    if($obj==='comms')return isset($ev['recipient'])&&$u['id']===$ev['recipient'];
    if($role==='owner')return in_array($obj,['booking','lead','cash','access','finance'],true);
    if($role==='administrator')return in_array($obj,['booking','lead'],true);
    if($role!=='employee'||$obj!=='booking')return false;
    return !empty($u['master_id'])&&in_array($u['master_id'],kp_event_masters($ev),true);
}
function kp_payload($ev,$u,$binding) {
    $type=(string)($ev['type']??'event');$obj=$ev['obj']??'';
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
        try{$u=ka_token_hash($row['token_hash']??'');}catch(Throwable $e){continue;}
        if(!$u||$u['id']!==($row['uid']??'')||!kp_can_receive($u,$ev))continue;
        $out[$fcm]=kp_payload($ev,$u,$row['token_hash']);
    }
    return $out;
}
