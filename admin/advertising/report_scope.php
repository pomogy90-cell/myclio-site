<?php
declare(strict_types=1);
namespace Myclio\Advertising;
function scopeSources(array $snap,array $filters,array $tags): array {
    $campaign=$filters['campaign']??null;$service=$filters['service']??null;$source=$filters['source']??null;
    if ($campaign===null&&$service===null&&$source===null) return $snap;
    // Website totals are not campaign/service/source cross-segment totals.
    $snap['metrica']=null;
    if ($service!==null||$source!==null) $snap['direct']=null;
    elseif ($campaign!==null&&isset($snap['direct']['data']['report']['rows'])) {
        $snap['direct']['data']['report']['rows']=array_values(array_filter($snap['direct']['data']['report']['rows'],static fn($r)=>(string)($r['CampaignId']??'')===$campaign));
    }
    if (!isset($snap['crm']['data'])) return $snap;
    $crm=&$snap['crm']['data'];
    $tag=$campaign===null?null:($tags[$campaign]??null);
    if ($service!==null||($campaign!==null&&$tag===null)) $crm['leads']=null;
    elseif (is_array($crm['leads']??null)) $crm['leads']=array_values(array_filter($crm['leads'],static fn($r)=>($tag===null||($r['campaign']??null)===$tag)&&($source===null||($r['source']??null)===$source)));
    if ($source!==null||($campaign!==null&&!is_array($crm['links']??null))) $crm['items']=null;
    elseif (is_array($crm['items']??null)) {
        $links=$crm['links']??[];
        $crm['items']=array_values(array_filter($crm['items'],static function($r)use($campaign,$service,$links){
            $services=$r['services']??[];if (!is_array($services)||!$services) $services=[$r['service']??''];
            return ($campaign===null||($links[$r['id']]??null)===$campaign)&&($service===null||in_array($service,$services,true));
        }));
    }
    // Preserve unknown attribution as unavailable, rather than a false zero.
    if ($campaign!==null && is_array($crm['items']??null)) {
        // Selected campaign totals represent only explicitly linked journal records.
        $crm['scope_linked_only']=true;
    }
    return $snap;
}
function scopedProfiles(array $profiles,array $filters): array {
    $id=$filters['campaign']??null;
    return $id===null?$profiles:array_values(array_filter($profiles,static fn($p)=>(string)$p['id']===$id));
}
