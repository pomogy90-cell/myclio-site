<?php
declare(strict_types=1);
namespace Myclio\Advertising;

// Render only after the host admin has authorized financial analytics access.
function renderAdvertisingDashboard(array $data): string {
    $e=static fn($v)=>htmlspecialchars((string)$v,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');
    $fmt=static fn($v,$suffix='')=>is_numeric($v)?number_format((float)$v,2,',',' ').$suffix:'—';
    $kpis=['visits'=>'Визиты','clicks'=>'Клики','cost'=>'Расходы, ₽','bookings'=>'Заявки','confirmed_bookings'=>'Подтверждены','revenue'=>'Выручка, ₽','cpa'=>'Стоимость цели, ₽','roas'=>'ROAS'];
    $h='<section class="ad-dashboard" aria-label="Рекламная аналитика"><header><h2>Рекламная аналитика</h2><p>'.$e($data['from']??'').' — '.$e($data['to']??'').'</p><small>Обновлено: '.$e($data['updated_at']??'Нет данных').'</small></header><div class="ad-kpis">';
    foreach ($kpis as $key=>$label) {
        $h.='<article><span>'.$e($label).'</span><strong>'.$fmt($data['totals'][$key]??null).'</strong>';
        $delta=$data['comparison'][$key]['percent_change']??null;
        if (is_numeric($delta)) $h.='<small>К прошлому периоду: '.$fmt($delta,'%').'</small>';
        $h.='</article>';
    }
    $h.='</div><h3>Рекламные кампании</h3><div class="ad-scroll"><table><thead><tr><th>Кампания</th><th>Показы</th><th>Клики</th><th>Расходы</th><th>Цели</th><th>Выручка</th></tr></thead><tbody>';
    foreach ($data['campaigns']??[] as $row) {
        $h.='<tr><th>'.$e($row['name']??'').'</th>';
        foreach (['impressions','clicks','cost','actions','revenue'] as $key) $h.='<td>'.$fmt($row[$key]??null).'</td>';
        $h.='</tr>';
    }
    $h.='</tbody></table></div><h3>Источники данных</h3><div class="ad-sources">';
    foreach ($data['sources']??[] as $key=>$state) $h.='<p>'.$e($key).': '.$e($state).'</p>';
    return $h.'</div><small>— показатель недоступен, а не равен нулю.</small></section>';
}
