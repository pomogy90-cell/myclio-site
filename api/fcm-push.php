<?php
/* Explicit opt-in; production credentials are never read by this staging module. */
if(!defined('KLIO_ACCESS'))define('KLIO_ACCESS',true);
require_once __DIR__.'/access.php';
require_once __DIR__.'/push-routing.php';
function fcm_config(){
    if(PHP_SAPI!=='cli'&&!in_array(strtolower($_SERVER['HTTP_HOST']??''),['klio-test.tw1.ru'],true))return [];
    $root=realpath(dirname(__DIR__));if(!$root)return [];
    $enabled=getenv('KLIO_STAGING_PUSH_ENABLED');
    $expected=getenv('KLIO_STAGING_FIREBASE_PROJECT_ID')?:'';
    $path=getenv('KLIO_STAGING_FCM_FILE')?:'';
    // Shared-host fallback: explicit private marker, only the named staging tree.
    // An explicit environment setting (including 0) always takes precedence.
    if($enabled===false&&basename($root)==='public_html'&&basename(dirname($root))==='myclio_test'){
        $dir=dirname($root).'/firebase_private';
        $marker=$dir.'/enable-fcm';
        if(realpath($dir)===$dir&&realpath($marker)===$marker&&is_file($marker)&&is_readable($marker)&&((fileperms($marker)&0077)===0)&&trim((string)file_get_contents($marker))==='1'){
            $enabled='1';$expected='klio-test-f6099';$path=$dir.'/service-account.json';
        }
    }
    if($enabled!=='1'||!preg_match('/^[a-z][a-z0-9-]{4,28}[a-z0-9]$/D',$expected))return [];
    $p=$path?realpath($path):false;
    if(!$root||!$p||!is_file($p)||$p===$root||str_starts_with($p,$root.DIRECTORY_SEPARATOR))return [];
    $perms=fileperms($p);if($perms===false||($perms&0077)!==0)return [];
    try{$c=kp_read($p);}catch(Throwable $e){return [];}
    if(($c['type']??'')!=='service_account'||($c['project_id']??'')!==$expected||!is_string($c['client_email']??null)||!str_ends_with($c['client_email'],'@'.$expected.'.iam.gserviceaccount.com')||!is_string($c['private_key']??null)||!function_exists('openssl_pkey_get_private'))return [];
    return @openssl_pkey_get_private($c['private_key'])?$c:[];
}
function fcm_ready(){return (bool)fcm_config();}
function fcm_http_post($url,$body,$headers){
    if(!function_exists('curl_init'))return [0,''];
    $h=curl_init($url);
    curl_setopt_array($h,[CURLOPT_RETURNTRANSFER=>true,CURLOPT_POST=>true,CURLOPT_POSTFIELDS=>$body,
        CURLOPT_HTTPHEADER=>$headers,CURLOPT_TIMEOUT=>8,CURLOPT_CONNECTTIMEOUT=>4,CURLOPT_FOLLOWLOCATION=>false]);
    $r=curl_exec($h);$code=(int)curl_getinfo($h,CURLINFO_HTTP_CODE);curl_close($h);
    return [$code,is_string($r)?$r:''];
}
function fcm_access_token($c){
    $now=time();$b64=function($s){return rtrim(strtr(base64_encode($s),'+/','-_'),'=');};
    $jwt=$b64(json_encode(['alg'=>'RS256','typ'=>'JWT'])).'.'.$b64(json_encode([
        'iss'=>$c['client_email'],'scope'=>'https://www.googleapis.com/auth/firebase.messaging',
        'aud'=>'https://oauth2.googleapis.com/token','iat'=>$now,'exp'=>$now+3600]));
    $key=openssl_pkey_get_private($c['private_key']);$sig='';
    if(!$key||!openssl_sign($jwt,$sig,$key,OPENSSL_ALGO_SHA256))return null;
    [$code,$raw]=fcm_http_post('https://oauth2.googleapis.com/token',http_build_query([
        'grant_type'=>'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion'=>$jwt.'.'.$b64($sig)]),
        ['Content-Type: application/x-www-form-urlencoded']);
    return $code===200?(json_decode($raw,true)['access_token']??null):null;
}
require_once __DIR__.'/push-outbox.php';
function fcm_envelope(string $token,array $payload,int $now):array{
    $ttl=max(0,min(in_array($payload['kind'],['call','call_end'],true)?55:86400,(int)$payload['expires']-$now));
    return ['message'=>['token'=>$token,'data'=>$payload,'android'=>['priority'=>'HIGH','ttl'=>$ttl.'s']]];
}
function fcm_deliver_due(int $limit=12):array{
    $c=fcm_config();if(!$c)return ['configured'=>false,'accepted'=>0,'retry'=>0,'failed'=>0,'expired'=>0];
    if(!preg_match('/^[a-zA-Z0-9_-]+$/D',$c['project_id']))throw new RuntimeException('Invalid project');
    $acc=null;$url='https://fcm.googleapis.com/v1/projects/'.$c['project_id'].'/messages:send';
    return kp_outbox_drain(kp_outbox_db(),function($token,$payload,$now)use($c,$url,&$acc){
        if(!$acc)$acc=fcm_access_token($c);
        if(!$acc)return [503,''];
        [$status,$raw]=fcm_http_post($url,json_encode(fcm_envelope($token,$payload,$now),JSON_THROW_ON_ERROR),['Authorization: Bearer '.$acc,'Content-Type: application/json']);
        if($status===401)$acc=null;
        return [$status,$raw];
    },time(),$limit)+['configured'=>true];
}
function fcm_broadcast($ev){
    try{
        if(!fcm_config())return false;
        kp_outbox_enqueue(kp_outbox_db(),$ev,time());
        $stats=fcm_deliver_due(8);
        return $stats['retry']===0&&$stats['failed']===0;
    }catch(Throwable $e){error_log('CLIO FCM dispatch unavailable');return false;}
}
