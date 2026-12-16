<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/install.php';
require_once __DIR__.'/attribution.php';
// Invoke only after successful host persistence, with server-validated IDs.
function attributionOperation(callable $operation): mixed {
    if (!advertisingEnabled()) return null;
    try {
        $path=privateAdvertisingDirectory().'/attribution.sqlite';
        if (!is_file($path)) throw new \RuntimeException('Attribution migration required');
        return $operation(new AttributionStore(new \PDO('sqlite:'.$path)));
    } catch (\Throwable $e) {error_log('Analytics attribution: '.get_class($e));return null;}
}
function registerAdLead(string $leadId,?string $campaign,?string $source,?string $tag,?string $yclid): void {
    $allowed=array_filter(array_map('strval',[getenv('MYCLIO_AD_CAMPAIGN_SALON'),getenv('MYCLIO_AD_CAMPAIGN_MASSAGE'),getenv('MYCLIO_AD_CAMPAIGN_SOLARIUM')]));
    if (!in_array($campaign,$allowed,true)) $campaign=null;
    attributionOperation(static function(AttributionStore $store) use ($leadId,$campaign,$source,$tag,$yclid) {
        $store->linkLead($leadId,$store->touch($campaign,$source,$tag,$yclid));
    });
}
function registerAdBooking(string $bookingId,string $leadId,callable $authorize): void {
    if ($authorize('advertising_link')!==true) return;
    attributionOperation(static fn(AttributionStore $store)=>$store->linkBooking($bookingId,$leadId));
}
