<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/install.php';
require_once __DIR__.'/website_view.php';
require_once __DIR__.'/module.php';
require_once __DIR__.'/report_view.php';

function homeAdvertisingWidget(array $website,array $report,array $filters,array $options,string $action,string $csrf,callable $authorize): string {
    if (!advertisingEnabled() || $authorize('advertising_view')!==true) return '';
    $html=websiteActivityView($website);
    if ($authorize('advertising_finance')===true) {
        $html.=advertisingPage($report,$filters,$options,$action,$csrf,$authorize);
        $html.=campaignDetails($report['campaigns']??[]);
    }
    return $html;
}
