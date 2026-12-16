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
function runtimeFilters(array $q): array {
    try {return reportFilters(['preset'=>$q['website_period']??'7d','from'=>$q['website_from']??'','to'=>$q['website_to']??''],[]);}
    catch (\InvalidArgumentException $e) {return reportFilters(['preset'=>'7d'],[]);}
}
function renderAnalyticsRoute(array $query,string $csrf,callable $authorize): string {
    if (!analyticsTabVisible($authorize)) return '';
    $goals=runtimeGoals();$report=null;
    if ($authorize('advertising_finance')===true) {
        try {$report=loadCombinedReport(runtimeFilters($query),$goals,runtimeProfiles(),dirname(__DIR__,2).'/api/data');}
        catch (\Throwable $e) {error_log('Analytics report: '.get_class($e));}
    }
    return analyticsTab($query,$goals,$csrf,$authorize,$report);
}
function handleAnalyticsPost(array $post,callable $authorize,callable $verifyCsrf): bool {
    if (!analyticsTabVisible($authorize)) return false;
    try {return websiteRefreshAction($post,$authorize,$verifyCsrf);}
    catch (\Throwable $e) {error_log('Analytics refresh: '.get_class($e));return false;}
}
