<?php
declare(strict_types=1);
namespace Myclio\Advertising;
if (PHP_SAPI!=='cli') {http_response_code(404);exit;}
require_once __DIR__.'/runtime.php';
function websiteGoals(): array {
    $out=[];
    foreach (['Успешная запись'=>'MYCLIO_METRICA_BOOKING_GOAL','Переход к записи'=>'MYCLIO_METRICA_OPEN_BOOKING_GOAL','Нажатие телефона'=>'MYCLIO_METRICA_PHONE_CLICK_GOAL'] as $label=>$env) {
        $v=getenv($env);$out[$label]=is_string($v)&&ctype_digit($v)?$v:null;
    }
    return $out;
}
if (realpath($_SERVER['SCRIPT_FILENAME']??'')!==__FILE__) return;
if (!advertisingEnabled()) exit(0);
exit(runScheduledRefresh(static function(): void {
    $today=new \DateTimeImmutable('today',new \DateTimeZone('Europe/Moscow'));
    $goals=websiteGoals();
    foreach ([[0,0],[1,1],[6,0],[29,0]] as [$start,$end]) {
        $from=$today->modify("-$start days")->format('Y-m-d');
        $to=$today->modify("-$end days")->format('Y-m-d');
        try {refreshWebsiteSnapshot($from,$to,$goals);} catch (\Throwable $e) {error_log('Analytics website refresh: '.get_class($e));}
        try {loadCombinedReport(period($from,$to),$goals,runtimeProfiles(),dirname(__DIR__,2).'/api/data',runtimeTags(),true);}
        catch (\Throwable $e) {error_log('Analytics scheduled sources: '.get_class($e));}
    }
    drainWebsiteQueue($goals,static function(string $from,string $to) use ($goals): bool {
        try {
            $r=loadCombinedReport(period($from,$to),$goals,runtimeProfiles(),dirname(__DIR__,2).'/api/data',runtimeTags(),true);
            foreach (array_merge(['crm','metrica'],runtimeProfiles()&&configuration()['direct_token']!==null?['direct']:[]) as $name) if (($r['sources'][$name]??null)!=='Актуально') return false;
            return true;
        } catch (\Throwable $e) {error_log('Analytics queued sources: '.get_class($e));return false;}
    });
},privateAdvertisingDirectory()));
