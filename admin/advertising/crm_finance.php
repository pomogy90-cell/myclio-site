<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/financial_metrics.php';

 // Input: authorized journal snapshot and verified booking-to-campaign mapping.
 // Period is service date, not cash transaction date.
function journalFinance(array $items,array $attribution,string $from,string $to,?string $campaign=null,?string $service=null): array {
    period($from,$to);
    $out=['revenue'=>0.0,'remuneration'=>0.0,'paid_visits'=>0,'completed_visits'=>0,'unattributed_bookings'=>0,'missing_payment'=>0,'missing_reward'=>0,'other_variable_costs'=>null];
    $seen=[];
    foreach ($items as $item) {
        $id=$item['id'] ?? null;
        if (!is_string($id) && !is_int($id)) throw new \RuntimeException('Journal ID missing');
        if (isset($seen[$id])) throw new \RuntimeException('Duplicate journal ID');
        $seen[$id]=true;
        if (!empty($item['deleted']) || !empty($item['state'])) continue;
        $date=$item['date'] ?? '';
        if (!is_string($date) || !preg_match('/^\d{4}-\d{2}-\d{2}$/D',$date)) throw new \RuntimeException('Invalid journal date');
        if ($date<$from || $date>$to) continue;
        $services=$item['services'] ?? [];
        if (!is_array($services) || !$services) $services=[$item['service'] ?? ''];
        if ($service!==null && !in_array($service,$services,true)) continue;
        $linked=$attribution[$id] ?? null;
        if ($linked===null) ++$out['unattributed_bookings'];
        if ($campaign!==null && $linked!==$campaign) continue;
        if (!empty($item['done'])) ++$out['completed_visits'];
        $amount=metricValue($item,'amount');
        $reward=metricValue($item,'reward');
        if ($amount!==null && $amount>=0 && in_array($item['pay'] ?? null,['cash','qr','sbp','term'],true)) {
            $out['revenue']+=$amount;
            ++$out['paid_visits'];
        } elseif (!empty($item['done']) || $amount!==null) ++$out['missing_payment'];
        if ($reward!==null && $reward>=0) $out['remuneration']+=$reward;
        elseif (!empty($item['done']) || $amount!==null) ++$out['missing_reward'];
    }
    $out['recorded_revenue']=$out['revenue'];
    $out['recorded_remuneration']=$out['remuneration'];
    if ($out['missing_payment']>0) $out['revenue']=null;
    if ($out['missing_reward']>0) $out['remuneration']=null;
    if ($campaign!==null && $out['unattributed_bookings']>0) $out['attribution_incomplete']=true;
    $out['balance_before_other_costs']=$out['revenue']!==null && $out['remuneration']!==null ? round($out['revenue']-$out['remuneration'],2) : null;
    $out['service_filter_nonadditive']=$service!==null;
    return $out;
}
