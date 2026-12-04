<?php
declare(strict_types=1);
/* V4 account contract, same private database and session as the existing CRM bridge.
 * Stage 8 candidate only. Never use the unverified phone to link CRM records. */
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store, private');
header('X-Content-Type-Options: nosniff');
date_default_timezone_set('Europe/Moscow');
function ca_out(array $v,int $code=200):never{http_response_code($code);echo json_encode($v,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);exit;}
function ca_fail(string $msg,int $code):never{ca_out(['error'=>$msg],$code);}
$host=strtolower($_SERVER['HTTP_HOST']??'');
$local=PHP_SAPI==='cli-server'&&getenv('KLIO_CLIENT_TEST')==='1'&&preg_match('/^(127\.0\.0\.1|localhost)(:[0-9]{1,5})?$/D',$host);
$origin=($local?'http':'https').'://'.$host;
if((!$local&&!in_array($host,['klio-test.tw1.ru'],true))||
   in_array($_SERVER['HTTP_SEC_FETCH_SITE']??'same-origin',['cross-site','same-site'],true)||
   ($_SERVER['HTTP_ORIGIN']??'')!==$origin)ca_fail('Недопустимый источник запроса.',403);
if(($_SERVER['REQUEST_METHOD']??'')!=='POST')ca_fail('Метод недоступен.',405);
if(!str_starts_with(strtolower($_SERVER['CONTENT_TYPE']??''),'application/json'))ca_fail('Неверный формат.',415);
$raw=file_get_contents('php://input',false,null,0,8193);
if($raw===false||strlen($raw)>8192)ca_fail('Запрос слишком большой.',413);
$b=json_decode($raw,true);
if(!is_array($b))ca_fail('Неверный запрос.',400);
require_once __DIR__.'/lead-status.php';
require_once __DIR__.'/loyalty.php';
function ca_q(PDO $d,string $sql,array $args=[]):PDOStatement{$s=$d->prepare($sql);$s->execute($args);return $s;}
function ca_db():PDO{
    $dir=dirname(__DIR__,2).'/.klio-client-'.substr(hash('sha256',__DIR__),0,16);
    if(!is_dir($dir)&&!mkdir($dir,0700)&&!is_dir($dir))throw new RuntimeException('Storage unavailable');
    $p=$dir.'/clients.sqlite';
    $d=new PDO('sqlite:'.$p,null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC]);
    chmod($p,0600);
    $d->exec('PRAGMA busy_timeout=5000; PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS clients(id TEXT PRIMARY KEY,phone TEXT UNIQUE NOT NULL,name TEXT NOT NULL DEFAULT "",created INTEGER NOT NULL,consent_at INTEGER);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,client_id TEXT NOT NULL REFERENCES clients(id),expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS auth_attempts(phone TEXT NOT NULL,ip TEXT NOT NULL,kind TEXT NOT NULL,created INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS auth_attempt_phone ON auth_attempts(phone,kind,created);
        CREATE INDEX IF NOT EXISTS auth_attempt_ip ON auth_attempts(ip,kind,created);
        CREATE TABLE IF NOT EXISTS client_gift_seen(campaign TEXT NOT NULL,client_id TEXT NOT NULL REFERENCES clients(id),seen_at INTEGER NOT NULL,PRIMARY KEY(campaign,client_id));
        CREATE TABLE IF NOT EXISTS client_gift_coupons(campaign TEXT NOT NULL,client_id TEXT NOT NULL REFERENCES clients(id),service TEXT NOT NULL,title TEXT NOT NULL,code TEXT NOT NULL UNIQUE,created_at INTEGER NOT NULL,expires TEXT NOT NULL,status TEXT NOT NULL DEFAULT "active",PRIMARY KEY(campaign,client_id,service));');
    $defs=['birthday'=>"TEXT NOT NULL DEFAULT ''",'reminders'=>'INTEGER NOT NULL DEFAULT 0','password_hash'=>'TEXT','login'=>'TEXT COLLATE NOCASE'];
    $cols=array_column($d->query('PRAGMA table_info(clients)')->fetchAll(),'name');
    if(array_diff(array_keys($defs),$cols)){
        $d->exec('BEGIN IMMEDIATE');
        try{
            $cols=array_column($d->query('PRAGMA table_info(clients)')->fetchAll(),'name');
            foreach($defs as $k=>$v)if(!in_array($k,$cols,true))$d->exec("ALTER TABLE clients ADD COLUMN $k $v");
            $d->exec('COMMIT');
        }catch(Throwable $e){$d->exec('ROLLBACK');throw $e;}
    }
    $d->exec('CREATE UNIQUE INDEX IF NOT EXISTS clients_login_unique ON clients(login COLLATE NOCASE)');
    return $d;
}
function ca_phone($v):string{
    if(!is_string($v)||strlen($v)>24)return '';
    $n=preg_replace('/\D/','',$v);
    return preg_match('/^79\d{9}$/D',$n)?$n:'';
}
function ca_login($v):string{
    if(!is_string($v))return '';
    $s=strtolower(trim($v));return preg_match('/^[a-z][a-z0-9_.-]{2,31}$/D',$s)?$s:'';
}
function ca_name($v):string{
    if(!is_string($v))ca_fail('Укажите имя.',422);
    $s=trim($v);if(mb_strlen($s)<2||mb_strlen($s)>80||preg_match('/[\x00-\x1f\x7f]/u',$s))ca_fail('Имя: от 2 до 80 символов.',422);
    return $s;
}
function ca_cookie(string $t,int $exp):void{
    global $local;setcookie('klio_client_session',$t,['expires'=>$exp,'path'=>'/','secure'=>!$local,'httponly'=>true,'samesite'=>'Lax']);
}
function ca_token():string{$t=$_COOKIE['klio_client_session']??'';return is_string($t)&&preg_match('/^[a-f0-9]{64}$/D',$t)?$t:'';}
function ca_session(PDO $d):array{
    $t=ca_token();
    $c=$t?ca_q($d,'SELECT c.* FROM clients c JOIN sessions s ON s.client_id=c.id WHERE s.token_hash=? AND s.expires>? AND c.password_hash IS NOT NULL AND c.consent_at IS NOT NULL AND c.name<>""',[hash('sha256',$t),time()])->fetch():false;
    if(!$c){ca_cookie('',time()-3600);ca_fail('Войдите в личный кабинет.',401);}
    return $c;
}
function ca_public(array $c):array{return ['id'=>$c['id'],'name'=>$c['name'],'phone'=>'+'.$c['phone'],'login'=>$c['login']??'','birthday'=>$c['birthday']??'','reminders'=>(bool)($c['reminders']??false)];}
function ca_history(array $c):array{
    try{
        $dir=__DIR__.'/data';$book=klio_av_book($dir);
        $leads=klio_lead_latest($dir.'/leads.jsonl');$map=klio_lead_statuses($dir,$book);
        $mine=[];$requests=[];$visits=[];$now=date('Y-m-d H:i');
        foreach($leads as $id=>$l){
            if(($l['client_id']??null)!==$c['id'])continue;
            $mine[$id]=true;$s=$map[$id]??[];$f=klio_lead_master_view($l)['fields']??[];
            $state=$s['booking_state']??null;
            if(!$state)$state=match($s['s']??'new'){'cancel'=>'canceled','deleted'=>'deleted','done'=>'processed',default=>'pending_confirmation'};
            $requests[]=['id'=>$id,'service'=>$f['Услуга']??$l['type']??'','master'=>$f['Мастер']??'','date'=>$l['booking']['requested_date']??$f['Желаемая дата']??'','start'=>$l['booking']['requested_time']??$f['Желаемое время']??'','status'=>$state,'booking_id'=>$s['booking_id']??null,'created'=>(int)($l['ts']??0),'loyalty'=>klio_loy_display($l['loyalty']??null)];
        }
        foreach($book['items']??[] as $it){
            $own=$it['client_id']??null;
            if($own!==$c['id']&&($own!==null||!isset($mine[$it['source_lead']??''])))continue;
            if(!empty($it['deleted']))continue;
            $state=klio_lead_booking_state($it);$date=(string)($it['date']??'');$start=(string)($it['start']??'');
            $visits[]=['id'=>$it['id'],'date'=>$date,'start'=>$start,'end'=>$it['end']??'','service'=>$it['service']??'','master'=>klio_master_label($it['spec_id']??'',$it['spec']??''),'status'=>$state,'upcoming'=>$state==='confirmed'&&"$date $start">=$now,'loyalty'=>klio_loy_display($it['loyalty']??null)];
        }
        usort($requests,fn($a,$b)=>$b['created']<=>$a['created']);
        usort($visits,fn($a,$b)=>$a['upcoming']!==$b['upcoming']?($a['upcoming']?-1:1):($a['upcoming']?1:-1)*strcmp($a['date'].' '.$a['start'],$b['date'].' '.$b['start']));
        return ['history_status'=>'available','requests'=>array_slice($requests,0,200),'visits'=>array_slice($visits,0,200)];
    }catch(Throwable $e){error_log('KLIO client history unavailable');return ['history_status'=>'unavailable','requests'=>[],'visits'=>[]];}
}
function ca_snapshot(array $c):array{return ['client'=>ca_public($c)]+ca_history($c);}
function ca_gift_active():bool{return klio_loy_enabled()&&date('Y-m')==='2026-12';}
const CA_CAMPAIGN='christmas-2026';
function ca_gifts(PDO $d,array $c):array{
    $rows=ca_q($d,'SELECT service,title,code,expires,status FROM client_gift_coupons WHERE campaign=? AND client_id=? ORDER BY created_at,service',[CA_CAMPAIGN,$c['id']])->fetchAll();
    $book=klio_av_book(__DIR__.'/data');
    foreach($rows as &$r)$r['status']=klio_loy_effective($book,$c['id'],CA_CAMPAIGN,$r);unset($r);
    $seen=ca_q($d,'SELECT 1 FROM client_gift_seen WHERE campaign=? AND client_id=?',[CA_CAMPAIGN,$c['id']])->fetchColumn();
    return ['active'=>ca_gift_active(),'welcome_pending'=>!$seen,'prizes'=>$rows,'test'=>true,'period'=>'Декабрь 2026','expires'=>'2027-01-31'];
}
try{
    $action=$b['action']??'';$d=ca_db();
    if(in_array($action,['register','login'],true)){
        $login=ca_login($b['login']??'');$phone=$action==='register'?ca_phone($b['phone']??''):'';
        $legacy=$action==='login'&&!$login?ca_phone($b['login']??''):'';
        if($action==='register'&&(!$phone||!$login))ca_fail('Проверьте номер +7 и уникальный логин.',422);
        if($action==='login'&&!$login&&!$legacy)ca_fail('Неверный логин или пароль.',401);
        $pw=$b['password']??null;
        if(!is_string($pw)||strlen($pw)<8||strlen($pw)>72||str_contains($pw,"\0"))ca_fail('Пароль: от 8 символов, до 72 байт.',422);
        if($action==='register'){
            $name=ca_name($b['name']??null);
            if(($b['consent']??false)!==true)ca_fail('Необходимо согласие на обработку данных.',422);
        }
        $key=$phone?:($login?:$legacy);$now=time();$ip=hash('sha256',$_SERVER['REMOTE_ADDR']??'');
        $d->exec('BEGIN IMMEDIATE');
        ca_q($d,'DELETE FROM auth_attempts WHERE created<?',[$now-3600]);
        $pc=(int)ca_q($d,'SELECT COUNT(*) FROM auth_attempts WHERE phone=? AND kind=? AND created>?',[$key,$action,$now-900])->fetchColumn();
        $ic=(int)ca_q($d,'SELECT COUNT(*) FROM auth_attempts WHERE ip=? AND kind=? AND created>?',[$ip,$action,$now-900])->fetchColumn();
        if($pc>=10||$ic>=40){$d->exec('ROLLBACK');ca_fail('Повторите через 15 минут.',429);}
        ca_q($d,'INSERT INTO auth_attempts VALUES(?,?,?,?)',[$key,$ip,$action,$now]);$d->exec('COMMIT');
        $d->exec('BEGIN IMMEDIATE');
        if($action==='register'){
            $id=bin2hex(random_bytes(16));$hash=password_hash($pw,PASSWORD_DEFAULT);
            $s=ca_q($d,'INSERT INTO clients(id,phone,name,created,consent_at,password_hash,login) VALUES(?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',[$id,$phone,$name,$now,$now,$hash,$login]);
            if($s->rowCount()!==1){$d->exec('ROLLBACK');ca_fail('Логин или номер уже зарегистрирован.',409);}
            $c=ca_q($d,'SELECT * FROM clients WHERE id=?',[$id])->fetch();
        }else{
            $c=$login?ca_q($d,'SELECT * FROM clients WHERE login=? COLLATE NOCASE',[$login])->fetch():ca_q($d,'SELECT * FROM clients WHERE phone=? AND login IS NULL',[$legacy])->fetch();
            $valid=password_verify($pw,$c['password_hash']??'$2y$12$ehT/qlnAHqbDl4BeVG.2B.nB.xQSwDbQR0lSh7Ekyl8Z/cx5RV/hu');
            if(!$c||!$valid||!$c['consent_at']||!$c['name']){$d->exec('ROLLBACK');ca_fail('Неверный логин или пароль.',401);}
        }
        $t=bin2hex(random_bytes(32));$exp=$now+2592000;
        ca_q($d,'DELETE FROM sessions WHERE expires<=?',[$now]);
        if($old=ca_token())ca_q($d,'DELETE FROM sessions WHERE token_hash=?',[hash('sha256',$old)]);
        ca_q($d,'INSERT INTO sessions VALUES(?,?,?)',[hash('sha256',$t),$c['id'],$exp]);$d->exec('COMMIT');
        ca_cookie($t,$exp);ca_out(ca_snapshot($c),$action==='register'?201:200);
    }
    if($action==='logout'){
        if($t=ca_token())ca_q($d,'DELETE FROM sessions WHERE token_hash=?',[hash('sha256',$t)]);
        ca_cookie('',time()-3600);ca_out(['ok'=>true]);
    }
    $c=ca_session($d);
    if(in_array($action,['push_register','push_unregister'],true)){
        require_once __DIR__.'/fcm-push.php';
        $binding=hash('sha256',ca_token());
        $u=['id'=>$c['id'],'role'=>'client','token_hash'=>$binding];
        try{
            if($action==='push_register')kp_register($u,$b['fcm']??null);
            else kp_unregister($u,(string)($b['fcm']??''));
        }catch(InvalidArgumentException $e){ca_fail('Недопустимый идентификатор устройства.',400);}
        ca_out(['ok'=>true,'binding'=>$binding,'delivery_enabled'=>fcm_ready()]);
    }
    if($action==='me')ca_out(ca_snapshot($c));
    if($action==='set_login'){
        $login=ca_login($b['login']??'');if(!$login)ca_fail('Логин: 3–32 латинских символа.',422);
        try{$s=ca_q($d,'UPDATE clients SET login=? WHERE id=? AND login IS NULL',[$login,$c['id']]);}
        catch(PDOException $e){if((string)$e->getCode()==='23000')ca_fail('Логин уже занят.',409);throw $e;}
        if($s->rowCount()!==1)ca_fail('Логин уже установлен.',409);
        ca_out(ca_snapshot(ca_q($d,'SELECT * FROM clients WHERE id=?',[$c['id']])->fetch()));
    }
    if($action==='update_profile'){
        $birthday=$b['birthday']??$c['birthday'];$reminders=$b['reminders']??(bool)$c['reminders'];
        if(!is_string($birthday)||!is_bool($reminders))ca_fail('Проверьте профиль.',422);
        if($birthday!==''){$dt=DateTimeImmutable::createFromFormat('!Y-m-d',$birthday);if(!$dt||$dt->format('Y-m-d')!==$birthday||$birthday<'1900-01-01'||$birthday>date('Y-m-d'))ca_fail('Проверьте дату рождения.',422);}
        ca_q($d,'UPDATE clients SET name=?,birthday=?,reminders=? WHERE id=?',[ca_name($b['name']??null),$birthday,(int)$reminders,$c['id']]);
        ca_out(ca_snapshot(ca_q($d,'SELECT * FROM clients WHERE id=?',[$c['id']])->fetch()));
    }
    if($action==='gift_state')ca_out(ca_gifts($d,$c));
    if($action==='gift_seen'){ca_q($d,'INSERT OR IGNORE INTO client_gift_seen VALUES(?,?,?)',[CA_CAMPAIGN,$c['id'],time()]);ca_out(['ok'=>true]);}
    if($action==='gift_draw'){
        if(empty($c['login']))ca_fail('Завершите создание логина.',403);
        $service=$b['service']??'';
        if(!in_array($service,['hair','manicure','pedicure','massage','cosmetology','brows','tan','spa'],true))ca_fail('Выберите направление.',422);
        $args=[CA_CAMPAIGN,$c['id'],$service];$d->exec('BEGIN IMMEDIATE');
        $q='SELECT service,title,code,expires,status FROM client_gift_coupons WHERE campaign=? AND client_id=? AND service=?';
        $old=ca_q($d,$q,$args)->fetch();
        if(!$old){
            if(!ca_gift_active()){$d->exec('ROLLBACK');ca_fail('Тестовая акция не активирована.',409);}
            $n=random_int(1,100);$i=$n<=70?0:($n<=95?1:2);
            $title=$service==='tan'?['3 минуты солярия','5 минут солярия','10 минут солярия'][$i]:['Скидка 10%','Скидка 15%','Скидка 20%'][$i];
            ca_q($d,'INSERT INTO client_gift_coupons(campaign,client_id,service,title,code,created_at,expires) VALUES(?,?,?,?,?,?,?)',[...$args,$title,'XMAS26-'.strtoupper(bin2hex(random_bytes(10))),time(),'2027-01-31']);
        }
        $d->exec('COMMIT');$state=ca_gifts($d,$c);$prize=null;foreach($state['prizes'] as $r)if($r['service']===$service)$prize=$r;
        ca_out(['prize'=>$prize,'state'=>$state]);
    }
    ca_fail('Действие недоступно.',404);
}catch(Throwable $e){
    if(isset($d)){try{$d->exec('ROLLBACK');}catch(Throwable $ignored){}}
    error_log('KLIO stage 8 client account failure: '.get_class($e));ca_fail('Сервис временно недоступен.',503);
}
