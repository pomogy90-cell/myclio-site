<?php
header('Content-Type: application/json; charset=utf-8');header('Cache-Control: no-store, private');
function ly_out($r,$code=200){http_response_code($code);echo json_encode($r,JSON_UNESCAPED_UNICODE);exit;}
if(($_SERVER['REQUEST_METHOD']??'')!=='POST')ly_out(['ok'=>false],405);
require_once __DIR__.'/client-lead-identity.php';require_once __DIR__.'/loyalty.php';
try{$identity=klio_lead_identity();}catch(KlioLeadIdentityError $e){ly_out(['ok'=>false,'reason'=>$e->getMessage()],$e->httpStatus);}
if(!$identity)ly_out(['ok'=>true,'authenticated'=>false,'quote'=>null]);
$raw=file_get_contents('php://input');$b=json_decode($raw,true);
if(strlen($raw)>10000||!is_array($b))ly_out(['ok'=>false],400);
try{
    $book=klio_av_book(__DIR__.'/data');
    if(($b['action']??'')==='wallet'){
        $rows=klio_loy_wallet($identity['id']);
        foreach($rows as &$r)$r['status']=klio_loy_effective($book,$identity['id'],$r['campaign'],$r);
        unset($r);ly_out(['ok'=>true,'authenticated'=>true,'coupons'=>$rows]);
    }
    foreach(['direction','service'] as $k)if(!is_string($b[$k]??null)||strlen($b[$k])>500)ly_out(['ok'=>false],422);
    $q=klio_loy_quote($book,$identity['id'],$b['direction'],[$b['service']],$b['date']??'');
    ly_out(['ok'=>true,'authenticated'=>true,'quote'=>klio_loy_display($q)]);
}catch(Throwable $e){ly_out(['ok'=>false,'reason'=>'loyalty_unavailable'],503);}
