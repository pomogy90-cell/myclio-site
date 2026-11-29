<?php
/* CLI-only provisioning of the preview owner. Never copy to production. */
if (PHP_SAPI !== 'cli') { http_response_code(403); exit; }
$root=realpath(__DIR__.'/..');
if (!$root || basename($root)!=='public_html' || basename(dirname($root))!=='myclio_test' || !is_file($root.'/source-revision.txt')) {
    fwrite(STDERR,"Refusing: not myclio_test/public_html staging.\n"); exit(2);
}
define('KLIO_ACCESS',true); require $root.'/api/access.php';
try {
    $password=rtrim((string)fgets(STDIN),"\r\n");
    if(strlen($password)<8 || strlen($password)>72)throw new RuntimeException('Test password must be 8–72 bytes.');
    $hash=password_hash($password,PASSWORD_DEFAULT); unset($password);
    ka_transaction(true,function(&$s)use($hash){
        $owners=array_values(array_filter($s['users'],function($u){return $u['role']==='owner';}));
        if(count($owners)>1 || (!$owners && $s['users']))throw new RuntimeException('Ambiguous owner; manual review required.');
        $id=$owners?$owners[0]['id']:bin2hex(random_bytes(16));
        foreach($s['users'] as $u)if($u['login']==='admin' && $u['id']!==$id)throw new RuntimeException('Login admin already belongs to another user.');
        $u=$owners?$owners[0]:['id'=>$id,'name'=>'Владелец (тест)','role'=>'owner','rev'=>0,'master_id'=>''];
        $u['login']='admin';$u['hash']=$hash;$u['active']=true;$u['rev']++;
        $s['users'][$id]=$u;
        foreach($s['tokens'] as $k=>$t)if($t['uid']===$id)unset($s['tokens'][$k]);
        $s['audit'][]=['t'=>time(),'actor'=>$id,'target'=>$id,'action'=>'staging_owner_setup'];
    });
    echo "Test owner admin configured. Existing owner sessions revoked.\n";
} catch(Throwable $e){fwrite(STDERR,$e->getMessage()."\n");exit(1);}
