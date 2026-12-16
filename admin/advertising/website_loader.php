<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/website_activity.php';
require_once __DIR__.'/install.php';
require_once __DIR__.'/refresh.php';
require_once __DIR__.'/config.php';

function websiteCacheKey(string $from,string $to,array $goals): string {
    period($from,$to);
    ksort($goals);
    return 'website-v1:'.hash('sha256',json_encode([$from,$to,$goals],JSON_THROW_ON_ERROR));
}
function websiteSnapshot(string $from,string $to,array $goals): ?array {
    if (!advertisingEnabled()) return null;
    $cache=new AnalyticsCache(privateAdvertisingDirectory(),900);
    return $cache->read(websiteCacheKey($from,$to,$goals));
}
function refreshWebsiteSnapshot(string $from,string $to,array $goals): ?array {
    if (PHP_SAPI!=='cli') throw new \RuntimeException('CLI only');
    if (!advertisingEnabled()) return null;
    $cache=new AnalyticsCache(privateAdvertisingDirectory(),900);
    return $cache->refresh(websiteCacheKey($from,$to,$goals),static function() use ($from,$to,$goals) {
        $client=new MetricaClient((string)getenv('MYCLIO_METRICA_TOKEN'),(string)getenv('MYCLIO_METRICA_COUNTER'));
        $activity=websiteActivity($client,$from,$to,$goals);
        return ['complete'=>true,'activity'=>$activity];
    });
}
