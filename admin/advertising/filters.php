<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/metrics.php';

function reportFilters(array $input,array $allowed): array {
    $today=new \DateTimeImmutable('today',new \DateTimeZone('Europe/Moscow'));
    $preset=$input['preset']??'7d';
    if (!is_string($preset)||!in_array($preset,['today','yesterday','7d','30d','custom'],true)) throw new \InvalidArgumentException('Invalid period');
    $end=$preset==='yesterday'?$today->modify('-1 day'):$today;
    $start=match($preset){'7d'=>$end->modify('-6 days'),'30d'=>$end->modify('-29 days'),default=>$end};
    $from=$preset==='custom'?($input['from']??''):$start->format('Y-m-d');
    $to=$preset==='custom'?($input['to']??''):$end->format('Y-m-d');
    if (!is_string($from)||!is_string($to)) throw new \InvalidArgumentException('Invalid dates');
    $out=period($from,$to);
    $out['preset']=$preset;
    foreach (['campaign','service','source'] as $key) {
        $v=$input[$key]??'';
        if (!is_string($v)||($v!==''&&!in_array($v,$allowed[$key]??[],true))) throw new \InvalidArgumentException('Invalid filter');
        $out[$key]=$v===''?null:$v;
    }
    $granularity=$input['granularity']??'day';
    if (!in_array($granularity,['day','week','month'],true)) throw new \InvalidArgumentException('Invalid granularity');
    $out['granularity']=$granularity;
    return $out;
}
function renderAdvertisingFilters(array $f,array $options,string $action,string $csrf): string {
    $e=static fn($v)=>htmlspecialchars((string)$v,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');
    $h='<form method="get" action="'.$e($action).'" class="ad-filters"><input type="hidden" name="p" value="analytics">';
    $sets=['preset'=>['today'=>'Сегодня','yesterday'=>'Вчера','7d'=>'7 дней','30d'=>'30 дней','custom'=>'Свой период'],'granularity'=>['day'=>'По дням','week'=>'По неделям','month'=>'По месяцам']];
    foreach (['campaign'=>'Все кампании','service'=>'Все услуги','source'=>'Все источники'] as $k=>$label) $sets[$k]=[''=>$label]+($options[$k]??[]);
    foreach ($sets as $k=>$values) {
        $h.='<label>'.$e(['preset'=>'Период','granularity'=>'Группировка','campaign'=>'Кампания','service'=>'Услуга','source'=>'Источник'][$k]).'<select name="'.($k==='preset'?'website_period':$k).'">';
        foreach ($values as $v=>$label) $h.='<option value="'.$e($v).'"'.((string)($f[$k]??'')===(string)$v?' selected':'').'>'.$e($label).'</option>';
        $h.='</select></label>';
    }
    foreach (['from'=>'С','to'=>'По'] as $k=>$label) $h.='<label>'.$label.'<input type="date" name="website_'.$k.'" value="'.$e($f[$k]??'').'"></label>';
    $h.='<button type="submit">Применить</button></form>';
    $h.='<form method="post" action="'.$e($action).'"><input type="hidden" name="action" value="website_refresh"><input type="hidden" name="csrf" value="'.$e($csrf).'"><input type="hidden" name="from" value="'.$e($f['from']).'"><input type="hidden" name="to" value="'.$e($f['to']).'"><button type="submit">Обновить данные</button></form>';
    return $h;
}
function aggregateDaily(array $rows,string $granularity,array $metrics): array {
    if (!in_array($granularity,['day','week','month'],true)) throw new \InvalidArgumentException('Invalid granularity');
    $out=[];
    foreach ($rows as $row) {
        $date=new \DateTimeImmutable($row['date'],new \DateTimeZone('Europe/Moscow'));
        $key=match($granularity){'week'=>$date->modify('monday this week')->format('Y-m-d'),'month'=>$date->format('Y-m-01'),default=>$date->format('Y-m-d')};
        if (!isset($out[$key])) $out[$key]=['date'=>$key]+array_fill_keys($metrics,0.0);
        foreach ($metrics as $m) $out[$key][$m]=is_numeric($row[$m]??null)&&$out[$key][$m]!==null?$out[$key][$m]+(float)$row[$m]:null;
    }
    ksort($out);
    return array_values($out);
}
