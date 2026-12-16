<?php
declare(strict_types=1);
namespace Myclio\Advertising;
function websiteActivityView(array $activity): string {
    $e=static fn($v)=>htmlspecialchars((string)$v,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');
    $fmt=static fn($v)=>is_numeric($v)?number_format((float)$v,1,',',' '):'—';
    $totals=$activity['audience']['totals']??[];
    $labels=['Посетители','Визиты','Просмотры','Новые посетители','Среднее время, сек.','Глубина просмотра','Отказы, %'];
    $h='<section aria-label="Аналитика сайта"><div class="panel"><h2>Посещаемость сайта</h2><div class="cards">';
    foreach ($labels as $i=>$label) $h.='<div class="stat"><b>'.$fmt($totals[$i]??null).'</b><span>'.$e($label).'</span></div>';
    $h.='</div></div><div class="panel"><h2>Действия на сайте</h2>';
    foreach ($activity['actions']??[] as $name=>$report) $h.='<div class="catbox">'.$e($name).': <strong>'.$fmt($report['totals'][0]??null).'</strong></div>';
    $h.='</div>';
    foreach (['pages'=>'Популярные страницы','sources'=>'Источники трафика','devices'=>'Устройства','geography'=>'География','hours'=>'Время посещений'] as $key=>$label) {
        $h.='<div class="panel"><h2>'.$label.'</h2>';
        $rows=$activity[$key]['data']??[];
        if (!$rows) $h.='<p>Нет данных</p>';
        foreach (array_slice($rows,0,10) as $row) $h.='<div class="catbox">'.$e($row['dimensions'][0]['name']??'Не определено').' — '.$fmt($row['metrics'][0]??null).'</div>';
        $h.='</div>';
    }
    return $h.'</section>';
}
