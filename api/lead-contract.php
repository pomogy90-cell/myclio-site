<?php
/* Shared submission contract: existing site/app fields and versioned booking JSON.
   "accepted" means a saved REQUEST, never a reserved or confirmed calendar slot. */
function klio_booking_text($value,$max=500){
    if(!is_string($value)&&!is_int($value)&&!is_float($value))return '';
    return mb_substr(trim((string)$value),0,$max);
}
function klio_booking_request($data){
    if(!is_array($data))rej(400,'bad_json');
    $version=$data['schema_version']??null;
    if($version!==null&&$version!==1)rej(422,'unsupported_schema');
    $page=klio_booking_text($data['page']??'',120);
    $source=$page==='app'?'app':'site';
    $key=$data['request_id']??null;
    if($key!==null&&(!is_string($key)||!preg_match('/^[A-Za-z0-9_-]{16,80}$/D',$key)))rej(422,'invalid_request_id');
    if($version===1){
        if(!is_string($data['source']??null)||!in_array($data['source'],['site','app'],true))rej(422,'invalid_source');
        if($key===null)rej(422,'request_id_required');
        $source=$data['source'];
        $page=$source==='app'?'app':($page?:'#page-zapis');
        if($source==='site'&&$page==='app')rej(422,'invalid_source');
        if(isset($data['fields']))rej(422,'ambiguous_request');
        $b=$data['booking']??null;
        if(!is_array($b))rej(422,'invalid_booking');
        $map=['name'=>'Имя','phone'=>'Телефон','service'=>'Услуга','direction'=>'Направление',
              'master_name'=>'Мастер','master_id'=>'ID мастера','date'=>'Желаемая дата',
              'time'=>'Желаемое время','comment'=>'Комментарий'];
        $fields=[];
        foreach($map as $k=>$label){
            if(isset($b[$k])&&!is_string($b[$k]))rej(422,'invalid_booking_field');
            $fields[$label]=klio_booking_text($b[$k]??'');
        }
        if($fields['Услуга']===''||$fields['Направление']==='')rej(422,'service_required');
        $date=$fields['Желаемая дата'];$time=$fields['Желаемое время'];
        if($date!==''&&(!preg_match('/^\d{4}-\d{2}-\d{2}$/D',$date)||!checkdate((int)substr($date,5,2),(int)substr($date,8,2),(int)substr($date,0,4))))rej(422,'invalid_date');
        if($time!==''&&!preg_match('/^(?:[01]\d|2[0-3]):[0-5]\d$/D',$time))rej(422,'invalid_time');
    }else{
        $fields=$data['fields']??[];
        if(!is_array($fields))rej(400,'bad_fields');
        foreach($fields as $k=>$v)if(!is_scalar($v)&&$v!==null)rej(422,'invalid_booking_field');
    }
    return ['fields'=>$fields,'source'=>$source,'page'=>$page,'request_id'=>$key];
}
function klio_booking_detail($clean,$masterId){
    return ['service'=>klio_booking_text($clean['Услуга']??''),'direction'=>klio_booking_text($clean['Направление']??''),
            'master_id'=>$masterId,'master_name'=>klio_booking_text($clean['Мастер']??''),
            'requested_date'=>klio_booking_text($clean['Желаемая дата']??$clean['Дата']??''),
            'requested_time'=>klio_booking_text($clean['Желаемое время']??$clean['Время']??'')];
}
function klio_booking_accept($id,$replayed=false,$loyalty=null){
    echo json_encode(['status'=>'accepted','id'=>$id,'booking_state'=>'pending_confirmation','callback_minutes'=>20,'callback_during_working_hours'=>true,'replayed'=>$replayed,'loyalty'=>klio_loy_display($loyalty)],JSON_UNESCAPED_UNICODE);exit;
}
function klio_booking_scope($clientId,$phone,$ip){
    return $clientId!==null?'client:'.$clientId:'guest:'.hash('sha256',$phone.'|'.$ip);
}
function klio_booking_fingerprint($clean,$detail){
    // Canonical identity and service payload only; channel, UTM and timestamps
    // may change between retries. Stable ordering avoids false conflicts.
    ksort($clean,SORT_STRING);
    return hash('sha256',json_encode([$clean,$detail],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR));
}
require_once __DIR__.'/booking-availability.php';
function klio_booking_store($dir,$log,$rec){
    // Shared lock with existing staff-side lead updates. Duplicate check and
    // append are one critical section. Never truncate or rewrite lead history.
    $lock=null;$fp=null;$out=null;
    try{
        $lock=@fopen($dir.'/employee-leads-write.lock','c+b');
        if(!$lock)throw new RuntimeException('Lead lock unavailable');
        if(!flock($lock,LOCK_EX))throw new RuntimeException('Lead lock unavailable');
        $now=$rec['ts'];$scope=$rec['request_scope'];$key=$rec['request_id'];$hash=$rec['request_hash'];
        $recentIp=0;$recentScope=0;$replay=null;$replayLoyalty=null;$conflict=false;
        if(is_file($log)){
            $fp=fopen($log,'rb');if(!$fp)throw new RuntimeException('Cannot read leads');
            while(($line=fgets($fp))!==false){
                $j=json_decode($line,true);if(!is_array($j))continue;
                $age=$now-(int)($j['ts']??0);if($age<0)$age=0;
                if($age<60){if(($j['ip']??'')===$rec['ip'])$recentIp++;if(($j['request_scope']??null)===$scope)$recentScope++;}
                if(($j['request_scope']??null)!==$scope||!is_string($j['id']??null))continue;
                if($key!==null&&($j['request_id']??null)===$key){
                    if(($j['request_hash']??null)===$hash){$replay=$j['id'];$replayLoyalty=$j['loyalty']??null;}else $conflict=true;
                }elseif($key===null&&$age<60&&($j['request_hash']??null)===$hash){$replay=$j['id'];$replayLoyalty=$j['loyalty']??null;}
            }
            fclose($fp);$fp=null;
        }
        if($conflict)$out=['error'=>'request_id_conflict','status'=>409];
        elseif($replay!==null)$out=['id'=>$replay,'replayed'=>true,'loyalty'=>$replayLoyalty];
        elseif($recentIp>=120||$recentScope>=30)$out=['error'=>'rate_limit','status'=>429];
        else{
            // A request is a wish, not a hold. Even an occupied time can be requested.
            $rec['availability']=['available'=>null,'reason'=>'manual_confirmation'];
            $raw=json_encode($rec,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR)."\n";
            if(@file_put_contents($log,$raw,FILE_APPEND|LOCK_EX)!==strlen($raw))throw new RuntimeException('Cannot append lead');
            $out=['id'=>$rec['id'],'replayed'=>false];
        }
    }catch(Throwable $e){error_log('CLIO booking store unavailable');$out=['error'=>'save_failed','status'=>503];}
    finally{if(is_resource($fp))fclose($fp);if(is_resource($lock)){flock($lock,LOCK_UN);fclose($lock);}}
    return $out;
}
