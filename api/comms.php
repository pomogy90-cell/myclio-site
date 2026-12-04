<?php
declare(strict_types=1);
define('KLIO_ACCESS', true);
require __DIR__.'/access.php';
require_once __DIR__.'/fcm-push.php';
require_once __DIR__.'/call-state.php';
header('Content-Type: application/json; charset=UTF-8');
header('Cache-Control: no-store');
function reply($value, $status=200) {
    http_response_code($status);
    echo json_encode($value, JSON_UNESCAPED_UNICODE);
    exit;
}
$me=ka_token($_SERVER['HTTP_X_TOKEN'] ?? '');
if (!$me) reply(['error'=>'Требуется вход'],401);
$id=$me['id'];
$contacts=ka_transaction(false,function($state) use ($me) {
    $out=[];
    foreach ($state['users'] as $u) {
        if (!$u['active'] || $u['id']===$me['id']) continue;
        if ($me['role']==='employee' && !in_array($u['role'],['owner','administrator'],true)) continue;
        $out[$u['id']]=['id'=>$u['id'],'name'=>ka_public($u)['name']];
    }
    return $out;
});
try {
    // Keep conversations outside the document root, separate for each site.
    $dir=dirname(__DIR__,2).'/.clio-comms-staging-'.substr(hash('sha256',__DIR__),0,16);
    if (!is_dir($dir) && !mkdir($dir,0700) && !is_dir($dir)) throw new RuntimeException();
    $db=new PDO('sqlite:'.$dir.'/messages.sqlite',null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION]);
    $db->exec('PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, sender TEXT, dest TEXT, kind TEXT, payload TEXT, ts INTEGER); CREATE INDEX IF NOT EXISTS inbox ON events(dest,id); CREATE TABLE IF NOT EXISTS phones(uid TEXT PRIMARY KEY, number TEXT)');
    kc_schema($db);
    if ($_SERVER['REQUEST_METHOD']==='GET') {
        foreach ($db->query('SELECT uid,number FROM phones') as $p)
            if (isset($contacts[$p['uid']])) $contacts[$p['uid']]['phone']=$p['number'];
        $initial=!isset($_GET['after']);
        $sql='SELECT id,sender,dest,kind,payload,ts FROM events WHERE (sender=? OR dest=?) AND (kind="message" OR ts>?) ';
        $sql.=$initial?'ORDER BY id DESC LIMIT 100':'AND id>? ORDER BY id LIMIT 100';
        $params=[$id,$id,time()-75];
        if (!$initial) $params[]=max(0,(int)$_GET['after']);
        $q=$db->prepare($sql); $q->execute($params); $rows=$q->fetchAll(PDO::FETCH_ASSOC);
        $ice=[['urls'=>'stun:stun.l.google.com:19302']];
        if (getenv('KLIO_TURN_URL') && getenv('KLIO_TURN_SECRET')) {
            $user=(time()+3600).':'.$id;
            $ice[]=['urls'=>getenv('KLIO_TURN_URL'),'username'=>$user,'credential'=>base64_encode(hash_hmac('sha1',$user,getenv('KLIO_TURN_SECRET'),true))];
        }
        $active=kc_q($db,"SELECT call_id,state FROM calls_v18 WHERE (caller=? OR callee=?) AND state IN ('ringing','answered') AND expires>?",[$id,$id,time()])->fetchAll(PDO::FETCH_KEY_PAIR);
        reply(['me'=>$id,'contacts'=>array_values($contacts),'events'=>$initial?array_reverse($rows):$rows,'ice'=>$ice,'active_calls'=>(object)$active]);
    }
    if ($_SERVER['REQUEST_METHOD']!=='POST') reply(['error'=>'Метод'],405);
    $raw=file_get_contents('php://input',false,null,0,65537);
    if (strlen($raw)>65536) reply(['error'=>'Слишком большой запрос'],413);
    $b=json_decode($raw,true); $kind=$b['kind']??''; $data=$b['data']??null;
    if ($kind==='phone') {
        if (!is_string($data) || !preg_match('/^\+?[0-9]{7,15}$/D',$data)) reply(['error'=>'Проверьте номер телефона'],400);
        $db->prepare('INSERT OR REPLACE INTO phones VALUES(?,?)')->execute([$id,$data]); reply(['ok'=>true]);
    }
    $dest=$b['to']??''; if (!isset($contacts[$dest])) reply(['error'=>'Контакт недоступен'],403);
    if($kind==='heartbeat'){
        if(!is_array($data)||!is_string($data['call']??null))reply(['error'=>'Некорректный вызов'],400);
        $q=$db->prepare("UPDATE calls_v18 SET expires=? WHERE call_id=? AND state='answered' AND expires>? AND ((caller=? AND callee=?) OR (caller=? AND callee=?))");
        $q->execute([time()+90,$data['call'],time(),$id,$dest,$dest,$id]);
        if(!$q->rowCount())reply(['error'=>'Вызов уже завершён'],409);
        reply(['ok'=>true]);
    }
    if ($kind==='message') {
        if (!is_string($data) || trim($data)==='' || strlen($data)>8000) reply(['error'=>'Проверьте текст'],400);
    } else {
        if (!in_array($kind,['offer','answer','ice','end'],true) || !is_array($data) || !preg_match('/^[0-9a-f-]{36}$/D',$data['call']??'')) reply(['error'=>'Некорректный вызов'],400);
        if (in_array($kind,['offer','answer'],true) && !is_string($data['sdp']??null)) reply(['error'=>'Некорректный SDP'],400);
        if ($kind==='ice' && !is_array($data['candidate']??null)) reply(['error'=>'Некорректный ICE'],400);
        $db->prepare("DELETE FROM events WHERE kind!='message' AND ts<?")->execute([time()-90]);
    }
    $now=time();
    // Stable monotonic cursor even when expired signaling rows are pruned.
    $db->exec('CREATE TABLE IF NOT EXISTS event_counter(n INTEGER NOT NULL)');
    $db->exec('BEGIN IMMEDIATE');
    try {
        if($kind!=='message'){
            $decision=kc_transition($db,$id,$dest,$kind,$data,$now);
            if(isset($decision['error'])){$db->exec('ROLLBACK');reply(['error'=>$decision['error']],$decision['status']);}
            if(isset($decision['replay'])){$db->exec('COMMIT');reply(['ok'=>true,'id'=>$decision['replay'],'replayed'=>true]);}
        }
        $db->exec('INSERT INTO event_counter(n) SELECT COALESCE(MAX(id),0) FROM events HAVING NOT EXISTS (SELECT 1 FROM event_counter)');
        $db->exec('UPDATE event_counter SET n=MAX(n,(SELECT COALESCE(MAX(id),0) FROM events))+1');
        $eventId=(int)$db->query('SELECT n FROM event_counter')->fetchColumn();
        $db->prepare('INSERT INTO events(id,sender,dest,kind,payload,ts) VALUES(?,?,?,?,?,?)')->execute([$eventId,$id,$dest,$kind,json_encode($data),$now]);
        if($kind!=='message')kc_record($db,$id,$dest,$kind,$data,$eventId);
        $db->exec('COMMIT');
    }catch(Throwable $e){$db->exec('ROLLBACK');throw $e;}
    if(in_array($kind,['message','offer','end'],true)){
        $ev=['obj'=>'comms','type'=>['message'=>'message','offer'=>'call_offer','end'=>'call_end'][$kind],
            'oid'=>(string)$eventId,'recipient'=>$dest,'t'=>$now,'call_id'=>$kind==='message'?'':$data['call']];
        register_shutdown_function(function()use($ev){if(fcm_ready()){if(function_exists('fastcgi_finish_request'))@fastcgi_finish_request();fcm_broadcast($ev);}});
    }
    reply(['ok'=>true,'id'=>$eventId]);
} catch(Throwable $e) {reply(['error'=>'Сервис связи недоступен'],503);}
