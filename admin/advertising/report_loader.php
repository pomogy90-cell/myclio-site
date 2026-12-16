<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/campaigns.php';
require_once __DIR__.'/crm.php';
require_once __DIR__.'/report_view.php';
require_once __DIR__.'/website_loader.php';
require_once __DIR__.'/direct.php';
function reportPeriodData(string $from,string $to,array $profiles,?array $direct,?array $leads,?array $website,array $verifiedTags=[]): array {
    period($from,$to);
    $ids=array_column($profiles,'id');
    $ad=directCampaignTotals($direct??[],$ids);
    $crm=[];
    if ($leads!==null) foreach ($profiles as $p) {
        $tag=$verifiedTags[$p['id']]??null;
        if (is_string($tag)&&$tag!=='') $crm[$p['id']]=crmSummary($leads,$from,$to,$tag);
    }
    $campaigns=campaignReport($profiles,$ad,$crm,[]);
    $totals=$leads===null?[]:crmSummary($leads,$from,$to);
    foreach (['impressions','clicks','cost'] as $key) {
        $totals[$key]=count($ad)===count($ids)&&$ids?0:null;
        foreach ($ad as $row) $totals[$key]=$totals[$key]===null||!is_numeric($row[$key]??null)?null:$totals[$key]+$row[$key];
    }
    $totals['visits']=$website['audience']['visits']??null;
    $totals['actions']=null;
    $totals['revenue']=null;
    return ['totals'=>$totals,'campaigns'=>array_values($campaigns),'daily'=>[],'funnel'=>['bookings'=>$totals['bookings']??null,'confirmed_bookings'=>$totals['confirmed_bookings']??null,'completed_visits'=>$totals['completed_visits']??null]];
}
function combinedReport(array $filters,array $profiles,array $current,array $previous,array $verifiedTags=[]): array {
    $p=period($filters['from'],$filters['to']);
    $build=static function(array $s,string $from,string $to) use ($profiles,$verifiedTags):array {
        return reportPeriodData($from,$to,$profiles,$s['direct']['data']['report']??null,$s['crm']['data']['leads']??null,$s['metrica']['data']['activity']??null,$verifiedTags);
    };
    return assembleReport($build($current,$p['from'],$p['to']),$build($previous,$p['previous_from'],$p['previous_to']),$filters,$current);
}
