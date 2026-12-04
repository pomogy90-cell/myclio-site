<?php
/* Shared calendar rules. The public API is a check, not a reservation.
   All confirmed booking writers must use bookings-write.lock. */
if(realpath($_SERVER['SCRIPT_FILENAME']??'')===__FILE__){http_response_code(403);exit;}
require_once __DIR__.'/master-catalog.php';
function klio_av_date($s){return is_string($s)&&preg_match('/^\d{4}-\d{2}-\d{2}$/D',$s)&&checkdate((int)substr($s,5,2),(int)substr($s,8,2),(int)substr($s,0,4));}
function klio_av_time($s){return is_string($s)&&preg_match('/^(?:[01]\d|2[0-3]):[0-5]\d$/D',$s);}
function klio_av_minutes($s){return (int)substr($s,0,2)*60+(int)substr($s,3,2);}
function klio_av_read($path,$default){
    if(!file_exists($path))return $default;
    $raw=@file_get_contents($path);
    if($raw===false)throw new RuntimeException('Calendar storage unavailable');
    $v=json_decode($raw,true,512,JSON_THROW_ON_ERROR);
    if(!is_array($v))throw new RuntimeException('Invalid calendar storage');
    return $v;
}
function klio_av_book($dir){
    $v=klio_av_read($dir.'/bookings.json',['version'=>0,'seq'=>0,'items'=>[]]);
    if(!isset($v['version'],$v['seq'],$v['items'])||!is_array($v['items'])||!is_int($v['version'])||!is_int($v['seq']))throw new RuntimeException('Invalid bookings');
    return $v;
}
function klio_av_lock($dir,$mode){
    $f=@fopen($dir.'/bookings-write.lock','c+b');
    if(!$f)throw new RuntimeException('Calendar lock unavailable');
    if(!flock($f,$mode)){fclose($f);throw new RuntimeException('Calendar lock unavailable');}
    return $f;
}
function klio_av_unlock($f){flock($f,LOCK_UN);fclose($f);}
function klio_av_same($id,$name,$otherId,$otherName){
    // Stable IDs survive a rename; legacy rows without IDs match by exact name.
    if((string)$id!==''&&(string)$otherId!=='')return (string)$id===(string)$otherId;
    return $name!==''&&$name===$otherName;
}
function klio_av_shift($dir,$id,$date){
    $all=klio_av_read($dir.'/employee-shifts.json',[]);
    $rows=$all[$id]??[];
    if(!is_array($rows))throw new RuntimeException('Invalid shift storage');
    if(!$rows)return ['start'=>'10:00','end'=>'21:00','basis'=>'salon_hours'];
    $shift=null;
    foreach($rows as $s){
        if(!is_array($s)||!klio_av_date($s['date']??null))throw new RuntimeException('Invalid shift row');
        if($s['date']!==$date)continue;
        if(empty($s['working']))continue;
        if(!klio_av_time($s['start']??null)||!klio_av_time($s['end']??null)||$s['start']>=$s['end']||$shift!==null)throw new RuntimeException('Invalid or ambiguous shift');
        $shift=['start'=>max('10:00',$s['start']),'end'=>min('21:00',$s['end']),'basis'=>'assigned_shift'];
    }
    return $shift;
}
function klio_av_duration($profile,$direction,$service){
    foreach($profile['services']??[] as $s)if(($s['dir']??'')===$direction&&($s['name']??'')===$service){
        $d=$s['duration_minutes']??null;
        return is_int($d)&&$d>=1&&$d<=660?$d:null;
    }
    return null;
}
function klio_av_interval($dir,$book,$id,$name,$date,$start,$end=null,$exclude=''){
    if(!klio_av_date($date)||!klio_av_time($start)||($end!==null&&(!klio_av_time($end)||$end<=$start)))return ['available'=>false,'reason'=>'invalid_interval'];
    $shift=klio_av_shift($dir,(string)$id,$date);
    if($shift===null||$start<$shift['start']||$start>=$shift['end']||($end!==null&&$end>$shift['end']))return ['available'=>false,'reason'=>'outside_shift'];
    foreach($book['items'] as $it){
        if(!is_array($it))throw new RuntimeException('Invalid booking row');
        if(!empty($it['deleted'])||in_array($it['state']??'',['canceled','noshow'],true)||($it['id']??'')===$exclude||($it['date']??'')!==$date)continue;
        if(!klio_av_same($id,$name,$it['spec_id']??'',klio_master_label($it['spec_id']??'',$it['spec']??'')))continue;
        if(!klio_av_time($it['start']??null)||!klio_av_time($it['end']??null)||$it['start']>=$it['end'])throw new RuntimeException('Invalid occupied interval');
        if(($end!==null&&$it['start']<$end&&$it['end']>$start)||($end===null&&$it['start']<=$start&&$it['end']>$start))
            return ['available'=>false,'reason'=>'slot_busy','schedule_basis'=>$shift['basis']];
    }
    return ['available'=>$end===null?null:true,'reason'=>$end===null?'duration_not_configured':'free','schedule_basis'=>$shift['basis']];
}
function klio_av_public($dir,$book,$id,$direction,$service,$date,$start){
    $meta=klio_av_read($dir.'/manage-meta.json',[]);
    $p=klio_find_master(klio_profiles($meta),'',$id);
    if(!$p||empty($p['active'])||empty($p['configured'])||!klio_has_service($p,$direction,$service))return ['available'=>false,'reason'=>'master_service_unavailable'];
    $published=false;foreach(klio_catalog() as $s)if($s['dir']===$direction&&$s['name']===$service){$published=true;break;}
    if(!$published)return ['available'=>false,'reason'=>'master_service_unavailable'];
    if(!klio_av_date($date)||!klio_av_time($start))return ['available'=>false,'reason'=>'invalid_interval'];
    $now=new DateTimeImmutable('now',new DateTimeZone('Europe/Moscow'));
    if($date.' '.$start<=$now->format('Y-m-d H:i'))return ['available'=>false,'reason'=>'past_time'];
    $d=klio_av_duration($p,$direction,$service);$end=null;
    if($d!==null){
        $m=klio_av_minutes($start)+$d;
        if($m>=1440)return ['available'=>false,'reason'=>'outside_shift','duration_minutes'=>$d];
        $end=sprintf('%02d:%02d',intdiv($m,60),$m%60);
    }
    $r=klio_av_interval($dir,$book,$id,$p['name'],$date,$start,$end);
    return $r+['duration_minutes'=>$d,'end'=>$end];
}
function klio_av_lead($dir,$rec){
    $b=$rec['booking'];
    if(($b['master_id']??'')===''||($b['requested_date']??'')===''||($b['requested_time']??'')==='')return ['available'=>null,'reason'=>'incomplete_request'];
    return klio_av_public($dir,klio_av_book($dir),$b['master_id'],$b['direction'],$b['service'],$b['requested_date'],$b['requested_time']);
}
