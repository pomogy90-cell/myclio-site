<?php
declare(strict_types=1);
namespace Myclio\Advertising;
function advertisingCharts(array $data): string {
    $e=static fn($v)=>htmlspecialchars((string)$v,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');
    $h='<div class="ad-charts">';
    foreach (['visits'=>'Посещения','cost'=>'Расходы, ₽','bookings'=>'Заявки','confirmed_bookings'=>'Подтверждённые записи','revenue'=>'Выручка, ₽'] as $key=>$label) {
        $rows=$data['daily']??[];
        $values=array_map(static fn($r)=>is_numeric($r[$key]??null)?(float)$r[$key]:null,$rows);
        $max=max(1,...array_map(static fn($v)=>abs($v??0),$values));
        $h.='<article><h3>'.$e($label).'</h3><div class="ad-scroll"><svg viewBox="0 0 640 180" role="img" aria-label="'.$e($label).'">';
        $n=count($values); $previous=null;
        foreach ($values as $i=>$v) {
            if ($v===null) {$previous=null;continue;}
            $x=20+600*$i/max(1,$n-1); $y=90-75*$v/$max;
            if ($previous!==null) $h.='<line x1="'.$previous[0].'" y1="'.$previous[1].'" x2="'.$x.'" y2="'.$y.'" stroke="currentColor" stroke-width="2"/>';
            $h.='<circle cx="'.$x.'" cy="'.$y.'" r="3" fill="currentColor"><title>'.$e(($rows[$i]['date']??'').': '.$v).'</title></circle>';
            $previous=[$x,$y];
        }
        $h.='</svg></div><details><summary>Данные графика</summary><table>';
        foreach ($rows as $r) $h.='<tr><th>'.$e($r['date']??'').'</th><td>'.$e($r[$key]??'—').'</td></tr>';
        $h.='</table></details></article>';
    }
    foreach (['traffic_sources'=>'Источники трафика','popular_services'=>'Популярные услуги'] as $key=>$label) {
        $h.='<article><h3>'.$e($label).'</h3><table>';
        foreach ($data[$key]??[] as $r) $h.='<tr><th>'.$e($r['name']??'').'</th><td>'.$e($r['count']??'—').'</td></tr>';
        $h.='</table></article>';
    }
    $h.='<article><h3>Воронка заявок</h3>';
    $base=$data['funnel']['bookings']??null;
    foreach (['bookings'=>'Заявки','confirmed_bookings'=>'Подтверждены','completed_visits'=>'Посещения'] as $key=>$label) {
        $v=$data['funnel'][$key]??null;
        $h.='<p>'.$e($label).': '.$e($v??'—').'</p>';
        if (is_numeric($base)&&$base>0&&is_numeric($v)&&$v>=0&&$v<=$base) $h.='<progress max="'.$e($base).'" value="'.$e($v).'"></progress>';
    }
    return $h.'</article></div>';
}
