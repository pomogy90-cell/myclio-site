<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/website_home.php';
require_once __DIR__.'/website_action.php';
require_once __DIR__.'/module.php';
require_once __DIR__.'/report_view.php';
function analyticsTabVisible(callable $authorize): bool {
    return advertisingEnabled() && $authorize('advertising_view')===true;
}
function analyticsTab(array $query,array $goals,string $csrf,callable $authorize,?array $advertising=null,array $filters=[],array $options=[]): string {
    if (!analyticsTabVisible($authorize)) return '';
    $html='<link rel="stylesheet" href="/admin/advertising/dashboard.css"><link rel="stylesheet" href="/admin/advertising/manage_theme.css"><section class="clio-analytics" aria-label="Аналитика">';
    $html.=renderWebsiteHome($query,$goals,$authorize,$csrf);
    if ($authorize('advertising_finance')===true) {
        if ($filters) $html.=renderAdvertisingFilters($filters,$options,'index.php',$csrf);
        if ($advertising===null) $html.='<div class="panel"><h2>Реклама и финансы</h2><p>Данные пока недоступны.</p></div>';
        else $html.=renderAdvertisingDashboard($advertising).advertisingCharts($advertising).campaignDetails($advertising['campaigns']??[]);
    }
    return $html.'</section>';
}
