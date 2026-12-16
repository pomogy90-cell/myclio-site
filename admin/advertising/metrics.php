<?php
declare(strict_types=1);
namespace Myclio\Advertising;

// Missing source values remain null, never fabricated as zero.
function ratio(?float $numerator, ?float $denominator, float $scale = 1): ?float {
    return $numerator === null || $denominator === null || $denominator <= 0
        ? null : round($numerator / $denominator * $scale, 2);
}
function summarize(array $row): array {
    $number = static function(string $key) use ($row): ?float {
        return isset($row[$key]) && is_numeric($row[$key]) ? (float)$row[$key] : null;
    };
    $cost = $number('cost');
    $clicks = $number('clicks');
    $impressions = $number('impressions');
    $bookings = $number('bookings');
    $revenue = $number('revenue');
    $actions = $number('actions');
    return array_merge($row, [
        'ctr' => ratio($clicks, $impressions, 100),
        'cpc' => ratio($cost, $clicks),
        'cpa' => ratio($cost, $actions),
        'booking_conversion' => ratio($bookings, $clicks, 100),
        'roas' => ratio($revenue, $cost, 100),
    ]);
}
function period(string $from, string $to): array {
    $tz = new \DateTimeZone('Europe/Moscow');
    $a = \DateTimeImmutable::createFromFormat('!Y-m-d', $from, $tz);
    $b = \DateTimeImmutable::createFromFormat('!Y-m-d', $to, $tz);
    if (!$a || !$b || $a->format('Y-m-d') !== $from || $b->format('Y-m-d') !== $to || $a > $b || $a->diff($b)->days > 365) {
        throw new \InvalidArgumentException('Invalid reporting period');
    }
    $days = $a->diff($b)->days + 1;
    return ['from'=>$from, 'to'=>$to,
        'previous_from'=>$a->modify("-$days days")->format('Y-m-d'),
        'previous_to'=>$a->modify('-1 day')->format('Y-m-d')];
}
