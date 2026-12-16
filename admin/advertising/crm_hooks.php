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

function registerStoredLeadBooking(array $lead,string $bookingId): void {
    $id=$lead['id']??null;
    if (!is_string($id)||$id==='') return;
    $utm=is_array($lead['utm']??null)?$lead['utm']:[];
    $tag=$utm['utm_campaign']??$utm['campaign']??null;
    $source=$utm['utm_source']??$utm['source']??null;
    $campaign=null;
    foreach (['SALON','MASSAGE','SOLARIUM'] as $name) {
        $configured=getenv('MYCLIO_AD_TAG_'.$name);
        $candidate=getenv('MYCLIO_AD_CAMPAIGN_'.$name);
        if (is_string($tag)&&$configured!==false&&$configured!==''&&$tag===$configured&&is_string($candidate)&&ctype_digit($candidate)) {
            if ($campaign!==null&&$campaign!==$candidate) return;
            $campaign=$candidate;
        }
    }
    if ($campaign===null) return;
    attributionOperation(static function(AttributionStore $store) use ($id,$bookingId,$campaign,$source,$tag,$lead) {
        try {$store->linkLead($id,$store->touch($campaign,is_string($source)?$source:null,$tag,is_string($lead['yclid']??null)?$lead['yclid']:null));}
        catch (\RuntimeException $e) { /* Existing immutable lead link is retained. */ }
        $store->linkBooking($bookingId,$id);
    });
}
