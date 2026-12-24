<?php
/* Контрольные испытания аренды кабинета (ТЗ §7). Запуск: php tests/cabinet-rental-test.php */
$root = dirname(__DIR__);
$api = $root . '/api';
$data = $api . '/data';
$fail = 0; $pass = 0;
function check($name, $ok, $detail = ''){
    global $fail, $pass;
    if ($ok) { $pass++; echo "[PASS] $name\n"; }
    else { $fail++; echo "[FAIL] $name" . ($detail !== '' ? " — $detail" : '') . "\n"; }
}

require_once $api . '/rental-lib.php';

/* --- unit: пересечения и длительность услуги --- */
$items = [
    ['id'=>'b1','kind'=>'rental','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','spec'=>'Анна'],
    ['id'=>'b2','date'=>'2026-12-24','start'=>'15:00','end'=>'16:00','spec'=>'Анна','service'=>'Стрижка'],
    ['id'=>'b3','kind'=>'rental','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','spec'=>'Ольга','state'=>'canceled'],
];
check('overlap rental vs booking window', (bool)rental_overlap_find($items, '2026-12-24', '13:00', '13:30', 'Анна'));
check('no overlap other specialist', rental_overlap_find($items, '2026-12-24', '12:00', '14:00', 'Мария') === null);
check('canceled rental ignored', rental_overlap_find($items, '2026-12-24', '12:30', '13:00', 'Ольга') === null);
check('service duration covers rental', (bool)rental_lead_conflict($items, ['Мастер'=>'Анна','Желаемая дата'=>'2026-12-24','Желаемое время'=>'11:30','Длительность'=>'60']));
check('any master is not blocked by one rental', rental_lead_conflict($items, ['Мастер'=>'Любой мастер','Желаемая дата'=>'2026-12-24','Желаемое время'=>'12:30']) === null);
check('end after start helper', rental_parse_time('9:05') === '09:05');

/* --- HTTP stand --- */
if (!is_dir($data)) mkdir($data, 0750, true);
foreach (glob($data . '/*') ?: [] as $f) if (is_file($f)) @unlink($f);
file_put_contents($data . '/admin.json', json_encode(['password_hash'=>password_hash('test-pass-12', PASSWORD_DEFAULT)]));
file_put_contents($data . '/manage-meta.json', json_encode(['specialists'=>['Анна','Ольга','Мария'], 'v'=>1]));
file_put_commands_safe($data);

function file_put_commands_safe($data){
    file_put_contents($data . '/bookings.json', json_encode(['version'=>0,'seq'=>0,'items'=>[]], JSON_UNESCAPED_UNICODE));
    file_put_contents($data . '/manage-cash.json', json_encode(['opening'=>1000,'opening_set'=>true,'opening_at'=>time()-10,'opening_by'=>'test','payouts'=>[],'deposits'=>[]], JSON_UNESCAPED_UNICODE));
}

$port = 18080 + random_int(0, 200);
$cmd = 'php -S 127.0.0.1:' . $port . ' -t ' . escapeshellarg($root);
$proc = proc_open($cmd, [1=>['file','/tmp/klio-rental-php.log','w'], 2=>['file','/tmp/klio-rental-php.log','a']], $pipes);
usleep(250000);

function req($port, $path, $body = null, $token = ''){
    $headers = "Content-Type: application/json\r\n";
    if ($token !== '') $headers .= "X-Token: $token\r\n";
    $opts = ['http'=>['method'=>$body === null ? 'GET' : 'POST', 'header'=>$headers, 'ignore_errors'=>true, 'timeout'=>8]];
    if ($body !== null) $opts['http']['content'] = json_encode($body, JSON_UNESCAPED_UNICODE);
    $raw = @file_get_contents('http://127.0.0.1:' . $port . $path, false, stream_context_create($opts));
    $j = json_decode((string)$raw, true);
    return is_array($j) ? $j : ['_raw'=>$raw];
}

$login = req($port, '/api/manage.php', ['action'=>'login','code'=>'test-pass-12','name'=>'Админ','src'=>'panel']);
check('login', !empty($login['ok']) && !empty($login['token']), json_encode($login, JSON_UNESCAPED_UNICODE));
$tok = $login['token'] ?? '';

$unpaid = req($port, '/api/manage.php', [
    'action'=>'save_rental','spec'=>'Анна','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','amount'=>1500,'paid'=>0
], $tok);
check('unpaid rental saved', !empty($unpaid['ok']) && ($unpaid['item']['kind'] ?? '') === 'rental', json_encode($unpaid, JSON_UNESCAPED_UNICODE));
check('unpaid has no cash inflow', (int)($unpaid['cash']['in_full'] ?? -1) === 0, json_encode($unpaid['cash'] ?? [], JSON_UNESCAPED_UNICODE));
check('unpaid stored as debt amount', (int)($unpaid['item']['amount'] ?? 0) === 1500 && empty($unpaid['item']['paid']));
check('no fake client', ($unpaid['item']['client'] ?? 'x') === '');
check('zero reward', (int)($unpaid['item']['reward'] ?? -1) === 0);
$rid = $unpaid['item']['id'] ?? '';

$again = req($port, '/api/manage.php', [
    'action'=>'save_rental','id'=>$rid,'spec'=>'Анна','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','amount'=>1500,'paid'=>0
], $tok);
check('idempotent unpaid re-save', !empty($again['ok']) && (int)($again['cash']['in_full'] ?? -1) === 0);

$cashPay = req($port, '/api/manage.php', [
    'action'=>'save_rental','id'=>$rid,'spec'=>'Анна','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','amount'=>1500,'paid'=>1,'pay'=>'cash'
], $tok);
check('cash payment creates inflow', !empty($cashPay['ok']) && (int)($cashPay['cash']['in_full'] ?? 0) === 1500, json_encode($cashPay['cash'] ?? [], JSON_UNESCAPED_UNICODE));
$cashPay2 = req($port, '/api/manage.php', [
    'action'=>'save_rental','id'=>$rid,'spec'=>'Анна','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','amount'=>1500,'paid'=>1,'pay'=>'cash'
], $tok);
check('cash re-save no duplicate', (int)($cashPay2['cash']['in_full'] ?? 0) === 1500, json_encode($cashPay2['cash'] ?? [], JSON_UNESCAPED_UNICODE));
$balAfterCash = (int)($cashPay2['cash']['balance'] ?? 0);

$sbp = req($port, '/api/manage.php', [
    'action'=>'save_rental','id'=>$rid,'spec'=>'Анна','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','amount'=>1500,'paid'=>1,'pay'=>'sbp'
], $tok);
check('sbp does not increase cash receipts', (int)($sbp['cash']['in_full'] ?? -1) === 0, json_encode($sbp['cash'] ?? [], JSON_UNESCAPED_UNICODE));

$amountCh = req($port, '/api/manage.php', [
    'action'=>'save_rental','id'=>$rid,'spec'=>'Анна','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','amount'=>1800,'paid'=>1,'pay'=>'cash'
], $tok);
check('amount change updates cash once', (int)($amountCh['cash']['in_full'] ?? 0) === 1800);

$uncheck = req($port, '/api/manage.php', [
    'action'=>'save_rental','id'=>$rid,'spec'=>'Анна','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','amount'=>1800,'paid'=>0
], $tok);
check('uncheck payment removes cash inflow', (int)($uncheck['cash']['in_full'] ?? -1) === 0);

$book = req($port, '/api/manage.php', [
    'action'=>'save','date'=>'2026-12-24','start'=>'13:00','end'=>'13:30','client'=>'Ирина','phone'=>'','dir'=>'Маникюр',
    'service'=>'Маникюр','spec'=>'Анна','comment'=>'','done'=>0
], $tok);
check('cannot book over rental', empty($book['ok']), json_encode($book, JSON_UNESCAPED_UNICODE));

$book2 = req($port, '/api/manage.php', [
    'action'=>'save','date'=>'2026-12-24','start'=>'13:00','end'=>'13:30','client'=>'Ирина','phone'=>'','dir'=>'Маникюр',
    'service'=>'Маникюр','spec'=>'Ольга','comment'=>'','done'=>0
], $tok);
check('other specialist still bookable', !empty($book2['ok']), json_encode($book2, JSON_UNESCAPED_UNICODE));

$badEnd = req($port, '/api/manage.php', [
    'action'=>'save_rental','spec'=>'Мария','date'=>'2026-12-24','start'=>'16:00','end'=>'15:00','amount'=>100,'paid'=>0
], $tok);
check('end must be after start', empty($badEnd['ok']));
$neg = req($port, '/api/manage.php', [
    'action'=>'save_rental','spec'=>'Мария','date'=>'2026-12-24','start'=>'16:00','end'=>'17:00','amount'=>-5,'paid'=>0
], $tok);
check('cost cannot be negative', empty($neg['ok']));

$slots = req($port, '/api/manage.php?action=slots&spec=' . rawurlencode('Анна') . '&date=2026-12-24&dur=60', null, $tok);
$slotList = $slots['slots'] ?? [];
check('slots hide rental interval', !in_array('12:00', $slotList, true) && !in_array('13:00', $slotList, true), json_encode($slotList));
check('slots keep free time', in_array('14:00', $slotList, true), json_encode($slotList));

$leadPayload = json_encode(['type'=>'Запись','page'=>'app','fields'=>[
    'Имя'=>'Клиент Тест','Телефон'=>'+7 999 111-22-33','Мастер'=>'Анна',
    'Желаемая дата'=>'2026-12-24','Желаемое время'=>'12:30','Длительность'=>'60'
]], JSON_UNESCAPED_UNICODE);
$leadRaw = @file_get_contents('http://127.0.0.1:' . $port . '/api/lead.php', false, stream_context_create(['http'=>[
    'method'=>'POST','header'=>"Content-Type: application/json\r\n",'content'=>$leadPayload,'ignore_errors'=>true
]]));
$leadJ = json_decode((string)$leadRaw, true);
check('client cannot book overlapping rental', ($leadJ['reason'] ?? '') === 'slot_rented' || (($leadJ['status'] ?? '') === 'rejected'), (string)$leadRaw);

$leadOkPayload = json_encode(['type'=>'Запись','page'=>'app','fields'=>[
    'Имя'=>'Клиент Тест','Телефон'=>'+7 999 111-22-34','Мастер'=>'Мария',
    'Желаемая дата'=>'2026-12-24','Желаемое время'=>'12:30','Длительность'=>'60'
]], JSON_UNESCAPED_UNICODE);
$leadOkRaw = @file_get_contents('http://127.0.0.1:' . $port . '/api/lead.php', false, stream_context_create(['http'=>[
    'method'=>'POST','header'=>"Content-Type: application/json\r\n",'content'=>$leadOkPayload,'ignore_errors'=>true
]]));
$leadOkJ = json_decode((string)$leadOkRaw, true);
check('other specialist available for client lead', ($leadOkJ['status'] ?? '') === 'accepted', (string)$leadOkRaw);

/* race: rental vs booking same slot */
$raceDate = '2026-12-25';
$race = function($body, $outFile) use ($port, $tok) {
    $payload = escapeshellarg(json_encode($body, JSON_UNESCAPED_UNICODE));
    $cmd = 'curl -sS -X POST -H ' . escapeshellarg('Content-Type: application/json') .
        ' -H ' . escapeshellarg('X-Token: ' . $tok) .
        ' --data ' . $payload . ' ' . escapeshellarg('http://127.0.0.1:' . $port . '/api/manage.php') .
        ' > ' . escapeshellarg($outFile) . ' &';
    exec($cmd);
};
@unlink('/tmp/klio-race-1.json'); @unlink('/tmp/klio-race-2.json');
$race(['action'=>'save_rental','spec'=>'Мария','date'=>$raceDate,'start'=>'11:00','end'=>'12:00','amount'=>900,'paid'=>0], '/tmp/klio-race-1.json');
$race(['action'=>'save','date'=>$raceDate,'start'=>'11:00','end'=>'12:00','client'=>'Гонка','phone'=>'','dir'=>'Маникюр','service'=>'Маникюр','spec'=>'Мария','comment'=>'','done'=>0], '/tmp/klio-race-2.json');
for ($i = 0; $i < 40 && (!is_file('/tmp/klio-race-1.json') || !is_file('/tmp/klio-race-2.json') || filesize('/tmp/klio-race-1.json') < 2 || filesize('/tmp/klio-race-2.json') < 2); $i++) usleep(50000);
$r1 = json_decode((string)@file_get_contents('/tmp/klio-race-1.json'), true);
$r2 = json_decode((string)@file_get_contents('/tmp/klio-race-2.json'), true);
$okCount = (!empty($r1['ok']) ? 1 : 0) + (!empty($r2['ok']) ? 1 : 0);
check('concurrent rental and booking do not both succeed', $okCount === 1, json_encode([$r1,$r2], JSON_UNESCAPED_UNICODE));

/* restore cash payment then cancel */
$paidAgain = req($port, '/api/manage.php', [
    'action'=>'save_rental','id'=>$rid,'spec'=>'Анна','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','amount'=>1800,'paid'=>1,'pay'=>'cash'
], $tok);
check('cash restored before cancel', (int)($paidAgain['cash']['in_full'] ?? 0) === 1800);
$cancel = req($port, '/api/manage.php', [
    'action'=>'save_rental','id'=>$rid,'spec'=>'Анна','date'=>'2026-12-24','start'=>'12:00','end'=>'14:00','amount'=>1800,'paid'=>1,'pay'=>'cash','state'=>'canceled'
], $tok);
check('cancel frees cash inflow', !empty($cancel['ok']) && (int)($cancel['cash']['in_full'] ?? -1) === 0, json_encode($cancel['cash'] ?? [], JSON_UNESCAPED_UNICODE));
$slots2 = req($port, '/api/manage.php?action=slots&spec=' . rawurlencode('Анна') . '&date=2026-12-24&dur=60', null, $tok);
check('cancel frees time', in_array('12:00', $slots2['slots'] ?? [], true));

$hist = req($port, '/api/manage.php?action=history&oid=' . urlencode($rid), null, $tok);
check('history preserved', !empty($hist['rows']), json_encode($hist, JSON_UNESCAPED_UNICODE));

$noauth = req($port, '/api/manage.php', ['action'=>'save_rental','spec'=>'Анна','date'=>'2026-12-26','start'=>'10:00','end'=>'11:00','amount'=>1,'paid'=>0]);
check('unauthenticated rental rejected', empty($noauth['ok']));

/* regression: ordinary booking save still works */
$okBook = req($port, '/api/manage.php', [
    'action'=>'save','date'=>'2026-12-26','start'=>'10:00','end'=>'11:00','client'=>'Павел','phone'=>'','dir'=>'Маникюр',
    'service'=>'Маникюр','spec'=>'Ольга','comment'=>'','done'=>0,'amount'=>2000,'pay'=>'cash','reward'=>500
], $tok);
check('ordinary booking still saves', !empty($okBook['ok']), json_encode($okBook, JSON_UNESCAPED_UNICODE));
$state = req($port, '/api/manage.php?action=state&since=0', null, $tok);
check('cash register still present', isset($state['cash']['balance']));

proc_terminate($proc);
proc_close($proc);

echo "\n$pass passed, $fail failed\n";
exit($fail ? 1 : 0);
