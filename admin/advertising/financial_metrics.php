<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/metrics.php';

function metricValue(array $row, string $key): ?float {
    if (!isset($row[$key]) || !is_numeric($row[$key])) return null;
    $value = (float)$row[$key];
    return is_finite($value) ? $value : null;
}

function financialMetrics(array $row): array {
    $cost = metricValue($row,'cost');
    $revenue = metricValue($row,'revenue');
    $remuneration = metricValue($row,'remuneration');
    $otherCosts = metricValue($row,'other_variable_costs');
    $margin = $revenue !== null && $remuneration !== null && $otherCosts !== null
        ? $revenue - $remuneration - $otherCosts : null;
    return array_merge(summarize($row), [
        'customer_acquisition_cost'=>ratio($cost,metricValue($row,'new_customers')),
        'confirmed_booking_cost'=>ratio($cost,metricValue($row,'confirmed_bookings')),
        'visit_cost'=>ratio($cost,metricValue($row,'completed_visits')),
        'average_check'=>ratio($revenue,metricValue($row,'paid_visits')),
        'contribution_before_advertising'=>$margin,
        'contribution_after_advertising'=>$margin !== null && $cost !== null ? round($margin-$cost,2) : null,
        'romi'=>ratio($margin !== null && $cost !== null ? $margin-$cost : null,$cost,100),
    ]);
}

function compareMetric(?float $current, ?float $previous): array {
    return [
        'current'=>$current,
        'previous'=>$previous,
        'absolute_change'=>$current !== null && $previous !== null ? round($current-$previous,2) : null,
        'percent_change'=>$current !== null && $previous !== null && $previous != 0.0
            ? round(($current-$previous)/abs($previous)*100,2) : null,
        'state'=>$current === null || $previous === null ? 'missing' : ($previous == 0.0 ? 'zero_baseline' : 'comparable'),
    ];
}

function comparePeriods(array $current,array $previous,array $keys): array {
    $out = [];
    foreach ($keys as $key) $out[$key] = compareMetric(metricValue($current,$key),metricValue($previous,$key));
    return $out;
}
