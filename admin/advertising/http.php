<?php
declare(strict_types=1);
namespace Myclio\Advertising;

function apiRequest(string $url, array $headers, ?string $body = null): array {
    if (!in_array(parse_url($url, PHP_URL_HOST), ['api-metrika.yandex.net','api.direct.yandex.com'], true) || parse_url($url, PHP_URL_SCHEME) !== 'https') {
        throw new \InvalidArgumentException('Unsupported API endpoint');
    }
    $ch = curl_init($url);
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_HTTPHEADER => $headers,
        CURLOPT_CONNECTTIMEOUT => 5,
        CURLOPT_TIMEOUT => 25,
        CURLOPT_FOLLOWLOCATION => false,
        CURLOPT_SSL_VERIFYPEER => true,
        CURLOPT_SSL_VERIFYHOST => 2,
    ]);
    if ($body !== null) {
        curl_setopt($ch, CURLOPT_POST, true);
        curl_setopt($ch, CURLOPT_POSTFIELDS, $body);
    }
    $response = curl_exec($ch);
    $status = (int)curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
    curl_close($ch);
    if ($response === false) throw new \RuntimeException('Advertising API transport failure');
    return ['status' => $status, 'body' => $response];
}
function apiJson(array $response): array {
    if ($response['status'] !== 200) throw new \RuntimeException('Advertising API HTTP '.$response['status']);
    $data = json_decode($response['body'], true, 512, JSON_THROW_ON_ERROR);
    if (!is_array($data) || isset($data['error']) || isset($data['errors'])) throw new \RuntimeException('Advertising API invalid response');
    return $data;
}
