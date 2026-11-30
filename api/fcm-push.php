<?php
/* Explicit opt-in; production credentials are never read by this staging module. */
if(!defined('KLIO_ACCESS'))define('KLIO_ACCESS',true);
require_once __DIR__.'/access.php';
require_once __DIR__.'/push-routing.php';
function fcm_config(){
    if(getenv('KLIO_STAGING_PUSH_ENABLED')!=='1')return [];
    $p=__DIR__.'/data/fcm-staging.json';
    try{$c=kp_read($p);}catch(Throwable $e){return [];}
    return !empty($c['project_id'])&&!empty($c['client_email'])&&!empty($c['private_key'])?$c:[];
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
function fcm_broadcast($ev){
    try{
        $c=fcm_config();if(!$c)return false;
        $targets=kp_targets($ev);if(!$targets)return true;
        static $acc=null,$exp=0;
        if(!$acc||$exp<time()){$acc=fcm_access_token($c);$exp=time()+3000;}
        if(!$acc){error_log('CLIO FCM authorization failed');return false;}
        if(!preg_match('/^[a-zA-Z0-9_-]+$/D',$c['project_id']))return false;
        $url='https://fcm.googleapis.com/v1/projects/'.$c['project_id'].'/messages:send';
        $ok=true;
        foreach($targets as $token=>$payload){
            $call=in_array($payload['kind'],['call','call_end'],true);
            [$status,$raw]=fcm_http_post($url,json_encode(['message'=>['token'=>$token,'data'=>$payload,
                'android'=>['priority'=>'HIGH','ttl'=>$call?'55s':'86400s']]],JSON_THROW_ON_ERROR),
                ['Authorization: Bearer '.$acc,'Content-Type: application/json']);
            if($status!==200){$ok=false;error_log('CLIO FCM delivery HTTP '.$status);}
            if($status===404&&strpos($raw,'UNREGISTERED')!==false){
                kp_devices(true,function(&$rows)use($token,$payload){if(($rows[$token]['token_hash']??'')===$payload['binding'])unset($rows[$token]);});
            }
        }
        return $ok;
    }catch(Throwable $e){error_log('CLIO FCM delivery failed');return false;}
}
