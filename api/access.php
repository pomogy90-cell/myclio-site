<?php
/* Shared role authority. No HTTP entry point. State stays in protected api/data. */
if (!defined('KLIO_ACCESS')) { http_response_code(403); exit; }
function ka_transaction($write,$fn){
 $dir=__DIR__.'/data';$path=$dir.'/access-state.json';$lock=$dir.'/access-state.lock';
 if(!is_dir($dir))throw new RuntimeException('Access storage missing');
 $fp=fopen($lock,'c+b');if(!$fp)throw new RuntimeException('Access lock unavailable');
 try{
  if(!flock($fp,$write?LOCK_EX:LOCK_SH))throw new RuntimeException('Access lock failed');
  $s=['users'=>[],'tokens'=>[],'audit'=>[]];
  if(is_file($path)){$s=json_decode((string)file_get_contents($path),true);if(!is_array($s)||!is_array($s['users']??null)||!is_array($s['tokens']??null))throw new RuntimeException('Access state invalid');}
  $result=$fn($s);
  if($write){
   $tmp=tempnam($dir,'access-');if(!$tmp)throw new RuntimeException('Access temp failed');
   try{$raw=json_encode($s,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);if(file_put_contents($tmp,$raw)!==strlen($raw)||!chmod($tmp,0600)||!rename($tmp,$path))throw new RuntimeException('Access write failed');}finally{if(is_file($tmp))unlink($tmp);}
  }return $result;
 }finally{flock($fp,LOCK_UN);fclose($fp);}
}
require_once __DIR__.'/master-catalog.php';
function ka_public($u){
 $v=array_intersect_key($u,array_flip(['id','login','name','role','active','rev','master_id']));
 if(($v['role']??'')==='employee'&&!empty($v['master_id']))$v['name']=klio_master_label($v['master_id'],$v['name']??'');
 return $v;
}
function ka_login_name($v){if(!is_string($v)||!preg_match('/^[a-zA-Z0-9._-]{3,48}$/D',$v))throw new InvalidArgumentException('Логин: 3–48 латинских букв, цифр или ._-');return strtolower($v);}
function ka_password($v){if(!is_string($v)||strlen($v)<12||strlen($v)>72)throw new InvalidArgumentException('Пароль: от 12 до 72 байт.');return password_hash($v,PASSWORD_DEFAULT);}
function ka_name($v){if(!is_string($v)||trim($v)===''||mb_strlen(trim($v))>80)throw new InvalidArgumentException('Укажите имя до 80 символов.');return trim($v);}
function ka_user($id,$rev){return ka_transaction(false,function($s)use($id,$rev){$u=$s['users'][$id]??null;return $u&&!empty($u['active'])&&$u['rev']===$rev?ka_public($u):null;});}
function ka_auth($login,$password){
 if(!is_string($login)||!is_string($password)||strlen($password)>72)return null;
 return ka_transaction(false,function($s)use($login,$password){foreach($s['users'] as $u)if($u['login']===strtolower($login)&&$u['active']&&password_verify($password,$u['hash']))return ka_public($u);return null;});
}
function ka_bootstrap($login,$password,$name){
 $login=ka_login_name($login);$hash=ka_password($password);$name=ka_name($name);
 return ka_transaction(true,function(&$s)use($login,$hash,$name){
  if($s['users'])throw new InvalidArgumentException('Первичная настройка уже выполнена.');
  $id=bin2hex(random_bytes(16));$u=['id'=>$id,'login'=>$login,'name'=>$name,'role'=>'owner','active'=>true,'rev'=>1,'master_id'=>'','hash'=>$hash];$s['users'][$id]=$u;$s['audit'][]=['t'=>time(),'actor'=>$id,'target'=>$id,'action'=>'bootstrap'];return ka_public($u);
 });
}
function ka_allowed($role,$action){
 if($role==='owner')return true;
 if($role==='administrator')return in_array($action,['whoami','logout','push_register','push_unregister','meta','save_meta','client_profile','leads','lead_done','lead_delete','state','save','cash_opening','cash_payout','cash_deposit','delete','events','history'],true);
 if($role==='employee')return in_array($action,['whoami','logout','employee_state','state','events','save','leads','lead_save','lead_cancel','lead_done','employee_shifts','employee_payments','employee_history','employee_notifications','push_register','push_unregister'],true);
 return false;
}
function ka_issue($u,$src,$ttl){
 return ka_transaction(true,function(&$s)use($u,$src,$ttl){
  $now=time();foreach($s['tokens'] as $k=>$t)if(($t['exp']??0)<=$now)unset($s['tokens'][$k]);
  $cur=$s['users'][$u['id']]??null;if(!$cur||!$cur['active']||$cur['rev']!==$u['rev'])throw new RuntimeException('Access revoked');
  $tok=bin2hex(random_bytes(32));$s['tokens'][hash('sha256',$tok)]=['uid'=>$u['id'],'rev'=>$u['rev'],'exp'=>$now+$ttl,'src'=>$src];return $tok;
 });
}
function ka_token_hash($h){
 if(!is_string($h)||!preg_match('/^[a-f0-9]{64}$/D',$h))return null;
 return ka_transaction(false,function($s)use($h){$t=$s['tokens'][$h]??null;if(!$t||$t['exp']<=time())return null;$u=$s['users'][$t['uid']]??null;if(!$u||!$u['active']||$u['rev']!==$t['rev'])return null;return ka_public($u)+['src'=>$t['src'],'token_hash'=>$h];});
}
function ka_token($tok){return is_string($tok)&&preg_match('/^[a-f0-9]{64}$/D',$tok)?ka_token_hash(hash('sha256',$tok)):null;}
function ka_logout($h){ka_transaction(true,function(&$s)use($h){unset($s['tokens'][$h]);});}
function ka_owner_check($s,$actor){$u=$s['users'][$actor['id']]??null;if(!$u||!$u['active']||$u['rev']!==$actor['rev']||$u['role']!=='owner')throw new InvalidArgumentException('Только владелец.');return $u;}
function ka_list($actor){return ka_transaction(false,function($s)use($actor){ka_owner_check($s,$actor);return array_values(array_map('ka_public',$s['users']));});}
function ka_create($actor,$input){
 $login=ka_login_name($input['login']??null);$hash=ka_password($input['password']??null);$name=ka_name($input['name']??null);$role=$input['role']??'';
 if(!in_array($role,['administrator','employee'],true))throw new InvalidArgumentException('Выберите администратора или сотрудника.');
 $master=$role==='employee'?($input['master_id']??''):'';
 if($role==='employee'&&(!is_string($master)||!preg_match('/^[a-zA-Z0-9_-]{8,64}$/D',$master)))throw new InvalidArgumentException('Нужен уникальный ID мастера из CRM.');
 return ka_transaction(true,function(&$s)use($actor,$login,$hash,$name,$role,$master){
  ka_owner_check($s,$actor);
  foreach($s['users'] as $u){if($u['login']===$login)throw new InvalidArgumentException('Логин уже занят.');if($master!==''&&$u['master_id']===$master&&$u['active'])throw new InvalidArgumentException('Мастер уже привязан.');}
  $id=bin2hex(random_bytes(16));$u=['id'=>$id,'login'=>$login,'name'=>$name,'role'=>$role,'active'=>true,'rev'=>1,'master_id'=>$master,'hash'=>$hash];$s['users'][$id]=$u;$s['audit'][]=['t'=>time(),'actor'=>$actor['id'],'target'=>$id,'action'=>'create'];return ka_public($u);
 });
}
function ka_update($actor,$id,$input){
 return ka_transaction(true,function(&$s)use($actor,$id,$input){
  ka_owner_check($s,$actor);$u=$s['users'][$id]??null;if(!$u)throw new InvalidArgumentException('Пользователь не найден.');
  if(isset($input['password'])&&$input['password']!=='')$u['hash']=ka_password($input['password']);
  if(array_key_exists('active',$input)){
   if($u['role']==='owner'&&empty($input['active']))throw new InvalidArgumentException('Владельца нельзя заблокировать.');
   if(!empty($input['active'])&&$u['master_id']!=='')foreach($s['users'] as $other)if($other['id']!==$id&&$other['active']&&$other['master_id']===$u['master_id'])throw new InvalidArgumentException('Мастер уже привязан.');
   $u['active']=!empty($input['active']);
  }
  $u['rev']++;$s['users'][$id]=$u;$s['audit'][]=['t'=>time(),'actor'=>$actor['id'],'target'=>$id,'action'=>'update','active'=>$u['active'],'password_reset'=>isset($input['password'])&&$input['password']!==''];foreach($s['tokens'] as $k=>$t)if($t['uid']===$id)unset($s['tokens'][$k]);return ka_public($u);
 });
}
function ka_employee_items($u,$book){
 $out=[];$mid=$u['master_id']??'';if($u['role']!=='employee'||$mid==='')return $out;
 foreach(($book['items']??[]) as $it){
  if(!empty($it['deleted'])||!empty($it['state'])||($it['spec_id']??'')!==$mid)continue;
  $out[]=array_intersect_key($it,array_flip(['id','date','start','end','client','dir','service','services']));
 }
 usort($out,function($a,$b){return strcmp(($a['date']??'').($a['start']??''),($b['date']??'').($b['start']??''));});return $out;
}
