<?php
if(PHP_SAPI!=='cli'){http_response_code(403);exit;}
$base=sys_get_temp_dir().'/klio-access-'.bin2hex(random_bytes(6));
mkdir($base);mkdir($base.'/data');copy(__DIR__.'/../api/access.php',$base.'/access.php');
define('KLIO_ACCESS',true);require $base.'/access.php';
$n=0;$bad=0;
function ck($name,$actual,$expected){global $n,$bad;$n++;if($actual===$expected){echo "PASS $name\n";}else{$bad++;echo "FAIL $name: ".json_encode($actual)."\n";}}
function rejects($name,$fn){try{$fn();ck($name,false,true);}catch(InvalidArgumentException $e){ck($name,true,true);}}
try{
 $o=ka_bootstrap('owner','TestPassword!123','Owner');
 ck('owner role',$o['role'],'owner');ck('hash not returned',isset($o['hash']),false);
 rejects('bootstrap only once',function(){ka_bootstrap('other','TestPassword!123','Other');});
 $a=ka_create($o,['login'=>'admin','password'=>'AdminPassword!123','name'=>'Admin','role'=>'administrator']);
 $e=ka_create($o,['login'=>'employee','password'=>'EmployeePassword!123','name'=>'Employee','role'=>'employee','master_id'=>'master-00001']);
 ck('wrong password',ka_auth('owner','incorrect'),null);
 ck('administrator auth',ka_auth('admin','AdminPassword!123')['role'],'administrator');
 ck('employee auth',ka_auth('employee','EmployeePassword!123')['role'],'employee');
 $ot=ka_issue($o,'app',3600);$at=ka_issue($a,'panel',3600);$et=ka_issue($e,'app',3600);
 ck('owner token role',ka_token($ot)['role'],'owner');ck('admin token role',ka_token($at)['role'],'administrator');ck('employee token role',ka_token($et)['role'],'employee');
 ck('legacy shared token rejected',ka_token(str_repeat('a',40)),null);
 foreach(['finance_report','finance_add','finance_rule','finance_reverse','access_list','access_create','access_update','employee_state'] as $x)ck('admin denied '.$x,ka_allowed('administrator',$x),false);
 foreach(['state','save','delete','leads','cash_opening','cash_payout','cash_deposit','history','save_meta'] as $x)ck('admin V17 '.$x,ka_allowed('administrator',$x),true);
 foreach(['state','save','delete','leads','history','events','finance_report','finance_add','access_create','push_register','save_meta','cash_deposit'] as $x)ck('employee denied '.$x,ka_allowed('employee',$x),false);
 ck('employee own schedule',ka_allowed('employee','employee_state'),true);
 ck('owner financial API',ka_allowed('owner','finance_report'),true);
 rejects('administrator cannot create account',function()use($a){ka_create($a,['login'=>'bad','password'=>'AnotherPassword!123','name'=>'Bad','role'=>'administrator']);});
 rejects('employee cannot list accounts',function()use($e){ka_list($e);});
 rejects('owner cannot be blocked',function()use($o){ka_update($o,$o['id'],['active'=>false]);});
 rejects('duplicate login',function()use($o){ka_create($o,['login'=>'ADMIN','password'=>'AnotherPassword!123','name'=>'Other','role'=>'administrator']);});
 rejects('second active account for master',function()use($o){ka_create($o,['login'=>'other','password'=>'AnotherPassword!123','name'=>'Other','role'=>'employee','master_id'=>'master-00001']);});
 $book=['items'=>[
 ['id'=>'mine','spec_id'=>'master-00001','date'=>'2026-11-28','start'=>'12:00','client'=>'Test','phone'=>'private','amount'=>5000,'reward'=>2000,'history'=>['secret']],
 ['id'=>'other','spec_id'=>'master-00002','date'=>'2026-11-28','start'=>'10:00'],
 ['id'=>'legacy','spec'=>'Employee','date'=>'2026-11-28'],
 ['id'=>'cancel','spec_id'=>'master-00001','state'=>'canceled'],
 ['id'=>'deleted','spec_id'=>'master-00001','deleted'=>true]
 ]];
 $rows=ka_employee_items($e,$book);
 ck('only assigned booking',array_column($rows,'id'),['mine']);
 foreach(['phone','amount','reward','history','spec_id'] as $k)ck('private booking field '.$k,array_key_exists($k,$rows[0]),false);
 ka_update($o,$a['id'],['password'=>'NewAdminPassword!456']);
 ck('reset revokes API token',ka_token($at),null);ck('reset revokes web session',ka_user($a['id'],$a['rev']),null);ck('old password revoked',ka_auth('admin','AdminPassword!123'),null);
 ck('new password works',ka_auth('admin','NewAdminPassword!456')['id'],$a['id']);
 ka_update($o,$e['id'],['active'=>false]);ck('block revokes employee token',ka_token($et),null);ck('blocked login rejected',ka_auth('employee','EmployeePassword!123'),null);
 ka_logout(hash('sha256',$ot));ck('logout revokes owner token',ka_token($ot),null);
 $s=ka_transaction(false,function($s){return $s;});ck('audit keeps account changes',count($s['audit']),5);ck('raw bearer not stored',isset($s['tokens'][$ot]),false);
}finally{foreach(glob($base.'/data/*')?:[] as $p)unlink($p);rmdir($base.'/data');unlink($base.'/access.php');rmdir($base);}
echo "$n checks; $bad failures\n";exit($bad?1:0);
