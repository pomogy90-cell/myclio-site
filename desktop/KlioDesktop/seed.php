<?php
if(PHP_SAPI!=='cli')exit(1);
$site=realpath(getenv('KLIO_LOCAL_ROOT'));if(!$site||!is_dir($site.'/api/data'))exit(2);
$pass=stream_get_contents(STDIN);
if(strlen($pass)<12||strlen($pass)>64)exit(3);
define('KLIO_ACCESS',true);require $site.'/api/access.php';
$dir=$site.'/api/data';if(is_file($dir.'/access-state.json'))exit(0);
function put($path,$value){if(file_exists($path))return;$raw=json_encode($value,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);if(file_put_contents($path,$raw)!==strlen($raw))throw new RuntimeException('Fixture write failed');}
$day=(new DateTimeImmutable('tomorrow',new DateTimeZone('Europe/Moscow')))->format('Y-m-d');
$service='Педикюр (тест)';$master='Тестовый мастер';$cid='a'.str_repeat('0',31);
put($site.'/api/content.json',['prices'=>[['cat'=>'Педикюр','rows'=>[[$service,'3500']]],['cat'=>'Маникюр','rows'=>[['Маникюр (тест)','2500']]]]]);
put($site.'/api/rating.json',['rating'=>'—','count'=>0]);
put($dir.'/manage-meta.json',['v'=>1,'specialists'=>[$master],'master_profiles'=>[['id'=>'local-master','name'=>$master,'active'=>true,'configured'=>true,'services'=>[['dir'=>'Педикюр','name'=>$service],['dir'=>'Маникюр','name'=>'Маникюр (тест)']]]]]);
$lead=['id'=>'klio-local-demo','ts'=>time(),'date'=>date('d.m.Y H:i'),'type'=>'Тестовая запись','name'=>'Тестовый клиент','phone'=>'79000000000','client_id'=>$cid,'page'=>'#page-zapis','source'=>'site','master_id'=>'local-master','fields'=>['Имя'=>'Тестовый клиент','Телефон'=>'+79000000000','Услуга'=>$service,'Направление'=>'Педикюр','Мастер'=>$master,'ID мастера'=>'local-master','Желаемая дата'=>$day,'Желаемое время'=>'10:00'],'booking'=>['service'=>$service,'direction'=>'Педикюр','master_id'=>'local-master','requested_date'=>$day,'requested_time'=>'10:00']];
if(!file_exists($dir.'/leads.jsonl'))file_put_contents($dir.'/leads.jsonl',json_encode($lead,JSON_UNESCAPED_UNICODE)."\n");
$private=dirname($site).'/.klio-client-'.substr(hash('sha256',$site.DIRECTORY_SEPARATOR.'api'),0,16);
if(!is_dir($private))mkdir($private,0700);
$db=new PDO('sqlite:'.$private.'/clients.sqlite',null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION]);
$db->exec('CREATE TABLE IF NOT EXISTS clients(id TEXT PRIMARY KEY,phone TEXT UNIQUE,name TEXT,created INTEGER,consent_at INTEGER,birthday TEXT,reminders INTEGER,password_hash TEXT);CREATE TABLE IF NOT EXISTS client_gift_coupons(campaign TEXT,client_id TEXT,service TEXT,title TEXT,created_at INTEGER,expires TEXT,status TEXT,PRIMARY KEY(campaign,client_id,service));');
$q=$db->prepare('INSERT OR IGNORE INTO clients VALUES(?,?,?,?,?,?,?,?)');$q->execute([$cid,'79000000000','Тестовый клиент',time(),time(),'',0,'test-only']);
$q=$db->prepare('INSERT OR IGNORE INTO client_gift_coupons VALUES(?,?,?,?,?,?,?)');$q->execute(['christmas-2026',$cid,'pedicure','Скидка 20%',time(),(new DateTimeImmutable('+90 days'))->format('Y-m-d'),'active']);
$db=null;ka_bootstrap('local-owner',$pass,'Владелец (локальный тест)');
