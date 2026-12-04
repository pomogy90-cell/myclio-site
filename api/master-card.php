<?php
define('KLIO_ACCESS',true);
require_once __DIR__.'/access.php';
require_once __DIR__.'/master-catalog.php';
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
function card_reply($status,$data){http_response_code($status);echo json_encode($data,JSON_UNESCAPED_UNICODE);exit;}
function card_fail($status,$message){card_reply($status,['error'=>$message]);}
$id=$_GET['id']??'';
if(!is_string($id)||!preg_match('/^(?:legacy-[0-9a-f]{24}|[0-9a-f]{32})$/D',$id))card_fail(404,'Специалист не найден');
$method=$_SERVER['REQUEST_METHOD'];
if(!in_array($method,['GET','POST'],true))card_fail(405,'Метод не поддерживается');
$user=null;
if($method==='POST'||!empty($_SERVER['HTTP_X_TOKEN']))$user=ka_token($_SERVER['HTTP_X_TOKEN']??'');
$edit=$user&&in_array($user['role'],['owner','administrator'],true);
if($method==='POST'&&!$edit)card_fail(403,'Нужен доступ к управлению');
$profile=klio_find_master(klio_profiles(klio_master_meta()??[]),'',$id);
if(!$profile||(!$edit&&empty($profile['active'])))card_fail(404,'Специалист не найден');
$path=__DIR__.'/data/master-card-'.$id.'.json';
$publicServices=[];
foreach(klio_catalog() as $s)if(klio_has_service($profile,$s['dir'],$s['name']))$publicServices[]=['dir'=>$s['dir'],'name'=>$s['name']];
if($method==='GET')card_reply(200,['name'=>$profile['name'],'id'=>$id,'services'=>$publicServices]+(klio_read_array($path)??['version'=>0]));
function card_text($v,$limit){if(!is_string($v)||mb_strlen($v)>$limit)card_fail(400,'Проверьте длину текста');return trim($v);}
function card_image($v){
 if(!is_string($v)||strlen($v)>3600000||!str_starts_with($v,'data:image/jpeg;base64,'))card_fail(400,'Требуется фотография JPEG');
 $bytes=base64_decode(substr($v,23),true);$info=$bytes?@getimagesizefromstring($bytes):false;
 if(!$info||$info[2]!==IMAGETYPE_JPEG||max($info[0],$info[1])>1800)card_fail(400,'Неверный формат фотографии');
 return $v;
}
$raw=file_get_contents('php://input',false,null,0,16000001);
if(strlen($raw)>16000000)card_fail(413,'Слишком большой объём изображений');
$x=json_decode($raw,true);if(!is_array($x))card_fail(400,'Неверный формат данных');
$out=[];
foreach(['specialty','techniques','status','since'] as $key)$out[$key]=card_text($x[$key]??'',180);
if($out['since']!==''&&(!preg_match('/^\d{4}$/D',$out['since'])||(int)$out['since']<1900||(int)$out['since']>(int)date('Y')))card_fail(400,'Проверьте год начала практики');
$out['portrait']=empty($x['portrait'])?'':card_image($x['portrait']);
foreach(['works','docs'] as $key){
 $out[$key]=[];$rows=$x[$key]??[];if(!is_array($rows)||count($rows)>100)card_fail(400,'Проверьте список материалов');
 foreach($rows as $r)$out[$key][]=['title'=>card_text($r['title']??'',160),'url'=>card_image($r['url']??null)];
}
$lock=fopen($path.'.lock','c');if(!$lock||!flock($lock,LOCK_EX))card_fail(500,'Не удалось сохранить');
$old=klio_read_array($path);$version=$old['version']??0;
if(($x['version']??null)!==$version)card_fail(409,'Карточка уже изменилась. Откройте её заново.');
$out['version']=$version+1;$tmp=tempnam(dirname($path),'card-');
if(!$tmp||file_put_contents($tmp,json_encode($out,JSON_UNESCAPED_UNICODE))===false||!rename($tmp,$path)){if($tmp)@unlink($tmp);card_fail(500,'Ошибка записи');}
card_reply(200,['name'=>$profile['name'],'id'=>$id,'services'=>$publicServices]+$out);
