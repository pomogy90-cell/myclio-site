<?php
/* КЛИО · приём заявок с сайта и приложения (Beget, PHP)
   POST JSON {type, fields{Имя,Телефон,...}, utm{}, page, ts}
   → сохраняет в api/data/leads.jsonl + письмо администратору
   Ответ: {"status":"accepted","id":"..."} или {"status":"rejected","reason":"..."} */

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: POST, OPTIONS');
header('Access-Control-Allow-Headers: Content-Type');

if (($_SERVER['REQUEST_METHOD'] ?? '') === 'OPTIONS') { http_response_code(204); exit; }

function rej($code, $reason){ http_response_code($code); echo json_encode(['status'=>'rejected','reason'=>$reason], JSON_UNESCAPED_UNICODE); exit; }

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') rej(405, 'method_not_allowed');

$raw = file_get_contents('php://input');
if ($raw === false || strlen($raw) === 0) rej(400, 'empty');
if (strlen($raw) > 20000) rej(413, 'too_big');

$data = json_decode($raw, true);
if (!is_array($data)) rej(400, 'bad_json');

require_once __DIR__.'/lead-contract.php';
$request=klio_booking_request($data);
$fields=$request['fields'];

/* бот-ловушка: отвечаем «успехом», но ничего не сохраняем */
if (!empty($fields['__hp'])) { echo json_encode(['status'=>'accepted','id'=>'x'.bin2hex(random_bytes(4))]); exit; }

/* Bind to the authenticated customer, never to a client-supplied ID or phone.
   If a supplied account session fails validation, do not silently create a guest lead. */
require_once __DIR__.'/client-lead-identity.php';
try {$identity=klio_lead_identity();} catch(KlioLeadIdentityError $e){rej($e->httpStatus,$e->getMessage());}
unset($fields['client_id'],$fields['clientId'],$fields['ID клиента'],$fields['Идентификатор клиента']);
$clientId=$identity['id']??null;
if($identity!==null){
    $fields['Имя']=$identity['name'];
    $fields['Телефон']='+'.$identity['phone'];
}

function fld($f, $k){ return isset($f[$k]) ? trim((string)$f[$k]) : ''; }
$name  = mb_substr(fld($fields, 'Имя'), 0, 80);
$phone = preg_replace('/\D/', '', fld($fields, 'Телефон'));
if (strlen($phone) === 11 && $phone[0] === '8') $phone = '7' . substr($phone, 1);

if (mb_strlen($name) < 2 || !preg_match('/^7\d{10}$/', $phone)) rej(422, 'invalid_name_or_phone');
$fields['Имя']=$name;$fields['Телефон']='+'.$phone;

/* Check the currently published master/service pair before storing a request. */
require_once __DIR__.'/master-catalog.php';
$assignedMasterId='';
$master=fld($fields,'Мастер'); $masterId=fld($fields,'ID мастера'); $dirName=fld($fields,'Направление'); $serviceName=fld($fields,'Услуга');
if ($masterId!=='' || ($master!=='' && $master!=='Любой мастер' && $master!=='Без мастера')) {
    $meta=klio_master_meta();
    $profile=klio_find_master(klio_profiles($meta ?? []),$master,$masterId);
    if (!$profile || empty($profile['active']) || empty($profile['configured']) || $dirName==='' || !klio_has_service($profile,$dirName,$serviceName)) rej(422,'master_service_unavailable');
    $found=false; foreach (klio_catalog() as $c) if ($c['dir']===$dirName && $c['name']===$serviceName) { $found=true; break; }
    if (!$found) rej(422,'master_service_unavailable');
    $fields['Мастер']=$profile['name']; $fields['ID мастера']=$profile['id']; $assignedMasterId=$profile['id'];
}

/* Distinct customer requests are accepted; only high-volume abuse is limited. */
$dir = __DIR__ . '/data';
if (!is_dir($dir)) { @mkdir($dir, 0750, true); }
$log = $dir . '/leads.jsonl';
$now = time();
$ip  = $_SERVER['REMOTE_ADDR'] ?? '';

/* собираем чистую запись */
$id   = 'klio-' . date('ymd') . '-' . bin2hex(random_bytes(12));
$type = mb_substr(trim((string)($data['type'] ?? 'Заявка')), 0, 60);
$clean = [];
foreach ($fields as $k => $v) {
    $k = (string)$k;
    if ($k === '' || $k[0] === '_') continue;
    $v = mb_substr(trim((string)$v), 0, 500);
    if ($v === '') continue; /* пустые поля (например, незаполненные дата/время) не храним */
    $clean[mb_substr($k, 0, 60)] = $v;
}
$utm = [];
if (!empty($data['utm']) && is_array($data['utm'])) {
    foreach ($data['utm'] as $k => $v) {
        $k = preg_replace('/[^a-z_]/', '', (string)$k);
        if (strpos($k, 'utm_') === 0) $utm[$k] = mb_substr(trim((string)$v), 0, 120);
    }
}

$rec = [
    'id' => $id, 'ts' => $now, 'date' => date('d.m.Y H:i'),
    'type' => $type, 'name' => $name, 'phone' => $phone, 'client_id' => $clientId,
    'fields' => $clean, 'utm' => $utm, 'master_id' => $assignedMasterId,
    'page' => $request['page'], 'source'=>$request['source'], 'schema_version'=>1,
    'booking'=>klio_booking_detail($clean,$assignedMasterId),
    'request_id'=>$request['request_id'],
    'request_scope'=>klio_booking_scope($clientId,$phone,$ip),
    'ip' => $ip,
];

require_once __DIR__.'/loyalty.php';
try{$rec['loyalty']=klio_loy_quote(klio_av_book($dir),$clientId,$dirName,[$serviceName],$rec['booking']['requested_date']);}
catch(Throwable $e){$rec['loyalty']=null; $rec['loyalty_unavailable']=true;}
$rec['request_hash']=klio_booking_fingerprint($clean,$rec['booking']);
$stored=klio_booking_store($dir,$log,$rec);
if(isset($stored['error']))rej($stored['status'],$stored['error']);
if($stored['replayed'])klio_booking_accept($stored['id'],true,$stored['loyalty']??null);

/* журнал «История действий» + лента событий для уведомлений (общий с manage.php формат) */
$wd = ''; $wt = '';
foreach ($clean as $k => $v) {
    if ($wd === '' && preg_match('/(Желаемая дата|^Дата$)/u', $k)) $wd = $v;
    if ($wt === '' && preg_match('/Желаемое время/u', $k)) $wt = $v;
}
$evInfo = trim($name . ' · ' . ($clean['Услуга'] ?? $type) . ($wd !== '' ? ' · ' . $wd : '') . ($wt !== '' ? ' ' . $wt : ''));
$ev = [
    't' => $now, 'user' => $request['source']==='app'?'Приложение клиента':'Сайт', 'src' => $request['source'],
    'type' => 'lead_new', 'obj' => 'lead', 'oid' => $id,
    'title' => 'Новая заявка', 'info' => $evInfo,
    'client' => $name, 'phone' => $phone, 'service' => (string)($clean['Услуга'] ?? ''), 'spec_id' => $assignedMasterId,
    'snap' => ['id'=>$id, 'client_id'=>$clientId, 'master_id'=>$assignedMasterId, 'ts'=>$now, 'date'=>$rec['date'], 'name'=>$name, 'phone'=>$phone, 'type'=>$type, 'fields'=>$clean, 'wdate'=>$wd, 'wtime'=>$wt],
];
require_once __DIR__.'/event-log.php';
try {$ev=klio_event_append($dir,$ev);} catch(Throwable $e) {error_log('CLIO: lead saved, event append failed');}

/* пуш команде о новой заявке (после ответа клиенту, если возможно) */
require_once __DIR__ . '/fcm-push.php';
$PUSH_EV = $ev;
register_shutdown_function(function() use ($PUSH_EV){
    if (!fcm_ready()) return;
    if (function_exists('fastcgi_finish_request')) { @fastcgi_finish_request(); }
    fcm_broadcast($PUSH_EV);
});

/* письмо администратору (сбой письма заявку не отменяет — она уже сохранена) */
$to   = 'mycliomy@gmail.com';
$subj = '=?UTF-8?B?' . base64_encode("Заявка КЛИО · $type · $name") . '?=';
$body = "Новая заявка с сайта myclio.ru\n\nID: $id\nТип: $type\nВремя: " . date('d.m.Y H:i') . "\n\n";
foreach ($clean as $k => $v) $body .= "$k: $v\n";
if ($utm) { $body .= "\nИсточник (UTM):\n"; foreach ($utm as $k => $v) $body .= "$k: $v\n"; }
$body .= "\n—\nВсе заявки хранятся на хостинге: api/data/leads.jsonl\n";
$headers = "From: сайт КЛИО <noreply@myclio.ru>\r\nContent-Type: text/plain; charset=utf-8\r\n";
/* Mail disabled on staging. */

klio_booking_accept($id,false,$rec['loyalty']);
