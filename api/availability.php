<?php
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
header('Access-Control-Allow-Origin: *');
header('Access-Control-Allow-Methods: GET, OPTIONS');
if(($_SERVER['REQUEST_METHOD']??'')==='OPTIONS'){http_response_code(204);exit;}
if(($_SERVER['REQUEST_METHOD']??'')!=='GET'){http_response_code(405);echo '{"ok":false}';exit;}
require_once __DIR__.'/booking-availability.php';
$args=[];foreach(['master_id','direction','service','date','time'] as $key){
    $v=$_GET[$key]??null;
    if(!is_string($v)||$v===''||strlen($v)>500){http_response_code(422);echo '{"ok":false,"reason":"invalid_parameters"}';exit;}
    $args[]=$v;
}
$dir=__DIR__.'/data';$lock=null;
try{
    $lock=klio_av_lock($dir,LOCK_SH);
    $r=klio_av_public($dir,klio_av_book($dir),...$args);
    echo json_encode(['ok'=>true,'reserved'=>false]+$r,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
}catch(Throwable $e){http_response_code(503);echo '{"ok":false,"reason":"calendar_unavailable"}';}
finally{if(is_resource($lock))klio_av_unlock($lock);}
