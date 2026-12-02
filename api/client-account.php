<?php
declare(strict_types=1);
/* Client identity only. Does not create or modify any salon/staff accounts. */
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store, private');
header('X-Content-Type-Options: nosniff');
date_default_timezone_set('Europe/Moscow');
function ca_out(array $body,int $status=200):never{http_response_code($status);echo json_encode($body,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);exit;}
function ca_fail(string $message,int $status):never{ca_out(['error'=>$message],$status);}
if(($_SERVER['REQUEST_METHOD']??'')!=='POST')ca_fail('Метод недоступен.',405);
if(!str_starts_with(strtolower($_SERVER['CONTENT_TYPE']??''),'application/json'))ca_fail('Неверный формат запроса.',415);
if(in_array($_SERVER['HTTP_SEC_FETCH_SITE']??'same-origin',['cross-site','same-site'],true))ca_fail('Запрос недоступен.',403);
$origin=$_SERVER['HTTP_ORIGIN']??'';
if($origin!==''){
    $host=$_SERVER['HTTP_HOST']??'';
    $scheme=($_SERVER['HTTPS']??'')==='on'?'https':'http';
    if($origin!==$scheme.'://'.$host)ca_fail('Запрос недоступен.',403);
}
$raw=file_get_contents('php://input',false,null,0,8193);
if(strlen($raw)>8192)ca_fail('Запрос слишком большой.',413);
$b=json_decode($raw,true);
if(!is_array($b))ca_fail('Неверный запрос.',400);
function ca_phone($phone):string{
    if(!is_string($phone)||strlen($phone)>24)return '';
    $p=preg_replace('/\D/','',$phone);
    if(strlen($p)===11&&$p[0]==='8')$p='7'.substr($p,1);
    return preg_match('/^79\d{9}$/D',$p)?$p:'';
}
function ca_name($name):string{
    if(!is_string($name))ca_fail('Укажите имя.',422);
    $s=trim($name);
    if(mb_strlen($s)<2||mb_strlen($s)>80||preg_match('/[\x00-\x1f\x7f]/u',$s))ca_fail('Укажите имя от 2 до 80 символов.',422);
    return $s;
}
function ca_dir():string{
    // Dedicated private storage, outside the public_html document root.
    $dir=dirname(__DIR__,2).'/.klio-client-'.substr(hash('sha256',__DIR__),0,16);
    if(!is_dir($dir)&&!mkdir($dir,0700)&&!is_dir($dir))throw new RuntimeException('Storage unavailable');
    return $dir;
}
function ca_db():PDO{
    $path=ca_dir().'/clients.sqlite';
    $d=new PDO('sqlite:'.$path,null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC]);
    chmod($path,0600);
    $d->exec('PRAGMA busy_timeout=5000; PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS clients(id TEXT PRIMARY KEY,phone TEXT UNIQUE NOT NULL,name TEXT NOT NULL DEFAULT "",created INTEGER NOT NULL,consent_at INTEGER);
    CREATE TABLE IF NOT EXISTS challenges(id TEXT PRIMARY KEY,phone TEXT NOT NULL,ip TEXT NOT NULL,code_hash TEXT NOT NULL,created INTEGER NOT NULL,expires INTEGER NOT NULL,tries INTEGER NOT NULL DEFAULT 0,used INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS challenge_phone ON challenges(phone,created);CREATE INDEX IF NOT EXISTS challenge_ip ON challenges(ip,created);
    CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,client_id TEXT NOT NULL REFERENCES clients(id),expires INTEGER NOT NULL);');
    // Non-destructive schema migration for the isolated account database only.
    $cols=array_column($d->query('PRAGMA table_info(clients)')->fetchAll(),'name');
    if(!in_array('birthday',$cols,true)||!in_array('reminders',$cols,true)){
        $d->exec('BEGIN IMMEDIATE');
        try{
            $cols=array_column($d->query('PRAGMA table_info(clients)')->fetchAll(),'name');
            if(!in_array('birthday',$cols,true))$d->exec("ALTER TABLE clients ADD COLUMN birthday TEXT NOT NULL DEFAULT ''");
            if(!in_array('reminders',$cols,true))$d->exec('ALTER TABLE clients ADD COLUMN reminders INTEGER NOT NULL DEFAULT 0');
            $d->exec('COMMIT');
        }catch(Throwable $e){$d->exec('ROLLBACK');throw $e;}
    }
    return $d;
}
function ca_query(PDO $d,string $sql,array $params=[]):PDOStatement{$s=$d->prepare($sql);$s->execute($params);return $s;}
function ca_session(PDO $d):array{
    $t=$_COOKIE['klio_client_session']??'';
    if(!is_string($t)||!preg_match('/^[a-f0-9]{64}$/D',$t))ca_fail('Войдите в личный кабинет.',401);
    $c=ca_query($d,'SELECT c.* FROM clients c JOIN sessions s ON s.client_id=c.id WHERE s.token_hash=? AND s.expires>?',[hash('sha256',$t),time()])->fetch();
    if(!$c)ca_fail('Войдите в личный кабинет.',401);
    return $c;
}
function ca_public(array $c):array{return ['id'=>$c['id'],'phone'=>'+'.$c['phone'],'name'=>$c['name'],'birthday'=>$c['birthday']??'','reminders'=>(bool)($c['reminders']??false)];}
function ca_cookie(string $token,int $expires):void{
    // Production HTTPS only; CLI regression uses the loopback PHP server.
    $secure=!(PHP_SAPI==='cli-server'&&getenv('KLIO_CLIENT_TEST')==='1');
    setcookie('klio_client_session',$token,['expires'=>$expires,'path'=>'/','secure'=>$secure,'httponly'=>true,'samesite'=>'Lax']);
}
function ca_visits(array $c):array{
    // Only expose the client's own customer-facing booking fields, never cash, rewards, staff comments or history.
    $p=__DIR__.'/data/bookings.json';
    if(!is_file($p))return [];
    $data=json_decode((string)file_get_contents($p),true,512,JSON_THROW_ON_ERROR);
    $rows=[];$today=date('Y-m-d H:i');
    foreach($data['items']??[] as $v){
        if(!empty($v['deleted'])||ca_phone($v['phone']??'')!==$c['phone'])continue;
        $day=(string)($v['date']??'');$start=(string)($v['start']??'');
        if(!preg_match('/^\d{4}-\d{2}-\d{2}$/D',$day))continue;
        $state=$v['state']??'';
        $status=in_array($state,['canceled','noshow'],true)?$state:(!empty($v['done'])?'completed':'planned');
        $rows[]=['id'=>(string)$v['id'],'date'=>$day,'start'=>$start,'service'=>(string)($v['service']??$v['dir']??''),'master'=>(string)($v['spec']??''),'status'=>$status,'upcoming'=>$status==='planned'&&$day.' '.$start>=$today];
    }
    usort($rows,fn($a,$b)=>$a['upcoming']!==$b['upcoming']?($a['upcoming']?-1:1):($a['upcoming']?1:-1)*strcmp($a['date'].' '.$a['start'],$b['date'].' '.$b['start']));
    return array_slice($rows,0,200);
}
try{
    $action=$b['action']??'';
    if($action==='request_code'){
        $phone=ca_phone($b['phone']??'');if(!$phone)ca_fail('Укажите российский мобильный номер +7.',422);
        // Provider adapter must be configured by the operator outside the web root.
        // It receives normalized phone and six digits; returns true only on accepted dispatch.
        $adapter=ca_dir().'/sms-provider.php';
        if(!is_file($adapter))ca_fail('Подтверждение по SMS пока не подключено. Личный кабинет находится на тестировании.',503);
        $send=require $adapter;
        if(!is_callable($send))ca_fail('Подтверждение по SMS временно недоступно.',503);
        $d=ca_db();$now=time();$ip=hash('sha256',$_SERVER['REMOTE_ADDR']??'');$id=bin2hex(random_bytes(24));$code=(string)random_int(100000,999999);
        $d->exec('BEGIN IMMEDIATE');
        try{
            ca_query($d,'DELETE FROM challenges WHERE created<?',[$now-86400]);
            $count=(int)ca_query($d,'SELECT COUNT(*) FROM challenges WHERE phone=? AND created>?',[$phone,$now-3600])->fetchColumn();
            $ips=(int)ca_query($d,'SELECT COUNT(*) FROM challenges WHERE ip=? AND created>?',[$ip,$now-3600])->fetchColumn();
            $recent=(int)ca_query($d,'SELECT COUNT(*) FROM challenges WHERE phone=? AND created>?',[$phone,$now-60])->fetchColumn();
            if($count>=5||$ips>=15||$recent){$d->exec('ROLLBACK');ca_fail('Слишком много запросов. Повторите позже.',429);}
            ca_query($d,'UPDATE challenges SET used=1 WHERE phone=? AND used=0',[$phone]);
            ca_query($d,'INSERT INTO challenges(id,phone,ip,code_hash,created,expires) VALUES(?,?,?,?,?,?)',[$id,$phone,$ip,password_hash($code,PASSWORD_DEFAULT),$now,$now+300]);
            $d->exec('COMMIT');
        }catch(Throwable $e){$d->exec('ROLLBACK');throw $e;}
        try{$ok=$send($phone,$code)===true;}catch(Throwable $e){$ok=false;}
        if(!$ok){ca_query($d,'UPDATE challenges SET used=1 WHERE id=?',[$id]);ca_fail('Не удалось отправить код. Повторите позже.',503);}
        ca_out(['challenge'=>$id,'expires_in'=>300]);
    }
    if($action==='verify_code'){
        $id=$b['challenge']??'';$code=$b['code']??'';
        if(!is_string($id)||!preg_match('/^[a-f0-9]{48}$/D',$id)||!is_string($code)||!preg_match('/^\d{6}$/D',$code))ca_fail('Неверный код.',422);
        $d=ca_db();$now=time();$d->exec('BEGIN IMMEDIATE');
        try{
            $r=ca_query($d,'SELECT * FROM challenges WHERE id=?',[$id])->fetch();
            if(!$r||$r['used']||$r['expires']<=$now||$r['tries']>=5){$d->exec('ROLLBACK');ca_fail('Код истёк. Запросите новый.',422);}
            if(!password_verify($code,$r['code_hash'])){ca_query($d,'UPDATE challenges SET tries=tries+1 WHERE id=?',[$id]);$d->exec('COMMIT');ca_fail('Неверный код.',422);}
            ca_query($d,'UPDATE challenges SET used=1 WHERE id=?',[$id]);
            ca_query($d,'INSERT OR IGNORE INTO clients(id,phone,created) VALUES(?,?,?)',[bin2hex(random_bytes(16)),$r['phone'],$now]);
            $c=ca_query($d,'SELECT * FROM clients WHERE phone=?',[$r['phone']])->fetch();
            $t=bin2hex(random_bytes(32));$exp=$now+2592000;
            ca_query($d,'DELETE FROM sessions WHERE expires<=?',[$now]);
            ca_query($d,'INSERT INTO sessions VALUES(?,?,?)',[hash('sha256',$t),$c['id'],$exp]);
            $d->exec('COMMIT');
        }catch(Throwable $e){$d->exec('ROLLBACK');throw $e;}
        ca_cookie($t,$exp);ca_out(['client'=>ca_public($c)]);
    }
    $d=ca_db();$c=ca_session($d);
    if($action==='logout'){ca_query($d,'DELETE FROM sessions WHERE token_hash=?',[hash('sha256',$_COOKIE['klio_client_session'])]);ca_cookie('',time()-3600);ca_out(['ok'=>true]);}
    if($action==='complete_profile'){
        if($c['name']!==''||($b['consent']??false)!==true)ca_fail('Для регистрации необходимо согласие.',422);
        ca_query($d,'UPDATE clients SET name=?,consent_at=? WHERE id=? AND name=""',[ca_name($b['name']??null),time(),$c['id']]);ca_out(['ok'=>true]);
    }
    if($action==='me')ca_out(['client'=>ca_public($c),'visits'=>$c['consent_at']?ca_visits($c):[]]);
    if(!$c['consent_at']||$c['name']==='')ca_fail('Завершите регистрацию.',403);
    if($action==='update_profile'){
        $birthday=$b['birthday']??($c['birthday']??'');$reminders=$b['reminders']??(bool)($c['reminders']??false);
        if(!is_string($birthday)||!is_bool($reminders))ca_fail('Проверьте данные профиля.',422);
        if($birthday!==''){
            $date=DateTimeImmutable::createFromFormat('!Y-m-d',$birthday);
            if(!$date||$date->format('Y-m-d')!==$birthday||$birthday<'1900-01-01'||$birthday>date('Y-m-d'))ca_fail('Проверьте дату рождения.',422);
        }
        ca_query($d,'UPDATE clients SET name=?,birthday=?,reminders=? WHERE id=?',[ca_name($b['name']??null),$birthday,(int)$reminders,$c['id']]);
        ca_out(['ok'=>true,'client'=>ca_public(ca_query($d,'SELECT * FROM clients WHERE id=?',[$c['id']])->fetch())]);
    }
    ca_fail('Действие недоступно.',404);
}catch(Throwable $e){error_log('KLIO client account: internal failure');ca_fail('Сервис временно недоступен.',503);}
