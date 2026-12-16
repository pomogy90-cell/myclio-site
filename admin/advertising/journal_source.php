<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/crm_finance.php';

function journalSnapshot(string $directory): array {
    $fp=fopen($directory.'/bookings.json','rb');
    if ($fp===false) throw new \RuntimeException('Journal unavailable');
    try {
        if (!flock($fp,LOCK_SH)) throw new \RuntimeException('Journal lock unavailable');
        $raw=stream_get_contents($fp);
        if ($raw===false) throw new \RuntimeException('Journal read failed');
        $data=json_decode($raw,true,512,JSON_THROW_ON_ERROR);
        if (!is_array($data['items'] ?? null) || !isset($data['version'])) throw new \RuntimeException('Invalid journal snapshot');
        return $data['items'];
    } finally { fclose($fp); }
}

// Explicit links must come from an authorized CRM mapping; never infer by phone or name.
function campaignLinks(array $leads,array $items,array $links,array $campaignMap): array {
    $byLead=[]; $byBooking=[]; $out=[];
    foreach ($leads as $lead) $byLead[(string)$lead['id']]=$lead;
    foreach ($items as $item) $byBooking[(string)$item['id']]=true;
    foreach ($links as $bookingId=>$leadId) {
        if (!isset($byBooking[(string)$bookingId],$byLead[(string)$leadId])) continue;
        $lead=$byLead[(string)$leadId];
        $tag=$lead['campaign'] ?? null;
        if ($tag!==null && isset($campaignMap[$tag])) $out[(string)$bookingId]=(string)$campaignMap[$tag];
    }
    return $out;
}

function customerHistory(array $items,string $from,string $to,bool $historyComplete=false): array {
    period($from,$to);
    if (!$historyComplete) return ['new_customers'=>null,'repeat_customers'=>null];
    $first=[]; $inPeriod=[];
    foreach ($items as $item) {
        if (!empty($item['deleted']) || !empty($item['state']) || empty($item['done'])) continue;
        $id=$item['client_id'] ?? null;
        $date=$item['date'] ?? null;
        if ((!is_string($id) && !is_int($id)) || (string)$id==='' || !is_string($date)) return ['new_customers'=>null,'repeat_customers'=>null];
        if (!isset($first[$id]) || $date<$first[$id]) $first[$id]=$date;
        if ($date>=$from && $date<=$to) $inPeriod[$id]=true;
    }
    $new=0; $repeat=0;
    foreach ($inPeriod as $id=>$_) { if ($first[$id]<$from) ++$repeat; else ++$new; }
    return ['new_customers'=>$new,'repeat_customers'=>$repeat];
}
