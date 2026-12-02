<?php
/* Shared lead state. Existing status.json stays read-only as a legacy fallback.
   manage-leads.json is the authoritative overlay, including explicit reopened states. */
function klio_lead_json($path) {
    if (!is_file($path)) return [];
    $raw=file_get_contents($path);
    $v=json_decode($raw===false?'':$raw,true);
    if (!is_array($v)) throw new RuntimeException('Invalid lead status storage');
    return $v;
}
function klio_lead_status_entry($s,$at,$by='') {
    $row=['s'=>$s,'t'=>(int)$at,'by'=>$by];
    if (in_array($s,['booked','done'],true)) $row['done']=max(1,(int)$at);
    if (in_array($s,['cancel','deleted'],true)) $row['del']=max(1,(int)$at);
    return $row;
}
function klio_lead_raw_statuses($dir) {
    $out=[];
    foreach (klio_lead_json($dir.'/status.json') as $id=>$row) {
        if (is_array($row)&&in_array($row['s']??'',['new','called','booked','done','cancel'],true))
            $out[$id]=klio_lead_status_entry($row['s'],$row['t']??0,$row['by']??'');
    }
    foreach (klio_lead_json($dir.'/manage-leads.json') as $id=>$row) {
        if (!is_array($row)) continue;
        $s=$row['s']??(!empty($row['done'])?'done':(!empty($row['del'])?'cancel':'new'));
        if (!in_array($s,['new','called','booked','done','cancel','deleted'],true)) continue;
        $out[$id]=klio_lead_status_entry($s,$row['t']??$row['done']??$row['del']??0,$row['by']??'');
    }
    return $out;
}
function klio_lead_status_write_locked($dir,$id,$status,$actor) {
    if (!in_array($status,['new','called','booked','done','cancel','deleted'],true)) throw new InvalidArgumentException('Invalid lead status');
    $path=$dir.'/manage-leads.json';
    $map=klio_lead_json($path);
    $map[$id]=klio_lead_status_entry($status,time(),$actor);
    $tmp=tempnam($dir,'lead-state-');
    if ($tmp===false) throw new RuntimeException('Cannot write lead state');
    try {
        $raw=json_encode($map,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
        if (file_put_contents($tmp,$raw)!==strlen($raw)||!chmod($tmp,0600)||!rename($tmp,$path))
            throw new RuntimeException('Cannot commit lead state');
    } finally {if (is_file($tmp)) unlink($tmp);}
}
function klio_lead_latest($file) {
    $out=[];
    if (!is_file($file)) return $out;
    $f=fopen($file,'rb');if (!$f) throw new RuntimeException('Cannot read leads');
    try {while (($line=fgets($f))!==false) {
        $row=json_decode($line,true);
        if (is_array($row)&&is_string($row['id']??null)&&$row['id']!=='') {
            unset($out[$row['id']]);$out[$row['id']]=$row;
        }
    }} finally {fclose($f);}
    return $out;
}
function klio_lead_master_id($row) {
    return (string)($row['master_id']??$row['fields']['ID мастера']??'');
}

/* Public lead types are untrusted input. Only server-generated staff IDs qualify. */
function klio_lead_is_staff_created($row){
    return ($row['type']??'')==='employee'&&preg_match('/^klio-emp-[a-f0-9]{24}$/D',(string)($row['id']??''));
}
/* A calendar entry is the source of truth for confirmation, not a label on a lead. */
function klio_lead_linked_booking($items,$id,$includeDeleted=false){
    foreach($items as $it)if(is_array($it)&&($includeDeleted||empty($it['deleted']))&&($it['source_lead']??null)===$id)return $it;
    return null;
}
function klio_lead_booking_state($it){
    if(!empty($it['deleted']))return 'deleted';
    if(in_array($it['state']??'',['canceled','noshow'],true))return $it['state'];
    if(!empty($it['done']))return 'completed';
    return 'confirmed';
}
function klio_lead_statuses($dir,$book=null){
    $out=klio_lead_raw_statuses($dir);
    if($book===null)$book=klio_lead_json($dir.'/bookings.json');
    foreach($book['items']??[] as $it){
        $id=$it['source_lead']??null;
        if(!is_string($id)||$id===''||($out[$id]['s']??'')==='deleted')continue;
        $c=$it['confirmation']??[];
        $at=(int)($c['at']??$out[$id]['t']??$it['history'][0]['t']??0);
        $by=(string)($c['by']??$out[$id]['by']??$it['history'][0]['u']??'Расписание');
        $state=klio_lead_booking_state($it);
        $out[$id]=klio_lead_status_entry($state==='confirmed'?'booked':'done',$at,$by)+[
            'booking_id'=>$it['id'],'booking_state'=>$state
        ];
    }
    return $out;
}
