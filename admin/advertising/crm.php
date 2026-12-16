<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/metrics.php';

function crmLeads(string $directory): array {
    $statusRaw = file_get_contents($directory.'/status.json');
    if ($statusRaw === false) throw new \RuntimeException('CRM status unavailable');
    $statuses = json_decode($statusRaw,true,512,JSON_THROW_ON_ERROR);
    if (!is_array($statuses)) throw new \RuntimeException('Invalid CRM status');
    $file = fopen($directory.'/leads.jsonl','rb');
    if ($file === false) throw new \RuntimeException('CRM leads unavailable');
    $rows = [];
    try {
        while (($line = fgets($file)) !== false) {
            if (trim($line) === '') continue;
            $lead = json_decode($line,true,512,JSON_THROW_ON_ERROR);
            $id = $lead['id'] ?? null;
            if (!is_string($id) || $id === '') throw new \RuntimeException('CRM lead missing ID');
            $utm = is_array($lead['utm'] ?? null) ? $lead['utm'] : [];
            $source = trim((string)($utm['utm_source'] ?? $utm['source'] ?? ''));
            $campaign = trim((string)($utm['utm_campaign'] ?? $utm['campaign'] ?? ''));
            $yclid = trim((string)($lead['yclid'] ?? $utm['yclid'] ?? ''));
            $rows[$id] = [
                'id'=>$id,'date'=>$lead['date'] ?? null,
                'status'=>$statuses[$id]['s'] ?? 'new',
                'source'=>$source !== '' ? $source : ($yclid !== '' ? 'yandex_click' : 'unknown'),
                'campaign'=>$campaign !== '' ? $campaign : null,
                'has_yclid'=>$yclid !== '',
                'type'=>$lead['type'] ?? null,
            ];
        }
        if (!feof($file)) throw new \RuntimeException('CRM read incomplete');
    } finally { fclose($file); }
    return array_values($rows);
}

function crmSummary(array $rows,string $from,string $to,?string $campaign = null,?string $source = null): array {
    period($from,$to);
    $out = ['bookings'=>0,'confirmed_bookings'=>0,'cancelled_bookings'=>0,'completed_visits'=>0,'unknown_source'=>0,
        'new_customers'=>null,'repeat_customers'=>null,'revenue'=>null,'remuneration'=>null,'paid_visits'=>null];
    $tz = new \DateTimeZone('Europe/Moscow');
    $seen = [];
    foreach ($rows as $row) {
        if (isset($seen[$row['id']])) continue;
        $seen[$row['id']] = true;
        if (empty($row['date'])) throw new \RuntimeException('CRM lead missing date');
        $date = (new \DateTimeImmutable((string)$row['date'],$tz))->setTimezone($tz)->format('Y-m-d');
        if ($date < $from || $date > $to) continue;
        if ($campaign !== null && $row['campaign'] !== $campaign) continue;
        if ($source !== null && $row['source'] !== $source) continue;
        ++$out['bookings'];
        if (in_array($row['status'],['booked','done'],true)) ++$out['confirmed_bookings'];
        if ($row['status'] === 'cancel') ++$out['cancelled_bookings'];
        if ($row['status'] === 'done') ++$out['completed_visits'];
        if ($row['source'] === 'unknown') ++$out['unknown_source'];
    }
    return $out;
}
