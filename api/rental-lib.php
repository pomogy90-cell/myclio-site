<?php
/* КЛИО · аренда кабинета: занятость специалиста, проверка пересечений, снимок для журнала.
   Хранение — те же items[] в bookings.json, без отдельной схемы и без фиктивного клиента. */

function is_rental($it){
    return is_array($it) && (($it['kind'] ?? '') === 'rental' || !empty($it['rental']));
}

function rental_busy($it){
    if (!is_array($it) || !empty($it['deleted']) || !empty($it['state'])) return false;
    return true;
}

function rental_overlap_find($items, $date, $start, $end, $spec, $excludeId = ''){
    if ($spec === '' || $date === '' || $start === '' || $end === '') return null;
    $s = strtotime("$date $start");
    $e = strtotime("$date $end");
    if (!$s || !$e) return null;
    foreach (($items ?? []) as $it) {
        if (!rental_busy($it)) continue;
        if (($it['id'] ?? '') === $excludeId) continue;
        if (($it['date'] ?? '') !== $date) continue;
        if (($it['spec'] ?? '') !== $spec) continue;
        $is = strtotime(($it['date'] ?? '') . ' ' . ($it['start'] ?? ''));
        $ie = strtotime(($it['date'] ?? '') . ' ' . ($it['end'] ?? ''));
        if ($is && $ie && $is < $e && $ie > $s) return $it;
    }
    return null;
}

function rental_parse_date($raw){
    $raw = trim((string)$raw);
    if (preg_match('/^\d{4}-\d{2}-\d{2}$/', $raw)) return $raw;
    if (preg_match('/^(\d{1,2})[.\/](\d{1,2})[.\/](\d{2,4})$/', $raw, $m)) {
        $y = (int)$m[3]; if ($y < 100) $y += 2000;
        return sprintf('%04d-%02d-%02d', $y, (int)$m[2], (int)$m[1]);
    }
    return '';
}

function rental_parse_time($raw){
    $raw = trim((string)$raw);
    if (preg_match('/^(\d{1,2}):(\d{2})$/', $raw, $m)) return sprintf('%02d:%02d', (int)$m[1], (int)$m[2]);
    return '';
}

/* Длительность услуги для клиентской заявки: явное поле, иначе 60 минут. */
function rental_lead_duration_min($fields){
    if (!is_array($fields)) return 60;
    foreach (['Длительность', 'Длительность мин', 'duration'] as $k) {
        if (!isset($fields[$k])) continue;
        $n = (int)preg_replace('/\D/', '', (string)$fields[$k]);
        if ($n > 0 && $n <= 12 * 60) return $n;
    }
    return 60;
}

function rental_lead_conflict($items, $fields){
    if (!is_array($fields)) return null;
    $spec = trim((string)($fields['Мастер'] ?? $fields['Специалист'] ?? ''));
    if ($spec === '' || $spec === 'Любой мастер') return null; /* другие специалисты остаются доступны */
    $date = rental_parse_date($fields['Желаемая дата'] ?? $fields['Дата'] ?? '');
    $start = rental_parse_time($fields['Желаемое время'] ?? $fields['Время'] ?? '');
    if ($date === '' || $start === '') return null;
    $dur = rental_lead_duration_min($fields);
    $endTs = strtotime("$date $start") + $dur * 60;
    $end = date('H:i', $endTs);
    $hit = rental_overlap_find($items, $date, $start, $end, $spec, '');
    if ($hit && is_rental($hit)) return $hit;
    return null;
}

function rental_public_label($it){
    $paid = !empty($it['paid']) || (!empty($it['pay']) && isset($it['amount']) && $it['amount'] !== null && $it['amount'] !== '');
    $sum = (int)($it['amount'] ?? 0);
    return 'АРЕНДА | ' . ($it['start'] ?? '') . '–' . ($it['end'] ?? '') . ' | ' .
        number_format($sum, 0, '', ' ') . ' ₽ | ' . ($paid ? 'Внесено' : 'Не внесено');
}

function rental_snap($it){
    $s = [];
    foreach (['kind','date','start','end','spec','amount','pay','paid','cash_at','fin_id','state','reward','created_by','created_at','updated_by','updated_at','comment'] as $k)
        $s[$k] = $it[$k] ?? null;
    $s['kind'] = 'rental';
    return $s;
}
