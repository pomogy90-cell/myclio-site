<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/report_loader.php';
require_once __DIR__.'/journal_source.php';
require_once __DIR__.'/attribution.php';
require_once __DIR__.'/report_scope.php';
require_once __DIR__.'/filters.php';

function sourceSnapshots(string $from,string $to,array $goals,array $profiles,string $crmDir,bool $refresh=false): array {
    period($from,$to);
    $ids=array_map('strval',array_column($profiles,'id'));
    $cache=new AnalyticsCache(privateAdvertisingDirectory(),900);
    $key=hash('sha256',json_encode([$from,$to,$ids],JSON_THROW_ON_ERROR));
    $loaders=[
        'direct'=>static function() use ($from,$to,$ids) {
            if (!$ids) return ['complete'=>false,'retryable'=>false];
            $c=configuration();
            $r=(new DirectClient((string)$c['direct_token'],$c['direct_login']))->report($from,$to,$ids);
            return ['complete'=>$r['state']==='ready','retryable'=>$r['state']==='pending','report'=>$r];
        },
        'crm'=>static function() use ($crmDir,$ids) {
            $leads=crmLeads($crmDir);
            $items=journalSnapshot($crmDir);
            $db=privateAdvertisingDirectory().'/attribution.sqlite';
            $links=is_file($db)?(new AttributionStore(new \PDO('sqlite:'.$db)))->bookingCampaigns($ids):null;
            // Keep only fields needed for aggregation; no client names or contacts.
            $items=array_map(static fn($r)=>array_intersect_key($r,array_flip(['id','date','state','deleted','done','amount','pay','reward','services','service','client_id'])),$items);
            return ['complete'=>true,'leads'=>$leads,'items'=>$items,'links'=>$links];
        }
    ];
    if ($refresh) {
        if (PHP_SAPI!=='cli') throw new \RuntimeException('CLI only');
        $out=refreshSources($cache,$loaders,$key);
        $out['metrica']=refreshWebsiteSnapshot($from,$to,$goals);
    } else {
        $out=[];
        foreach ($loaders as $name=>$unused) $out[$name]=$cache->read($name.':'.$key);
        $out['metrica']=websiteSnapshot($from,$to,$goals);
    }
    $out['calls']=null;
    return $out;
}
function enrichPeriod(array $base,array $sources,string $from,string $to,array $profiles): array {
    $activity=$sources['metrica']['data']['activity']??null;
    $direct=$sources['direct']['data']['report']??null;
    $crm=$sources['crm']['data']??null;
    $items=$crm['items']??null;$links=$crm['links']??null;$leads=$crm['leads']??null;
    $base['totals']['visits']=$activity['audience']['totals'][1]??null;
    if (is_array($items)) {
        $finance=journalFinance($items,$links??[],$from,$to);
        $base['totals']=array_merge($base['totals'],$finance);
        foreach ($base['campaigns'] as &$row) {
            if ($links===null) continue;
            $f=journalFinance($items,$links,$from,$to,(string)$row['id']);
            if (!empty($f['attribution_incomplete'])) {
                $f['revenue']=null;$f['remuneration']=null;
            }
            $row=array_merge($row,$f);
        }
        unset($row);
    }
    $visits=[];
    foreach ($activity['daily']['data']??[] as $r) {
        $d=$r['dimensions'][0]['name']??null;
        if (is_string($d)) $visits[$d]=$r['metrics'][1]??null;
    }
    $daily=[];
    for ($d=new \DateTimeImmutable($from);$d->format('Y-m-d')<=$to;$d=$d->modify('+1 day')) {
        $day=$d->format('Y-m-d');
        $cost=null;
        if ($profiles && ($direct['state']??null)==='ready') {
            $cost=0.0;
            foreach ($direct['rows']??[] as $r) if (($r['Date']??null)===$day) $cost=$cost===null||!is_numeric($r['Cost']??null)?null:$cost+(float)$r['Cost'];
        }
        $l=is_array($leads)?crmSummary($leads,$day,$day):[];
        $f=is_array($items)?journalFinance($items,$links??[],$day,$day):[];
        $daily[]=['date'=>$day,'visits'=>$visits[$day]??null,'cost'=>$cost,'bookings'=>$l['bookings']??null,'confirmed_bookings'=>$l['confirmed_bookings']??null,'revenue'=>$f['revenue']??null];
    }
    if (!empty($crm['scope_linked_only'])) {
        // Linked subset is not proof of complete campaign revenue.
        foreach (['revenue','remuneration','paid_visits','completed_visits','balance_before_other_costs'] as $k) $base['totals'][$k]=null;
        foreach ($base['campaigns'] as &$row) foreach (['revenue','remuneration','paid_visits','completed_visits','balance_before_other_costs'] as $k) $row[$k]=null;
        unset($row);
        foreach ($daily as &$day) $day['revenue']=null;
        unset($day);
    }
    $base['daily']=$daily;
    $base['funnel']=array_intersect_key($base['totals'],array_flip(['bookings','confirmed_bookings','completed_visits']));
    return $base;
}
function loadCombinedReport(array $filters,array $goals,array $profiles,string $crmDir,array $tags=[],bool $refresh=false): array {
    $p=period($filters['from'],$filters['to']);
    $a=sourceSnapshots($p['from'],$p['to'],$goals,$profiles,$crmDir,$refresh);
    $b=sourceSnapshots($p['previous_from'],$p['previous_to'],$goals,$profiles,$crmDir,$refresh);
    $profiles=scopedProfiles($profiles,$filters);
    $build=static function($s,$from,$to) use ($profiles,$tags,$filters) {
        $s=scopeSources($s,$filters,$tags);
        return enrichPeriod(reportPeriodData($from,$to,$profiles,$s['direct']['data']['report']??null,$s['crm']['data']['leads']??null,$s['metrica']['data']['activity']??null,$tags),$s,$from,$to,$profiles);
    };
    $report=assembleReport($build($a,$p['from'],$p['to']),$build($b,$p['previous_from'],$p['previous_to']),$filters,scopeSources($a,$filters,$tags));
    // Overall salon receipts are not attributable advertising revenue.
    foreach (['roas','romi','customer_acquisition_cost','confirmed_booking_cost','visit_cost','booking_conversion','contribution_after_advertising'] as $key) {
        $report['totals'][$key]=null;
        $report['comparison'][$key]=compareMetric(null,null);
    }
    $report['daily']=aggregateDaily($report['daily'],$filters['granularity']??'day',['visits','cost','bookings','confirmed_bookings','revenue']);
    return $report;
}
