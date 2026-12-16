<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/financial_metrics.php';

function assembleReport(array $current,array $previous,array $filters,array $sources): array {
    $totals=array_merge($current['totals']??[],financialMetrics($current['totals']??[]));
    $baseline=array_merge($previous['totals']??[],financialMetrics($previous['totals']??[]));
    $campaigns=[];
    foreach ($current['campaigns']??[] as $row) {
        $campaigns[]=array_merge($row,financialMetrics($row));
    }
    $states=[];$times=[];
    foreach ($sources as $name=>$snapshot) {
        $states[$name]=$snapshot===null?'Нет данных':(!empty($snapshot['stale'])?'Устаревшие данные':'Актуально');
        if (is_int($snapshot['updated']??null)) $times[]=$snapshot['updated'];
    }
    return ['from'=>$filters['from'],'to'=>$filters['to'],'totals'=>$totals,
        'comparison'=>comparePeriods($totals,$baseline,array_keys($totals)),
        'campaigns'=>$campaigns,'daily'=>$current['daily']??[],
        'traffic_sources'=>$current['traffic_sources']??[],
        'popular_services'=>$current['popular_services']??[],
        'funnel'=>$current['funnel']??[],'sources'=>$states,
        'updated_at'=>$times?(new \DateTimeImmutable('@'.min($times)))->setTimezone(new \DateTimeZone('Europe/Moscow'))->format('d.m.Y H:i'):'Нет данных'];
}

function campaignDetails(array $rows): string {
    $e=static fn($v)=>htmlspecialchars((string)$v,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');
    $labels=['clicks'=>'Клики','cost'=>'Расходы, ₽','actions'=>'Целевые действия','cpa'=>'Стоимость цели, ₽','confirmed_bookings'=>'Подтверждённые записи','completed_visits'=>'Посещения','revenue'=>'Выручка, ₽','remuneration'=>'Вознаграждение, ₽','roas'=>'ROAS','romi'=>'ROMI, %'];
    $h='<section class="ad-campaign-details"><h3>Детализация кампаний</h3>';
    foreach ($rows as $row) {
        $h.='<details><summary>'.$e($row['name']??'Кампания').'</summary><p>Цель: '.$e(match($row['goal']??''){'clicks'=>'Клики','bookings'=>'Запись','answered_calls'=>'Отвеченные звонки',default=>'Не определена'}).'</p><dl>';
        foreach ($labels as $key=>$label) $h.='<dt>'.$e($label).'</dt><dd>'.(is_numeric($row[$key]??null)?number_format((float)$row[$key],2,',',' '):'—').'</dd>';
        $h.='</dl></details>';
    }
    return $h.'</section>';
}
