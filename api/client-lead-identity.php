<?php
declare(strict_types=1);
/* Read-only bridge to the V4/V4.1 customer account store.
   Never identifies a customer by a supplied phone number or client_id. */
final class KlioLeadIdentityError extends RuntimeException {
    public int $httpStatus;
    public function __construct(int $status,string $reason){parent::__construct($reason);$this->httpStatus=$status;}
}
function klio_lead_identity(): ?array {
    // No account cookie: the existing guest booking flow is unchanged.
    if(!array_key_exists('klio_client_session',$_COOKIE))return null;
    $token=$_COOKIE['klio_client_session'];
    if(!is_string($token)||!preg_match('/^[a-f0-9]{64}$/D',$token))
        throw new KlioLeadIdentityError(401,'client_session_invalid');
    $host=strtolower($_SERVER['HTTP_HOST']??'');
    $local=PHP_SAPI==='cli-server'&&getenv('KLIO_CLIENT_TEST')==='1'&&preg_match('/^(127\.0\.0\.1|localhost)(:[0-9]{1,5})?$/D',$host);
    // Same origin only. The V4 account API is limited to the same two test domains.
    if((!$local&&!in_array($host,['ca904736.tw1.ru','test.ca904736.tw1.ru'],true))||
       ($_SERVER['HTTP_ORIGIN']??'')!==($local?'http':'https').'://'.$host||
       in_array($_SERVER['HTTP_SEC_FETCH_SITE']??'same-origin',['cross-site','same-site'],true))
        throw new KlioLeadIdentityError(403,'client_session_origin');
    try{
        // Exactly the private V4 account path. No creation, migration or write.
        $p=dirname(__DIR__,2).'/.klio-client-'.substr(hash('sha256',__DIR__),0,16).'/clients.sqlite';
        if(!is_file($p)||!is_readable($p))throw new RuntimeException('Account store unavailable');
        $db=new PDO('sqlite:'.$p,null,null,[
            PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC,
            PDO::SQLITE_ATTR_OPEN_FLAGS=>PDO::SQLITE_OPEN_READONLY
        ]);
        $db->exec('PRAGMA busy_timeout=3000; PRAGMA query_only=ON;');
        $q=$db->prepare('SELECT c.id,c.name,c.phone FROM clients c JOIN sessions s ON s.client_id=c.id WHERE s.token_hash=? AND s.expires>? AND c.password_hash IS NOT NULL AND c.consent_at IS NOT NULL AND c.name<>""');
        $q->execute([hash('sha256',$token),time()]);
        $row=$q->fetch();
    }catch(Throwable $e){
        error_log('KLIO lead identity: account store unavailable');
        throw new KlioLeadIdentityError(503,'client_identity_unavailable');
    }
    if(!$row||!preg_match('/^[a-f0-9]{32}$/D',(string)$row['id'])||
       !preg_match('/^7\d{10}$/D',(string)$row['phone']))
        throw new KlioLeadIdentityError(401,'client_session_invalid');
    return ['id'=>(string)$row['id'],'name'=>(string)$row['name'],'phone'=>(string)$row['phone']];
}
