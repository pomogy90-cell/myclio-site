<?php
/* Read-only catalog and backward-compatible specialist profiles. No writes here. */
function klio_read_array($file) {
    $v = json_decode((string)@file_get_contents($file), true);
    return is_array($v) ? $v : null;
}
function klio_catalog() {
    $data = klio_read_array(__DIR__.'/content.json');
    $out = [];
    foreach (($data['prices'] ?? []) as $cat) {
        if (!is_string($cat['cat'] ?? null)) continue;
        foreach (($cat['rows'] ?? []) as $row) {
            if (!is_string($row[0] ?? null)) continue;
            $out[] = ['dir'=>$cat['cat'], 'name'=>trim($row[0]), 'price'=>(string)($row[1] ?? '')];
        }
    }
    return $out;
}
function klio_profiles($meta) {
    if (isset($meta['master_profiles']) && is_array($meta['master_profiles'])) return array_values($meta['master_profiles']);
    $out = [];
    foreach (($meta['specialists'] ?? []) as $name) {
        if (!is_string($name) || trim($name)==='') continue;
        $out[] = ['id'=>'legacy-'.substr(hash('sha256',$name),0,24), 'name'=>$name, 'active'=>true, 'services'=>[], 'configured'=>false];
    }
    return $out;
}
function klio_master_meta() {
    $m = klio_read_array(__DIR__.'/data/manage-meta.json');
    return $m;
}
function klio_has_service($profile,$dir,$name) {
    foreach (($profile['services'] ?? []) as $s)
        if (($s['dir'] ?? '') === $dir && ($s['name'] ?? '') === $name) return true;
    return false;
}
function klio_find_master($profiles,$name,$id='') {
    foreach ($profiles as $p) if (($id!=='' && ($p['id'] ?? '')===$id) || ($id==='' && ($p['name'] ?? '')===$name)) return $p;
    return null;
}
/* Current display identity. IDs are authoritative; aliases are display/legacy
   calendar compatibility only, never an authentication or employee-scope grant. */
function klio_current_profiles() {
    static $profiles=null;
    if($profiles===null)$profiles=klio_profiles(klio_master_meta()??[]);
    return $profiles;
}
function klio_master_label($id,$name,$profiles=null) {
    $profiles=$profiles??klio_current_profiles();
    $id=(string)$id;$name=(string)$name;
    if($id!=='')return klio_find_master($profiles,'',$id)['name']??$name;
    if($name==='')return '';
    $matches=[];
    foreach($profiles as $p)if(($p['name']??'')===$name||in_array($name,$p['aliases']??[],true))$matches[]=$p['name'];
    return count($matches)===1?$matches[0]:$name;
}
function klio_booking_master_view($it,$profiles=null) {
    if(isset($it['spec']))$it['spec']=klio_master_label($it['spec_id']??'',$it['spec'],$profiles);
    return $it;
}
function klio_lead_master_view($row,$profiles=null) {
    if(isset($row['fields']['Мастер'])) {
        $id=klio_lead_master_id($row);
        $row['fields']['Мастер']=klio_master_label($id,$row['fields']['Мастер'],$profiles);
    }
    return $row;
}
function klio_public_catalog() {
    $meta=klio_master_meta();
    $catalog=klio_catalog();
    $masters=[];
    foreach (klio_profiles($meta ?? []) as $p) {
        if (empty($p['active']) || empty($p['configured'])) continue;
        $services=[];
        foreach ($catalog as $s) if (klio_has_service($p,$s['dir'],$s['name'])) $services[]=['dir'=>$s['dir'],'name'=>$s['name']];
        if ($services) {
            $path=__DIR__.'/data/master-card-'.$p['id'].'.json';
            $stamp=is_file($path)?((string)filemtime($path).':'.(string)filesize($path)):'0';
            $masters[]=['id'=>$p['id'],'name'=>$p['name'],'services'=>$services,'card_revision'=>$stamp];
        }
    }
    return ['ok'=>true,'version'=>(int)($meta['v']??0),'services'=>$catalog,'masters'=>$masters];
}
function klio_assignment_ok($meta,$name,$dir,$services) {
    if ($dir==='Солярий') return in_array($name,['Солярий синий','Солярий оранжевый'],true);
    if (!isset($meta['master_profiles'])) return true; // legacy CRM before migration
    $p=klio_find_master(klio_profiles($meta),$name);
    if (!$p || empty($p['active'])) return false;
    if (empty($p['configured'])) return true;
    foreach ($services as $s) if (!klio_has_service($p,$dir,$s)) return false;
    return true;
}
