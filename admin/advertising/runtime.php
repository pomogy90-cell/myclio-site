<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/source_pipeline.php';
require_once __DIR__.'/manage_tab.php';
function runtimeGoals(): array {
    $out=[];
    foreach (['Успешная запись'=>'MYCLIO_METRICA_BOOKING_GOAL','Переход к записи'=>'MYCLIO_METRICA_OPEN_BOOKING_GOAL','Нажатие телефона'=>'MYCLIO_METRICA_PHONE_CLICK_GOAL'] as $label=>$env) {
        $v=getenv($env);$out[$label]=is_string($v)&&ctype_digit($v)?$v:null;
    }
    return $out;
}
function runtimeProfiles(): array {
    return campaignProfiles(['salon'=>getenv('MYCLIO_AD_CAMPAIGN_SALON'),'massage'=>getenv('MYCLIO_AD_CAMPAIGN_MASSAGE'),'solarium'=>getenv('MYCLIO_AD_CAMPAIGN_SOLARIUM')]);
}
function runtimeTags(): array {
    $out=[];
    foreach (['SALON','MASSAGE','SOLARIUM'] as $name) {
        $id=getenv('MYCLIO_AD_CAMPAIGN_'.$name);$tag=getenv('MYCLIO_AD_TAG_'.$name);
        if (is_string($id)&&ctype_digit($id)&&is_string($tag)&&$tag!=='') $out[$id]=$tag;
    }
    return array_filter($out,static fn($tag)=>count(array_keys($out,$tag,true))===1);
}
function runtimeOptions(array $f,array $goals,array $profiles): array {
    $o=['campaign'=>[],'service'=>[],'source'=>[]];
    foreach ($profiles as $p) $o[(string)'campaign'][(string)$p['id']]=$p['name'];
    try {
        $s=sourceSnapshots($f['from'],$f['to'],$goals,$profiles,dirname(__DIR__,2).'/api/data');
        foreach ($s['crm']['data']['leads']??[] as $r) if (is_string($r['source']??null)&&$r['source']!=='') $o['source'][$r['source']]=$r['source'];
        foreach ($s['crm']['data']['items']??[] as $r) {
            $v=$r['services']??[];if (!is_array($v)||!$v) $v=[$r['service']??''];
            foreach ($v as $name) if (is_string($name)&&$name!=='') $o['service'][$name]=$name;
        }
    } catch (\Throwable $e) {error_log('Analytics filter options: '.get_class($e));}
    return $o;
}
function runtimeFilters(array $q,array $options=[]): array {
    try {return reportFilters(['preset'=>$q['website_period']??'7d','from'=>$q['website_from']??'','to'=>$q['website_to']??'','campaign'=>$q['campaign']??'','service'=>$q['service']??'','source'=>$q['source']??'','granularity'=>$q['granularity']??'day'],array_map(static fn($v)=>array_map('strval',array_keys($v)),$options));}
    catch (\InvalidArgumentException $e) {return reportFilters(['preset'=>'7d'],[]);}
}
function renderAnalyticsRoute(array $query,string $csrf,callable $authorize): string {
    if (!analyticsTabVisible($authorize)) return '';
    $goals=runtimeGoals();$report=null;$options=[];$filters=[];
    if ($authorize('advertising_finance')===true) {
        try {
            $profiles=runtimeProfiles();
            $periodQuery=array_intersect_key($query,array_flip(['website_period','website_from','website_to']));
            $options=runtimeOptions(runtimeFilters($periodQuery),$goals,$profiles);
            $filters=runtimeFilters($query,$options);
            $report=loadCombinedReport($filters,$goals,$profiles,dirname(__DIR__,2).'/api/data',runtimeTags());
        }
        catch (\Throwable $e) {error_log('Analytics report: '.get_class($e));}
    }
    return analyticsTab($query,$goals,$csrf,$authorize,$report,$filters,$options);
}
function handleAnalyticsPost(array $post,callable $authorize,callable $verifyCsrf): bool {
    if (!analyticsTabVisible($authorize)) return false;
    try {return websiteRefreshAction($post,$authorize,$verifyCsrf);}
    catch (\Throwable $e) {error_log('Analytics refresh: '.get_class($e));return false;}
}
