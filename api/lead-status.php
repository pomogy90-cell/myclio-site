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
function klio_lead_statuses($dir) {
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
