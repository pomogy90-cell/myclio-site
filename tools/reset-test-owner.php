<?php
if (PHP_SAPI !== 'cli') { http_response_code(404); exit(1); }
$root=realpath(getcwd());
if (!$root || basename($root)!=='public_html' || basename(dirname($root))!=='myclio_test' || !is_file($root.'/api/data/access-state.json')) { fwrite(STDERR,"Not an initialized staging site.\n"); exit(2); }
define('KLIO_ACCESS',true);
require $root.'/api/access.php';
try {
    $p=rtrim((string)fgets(STDIN),"\r\n");
    if (strlen($p)<8 || strlen($p)>72) throw new RuntimeException('Invalid test password length');
    $hash=password_hash($p,PASSWORD_DEFAULT);
    ka_transaction(true,function(&$s)use($hash){
        $ids=[];
        foreach($s['users'] as $id=>$u) if($u['login']==='admin' && $u['role']==='owner' && !empty($u['active'])) $ids[]=$id;
        if(count($ids)!==1) throw new RuntimeException('Active owner admin not unique');
        $id=$ids[0];
        $s['users'][$id]['hash']=$hash;
        $s['users'][$id]['rev']++;
        foreach($s['tokens'] as $k=>$t) if($t['uid']===$id) unset($s['tokens'][$k]);
        $s['audit'][]=['t'=>time(),'actor'=>$id,'target'=>$id,'action'=>'staging_owner_password_reset'];
    });
    $u=ka_auth('admin',$p);
    if(!$u || $u['role']!=='owner') throw new RuntimeException('Owner verification failed');
    echo "OWNER PASSWORD UPDATED OK\n";
} catch(Throwable $e) { fwrite(STDERR,$e->getMessage()."\n"); exit(1); }
