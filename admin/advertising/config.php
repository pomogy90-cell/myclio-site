<?php
declare(strict_types=1);
namespace Myclio\Advertising;

function configuration(): array {
    $env = static function(string $key): ?string {
        $value = getenv($key);
        return $value === false || trim($value) === '' ? null : trim($value);
    };
    return [
        'metrica_token' => $env('MYCLIO_METRICA_TOKEN'),
        'metrica_counter' => $env('MYCLIO_METRICA_COUNTER'),
        'direct_token' => $env('MYCLIO_DIRECT_TOKEN'),
        'direct_login' => $env('MYCLIO_DIRECT_LOGIN'),
        'booking_goal' => $env('MYCLIO_METRICA_BOOKING_GOAL'),
        'cache_ttl' => 900,
        'timezone' => 'Europe/Moscow',
    ];
}
