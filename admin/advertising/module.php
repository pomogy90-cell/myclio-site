<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/dashboard.php';
require_once __DIR__.'/charts.php';
require_once __DIR__.'/filters.php';
require_once __DIR__.'/refresh.php';

function advertisingPage(array $data,array $filters,array $options,string $action,string $csrf,callable $authorize): string {
    if ($authorize('advertising_finance')!==true) throw new \RuntimeException('Access denied');
    $data['daily']=aggregateDaily($data['daily']??[],$filters['granularity'],['visits','cost','bookings','confirmed_bookings','revenue']);
    foreach ($data['comparison']??[] as $key=>$comparison) {
        $data['comparison'][$key]['percent']=$comparison['percent_change']??null;
    }
    return '<link rel="stylesheet" href="/admin/advertising/dashboard.css">'.renderAdvertisingFilters($filters,$options,$action,$csrf).renderAdvertisingDashboard($data).advertisingCharts($data);
}

function advertisingRefreshAction(array $post,callable $authorize,callable $verifyCsrf,callable $enqueue): void {
    if (($_SERVER['REQUEST_METHOD']??'')!=='POST'||$authorize('advertising_finance')!==true) throw new \RuntimeException('Access denied');
    if (!is_string($post['csrf']??null)||$verifyCsrf($post['csrf'])!==true) throw new \RuntimeException('Invalid CSRF');
    if (($post['action']??'')!=='advertising_refresh') throw new \InvalidArgumentException('Invalid action');
    // Host queue must enforce cooldown and deduplication.
    $enqueue();
}
