<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/financial_metrics.php';

function campaignProfiles(array $ids): array {
    $definitions=['salon'=>['name'=>'Салон Клио','goal'=>'clicks'],'massage'=>['name'=>'Массаж','goal'=>'bookings'],'solarium'=>['name'=>'Солярий','goal'=>'answered_calls']];
    $seen=[];
    foreach ($definitions as $key=>&$profile) {
        $id=(string)($ids[$key] ?? '');
        if ($id==='') {unset($definitions[$key]);continue;}
        if (!ctype_digit($id) || isset($seen[$id])) throw new \InvalidArgumentException('Invalid or duplicate campaign ID');
        $seen[$id]=true;
        $profile['id']=$id;
    }
    unset($profile);
    return $definitions;
}

function campaignReport(array $profiles,array $direct,array $crm,array $calls): array {
    $result=[];
    foreach ($profiles as $key=>$profile) {
        $id=$profile['id'];
        $row=array_merge(['impressions'=>null,'clicks'=>null,'cost'=>null,'bookings'=>null,'answered_calls'=>null,'revenue'=>null],$direct[$id] ?? [],$crm[$id] ?? []);
        // Only a verified call source may supply answered calls.
        $row['answered_calls']=null;
        if (($calls[$id]['verified'] ?? false)===true) $row['answered_calls']=metricValue($calls[$id],'answered_calls');
        $row['actions']=metricValue($row,$profile['goal']);
        $result[$key]=array_merge(financialMetrics($row),['id'=>$id,'name'=>$profile['name'],'goal'=>$profile['goal']]);
    }
    return $result;
}

function directCampaignTotals(array $report,array $campaignIds): array {
    if (($report['state'] ?? '')!=='ready') return [];
    $out=[];
    foreach ($campaignIds as $id) $out[(string)$id]=['impressions'=>0.0,'clicks'=>0.0,'cost'=>0.0];
    foreach ($report['rows'] ?? [] as $row) {
        $id=(string)($row['CampaignId'] ?? '');
        if (!isset($out[$id])) continue;
        foreach (['impressions'=>'Impressions','clicks'=>'Clicks','cost'=>'Cost'] as $key=>$field) {
            $value=metricValue($row,$field);
            $out[$id][$key]=$out[$id][$key]===null || $value===null ? null : $out[$id][$key]+$value;
        }
    }
    return $out;
}
