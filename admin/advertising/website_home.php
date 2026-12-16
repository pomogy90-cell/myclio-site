<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/website_loader.php';
require_once __DIR__.'/website_view.php';
require_once __DIR__.'/filters.php';

function renderWebsiteHome(array $query,array $goals,callable $authorize): string {
    if (!advertisingEnabled()||$authorize('advertising_view')!==true) return '';
    $preset=$query['website_period']??'7d';
    if (!is_string($preset)||!in_array($preset,['today','yesterday','7d','30d'],true)) $preset='7d';
    $f=reportFilters(['preset'=>$preset],[]);
    $h='<div class="panel"><h2>Аналитика сайта · Яндекс.Метрика</h2><div class="filters">';
    foreach (['today'=>'Сегодня','yesterday'=>'Вчера','7d'=>'7 дней','30d'=>'30 дней'] as $k=>$label) {
        $h.='<a class="chip'.($k===$preset?' on':'').'" href="index.php?p=dashboard&amp;website_period='.$k.'">'.$label.'</a>';
    }
    $h.='</div>';
    try {$snapshot=websiteSnapshot($f['from'],$f['to'],$goals);}
    catch (\Throwable $e) {error_log('MYCLIO website cache unavailable: '.get_class($e));$snapshot=null;}
    if ($snapshot===null) return $h.'<p>Статистика пока недоступна. Ожидается обновление.</p></div>';
    $updated=(new \DateTimeImmutable('@'.$snapshot['updated']))->setTimezone(new \DateTimeZone('Europe/Moscow'))->format('d.m.Y H:i');
    $h.='<p style="color:var(--mut)">Обновлено: '.$updated.' МСК'.(!empty($snapshot['stale'])?' · данные устарели':'').'</p></div>';
    return $h.websiteActivityView($snapshot['data']['activity']??[]);
}
