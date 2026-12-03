<?php
/* Owner-only tax register. Separate from mutable management projections.
 * Amounts are integer kopecks. No document is represented as an approved FNS form. */
if(!defined('KLIO_FINANCE_AUTH')){http_response_code(403);exit;}
function tx_db():PDO{
 $dir=dirname(__DIR__,2).'/.klio-tax-'.substr(hash('sha256',__DIR__),0,16);
 if(!is_dir($dir)&&!mkdir($dir,0700)&&!is_dir($dir))throw new RuntimeException('Tax storage unavailable');
 $p=$dir.'/register.sqlite';$d=new PDO('sqlite:'.$p,null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC]);
 chmod($p,0600);
 $d->exec("PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS tax_events(id TEXT PRIMARY KEY,kind TEXT NOT NULL,payload TEXT NOT NULL,actor TEXT NOT NULL,created INTEGER NOT NULL);
 CREATE TRIGGER IF NOT EXISTS tx_no_update BEFORE UPDATE ON tax_events BEGIN SELECT RAISE(ABORT,'Append only'); END;
 CREATE TRIGGER IF NOT EXISTS tx_no_delete BEFORE DELETE ON tax_events BEGIN SELECT RAISE(ABORT,'Append only'); END;");
 return $d;
}
function tx_q(PDO $d,string $sql,array $args=[]):PDOStatement{$q=$d->prepare($sql);$q->execute($args);return $q;}
function tx_json($x):string{return json_encode($x,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);}
function tx_read(PDO $d):array{
 $s=['settings'=>[],'entries'=>[],'packages'=>[],'seen'=>[]];
 foreach($d->query('SELECT * FROM tax_events ORDER BY rowid') as $r){
  $p=json_decode($r['payload'],true,512,JSON_THROW_ON_ERROR);$s['seen'][$r['id']]=$r['kind'];
  if($r['kind']==='setting')$s['settings'][]=$p+['id'=>$r['id']];
  elseif($r['kind']==='entry')$s['entries'][$r['id']]=$p+['id'=>$r['id'],'actor'=>$r['actor'],'created'=>(int)$r['created']];
  elseif($r['kind']==='package')$s['packages'][]=['id'=>$r['id'],'from'=>$p['from'],'to'=>$p['to'],'sha256'=>$p['sha256'],'created'=>(int)$r['created']];
  else throw new RuntimeException('Unknown tax event');
 }
 return $s;
}
function tx_append(PDO $d,string $id,string $kind,array $p,array $me):void{
 tx_q($d,'INSERT INTO tax_events VALUES(?,?,?,?,?)',[$id,$kind,tx_json($p),(string)($me['id']??$me['name']),time()]);
}
function tx_text($v,int $max=300,bool $required=true):string{
 if(!is_string($v)||mb_strlen(trim($v))>$max||($required&&trim($v)==='')||preg_match('/[\x00-\x1f\x7f]/u',$v))throw new InvalidArgumentException('Проверьте реквизиты и основание.');
 return trim($v);
}
function tx_date($v):string{if(!fin_date($v)||$v<'2000-01-01'||$v>'2099-12-31')throw new InvalidArgumentException('Некорректная дата.');return $v;}
function tx_digits($v,string $pattern):string{if(!is_string($v)||!preg_match($pattern,$v))throw new InvalidArgumentException('Проверьте ИНН, ОКТМО и код ИФНС.');return $v;}
function tx_setting(array $s,array $b):array{
 $mode=$b['mode']??'';$entity=$b['entity']??'';$start=tx_date($b['start']??null);
 if(!in_array($mode,['psn','usn_income','usn_profit','mixed_income','mixed_profit'],true)||!in_array($entity,['ip','ooo'],true))throw new InvalidArgumentException('Выберите режим и вид налогоплательщика.');
 $psn=$mode==='psn'||str_starts_with($mode,'mixed');$usn=$mode!=='psn';
 if($psn&&$entity!=='ip')throw new InvalidArgumentException('ПСН доступна только ИП.');
 if($s['settings']){
  $last=end($s['settings']);if($start<=$last['start']||$start<fin_day(time()))throw new InvalidArgumentException('Новая редакция — только с новой даты, не задним числом.');
  foreach($s['entries'] as $r)if($r['date']>=$start)throw new InvalidArgumentException('Существуют проводки на дату нового режима. Требуется сверка.');
 }
 $p=['mode'=>$mode,'entity'=>$entity,'start'=>$start,'name'=>tx_text($b['name']??null),'inn'=>tx_digits($b['inn']??null,$entity==='ip'?'/^\d{12}$/D':'/^\d{10}$/D'),'oktmo'=>tx_digits($b['oktmo']??null,'/^(?:\d{8}|\d{11})$/D'),'ifns'=>tx_digits($b['ifns']??null,'/^\d{4}$/D'),'region'=>tx_text($b['region']??null),'basis'=>tx_text($b['basis']??null),'vat'=>tx_text($b['vat']??'',100,false),'okpo'=>tx_text($b['okpo']??'',12,false),'banks'=>tx_text($b['banks']??'',1000,false)];
 if($s['settings']&&($last['inn']!==$p['inn']||$last['entity']!==$p['entity']))throw new InvalidArgumentException('Другой налогоплательщик требует отдельного регистра.');
 if($usn){
  $rate=fin_money($b['rate']??'');if($rate>3000)throw new InvalidArgumentException('Проверьте ставку УСН.');
  $p['rate']=$rate;$p['rate_basis']=tx_text($b['rate_basis']??null);
 }
 if($psn){
  $a=tx_date($b['patent_from']??null);$z=tx_date($b['patent_to']??null);
  if($a>$z||substr($a,0,4)!==substr($z,0,4)||($mode==='psn'&&($start<$a||$start>$z)))throw new InvalidArgumentException('Проверьте срок патента в пределах календарного года.');
  $p['patent']=['number'=>tx_text($b['patent_number']??null,80),'activity'=>tx_text($b['patent_activity']??null),'address'=>tx_text($b['patent_address']??null),'from'=>$a,'to'=>$z,'cost'=>fin_money($b['patent_cost']??'')];
 }
 return $p;
}
function tx_config(array $s,string $date):?array{
 $p=null;foreach($s['settings'] as $v)if($v['start']<=$date)$p=$v;return $p;
}
function tx_candidates(array $fin,array $book,array $cash):array{
 $rows=fin_project($fin,$book,$cash);$out=[];
 // Do not silently infer tax recognition from a mutable CRM snapshot.
 foreach($rows as $r){
  if(!in_array($r['type'],['income','expense','reward_paid','tax_paid','investment'],true)||!$r['amount'])continue;
  if($r['source']==='crm'&&$r['type']==='expense')continue; // accrued reward is not payment
  $p=['id'=>$r['id'],'date'=>$r['date'],'type'=>$r['type'],'amount'=>$r['amount'],'source'=>$r['source'],'channel'=>$r['account'],'label'=>$r['label'],'category'=>$r['category']];
  $p['fingerprint']=hash('sha256',tx_json($p));$out[$p['id']]=$p;
 }
 return $out;
}
function tx_entry(array $s,array $b,array $candidates):array{
 $date=tx_date($b['date']??null);if($date>fin_day(time()))throw new InvalidArgumentException('Фактическая операция не может быть в будущем.');
 $cfg=tx_config($s,$date);if(!$cfg)throw new InvalidArgumentException('На дату операции не указан режим.');
 $reg=$b['regime']??'';$kind=$b['kind']??'';
 if(!in_array($kind,['income','refund','expense','expense_reverse','excluded'],true))throw new InvalidArgumentException('Выберите тип налоговой операции.');
 $allowed=match($cfg['mode']){'psn'=>['psn'],'usn_income'=>['usn_income'],'usn_profit'=>['usn_profit'],'mixed_income'=>['psn','usn_income'],'mixed_profit'=>['psn','usn_profit']};
 if(!in_array($reg,$allowed,true))throw new InvalidArgumentException('Режим не действует на эту дату.');
 if($reg==='psn'&&($date<$cfg['patent']['from']||$date>$cfg['patent']['to']))throw new InvalidArgumentException('Дата за пределами срока патента.');
 if(in_array($kind,['expense','expense_reverse'],true)&&$reg!=='usn_profit')throw new InvalidArgumentException('Признаваемые расходы только для УСН доходы минус расходы.');
 $amount=fin_money($b['amount']??'');if($amount<=0)throw new InvalidArgumentException('Сумма должна быть больше нуля.');
 $doc=tx_text($b['document']??null);$doc_date=tx_date($b['document_date']??null);if($doc_date>fin_day(time()))throw new InvalidArgumentException('Документ датирован будущим.');
 $channel=$b['channel']??'';if(!in_array($channel,['cash','qr','sbp','term','bank','other'],true))throw new InvalidArgumentException('Укажите способ оплаты.');
 $source=tx_text($b['source']??'',160,false);$fingerprint='';$target=tx_text($b['target']??'',64,false);
 if($source!==''){
  $candidate=$candidates[$source]??null;if(!$candidate)throw new InvalidArgumentException('Исходная операция недоступна.');
  $fingerprint=$candidate['fingerprint'];
  if(($b['fingerprint']??'')!==$fingerprint)throw new InvalidArgumentException('Исходная операция изменилась, обновите сверку.');
  if($amount!==abs($candidate['amount']))throw new InvalidArgumentException('Сумма не совпадает с исходной операцией. Разницу оформите отдельно.');
  if($kind!=='excluded'&&(($candidate['type']==='income'&&!in_array($kind,$candidate['amount']>0?['income']:['refund'],true))||($candidate['type']!=='income'&&!in_array($kind,['expense','expense_reverse'],true))))throw new InvalidArgumentException('Тип не соответствует исходной операции.');
 }
 foreach($s['entries'] as $r){
  if($source!==''&&$r['source']===$source)throw new InvalidArgumentException('Источник уже учтён. Изменение оформляется отдельным документом.');
  if($r['document']===$doc&&$r['document_date']===$doc_date&&$r['kind']===$kind)throw new InvalidArgumentException('Этот документ уже зарегистрирован для данного типа. Укажите уникальную строку документа.');
 }
 if(in_array($kind,['refund','expense_reverse'],true)){
  $old=$s['entries'][$target]??null;$expected=$kind==='refund'?'income':'expense';
  if(!$old||$old['kind']!==$expected||$old['regime']!==$reg||$old['date']>$date||($reg==='psn'&&$old['patent_number']!==$cfg['patent']['number']))throw new InvalidArgumentException('Укажите исходную проводку того же режима.');
  $used=0;foreach($s['entries'] as $r)if($r['target']===$target)$used+=$r['amount'];if($used+$amount>$old['amount'])throw new InvalidArgumentException('Возврат превышает исходную сумму.');
 }elseif($target!=='')throw new InvalidArgumentException('Ссылка на исходную проводку не требуется.');
 return ['date'=>$date,'regime'=>$reg,'config_id'=>$cfg['id'],'patent_number'=>$reg==='psn'?$cfg['patent']['number']:'','kind'=>$kind,'amount'=>$amount,'channel'=>$channel,'document'=>$doc,'document_date'=>$doc_date,'source'=>$source,'fingerprint'=>$fingerprint,'target'=>$target,'basis'=>tx_text($b['basis']??null),'label'=>tx_text($b['label']??null),'rate'=>$cfg['rate']??null];
}
function tx_totals(array $rows):array{
 $v=['income'=>0,'refund'=>0,'expense'=>0,'expense_reverse'=>0,'excluded'=>0,'net_income'=>0,'net_expense'=>0];
 foreach($rows as $r)$v[$r['kind']]+=$r['amount'];
 $v['net_income']=$v['income']-$v['refund'];$v['net_expense']=$v['expense']-$v['expense_reverse'];return $v;
}
/* FNS order 07.11.2023 EA-7-3/816@, annexes 3 and 6. Draft of the income section for the full patent period; not an arbitrary-date excerpt. */
function tx_patent_books(array $s,string $from,string $to):array{
 $books=[];
 foreach($s['settings'] as $cfg){
  $p=$cfg['patent']??null;if(!$p||$p['from']>$to||$p['to']<$from)continue;
  $key=$cfg['inn'].'|'.$p['number'].'|'.$p['from'].'|'.$p['to'];
  if(isset($books[$key]))continue;
  $rows=array_values(array_filter($s['entries'],fn($r)=>$r['regime']==='psn'&&$r['patent_number']===$p['number']&&$r['date']>=$p['from']&&$r['date']<=$p['to']&&in_array($r['kind'],['income','refund'],true)));
  usort($rows,fn($a,$b)=>strcmp($a['date'],$b['date'])?:strcmp($a['id'],$b['id']));
  $books[$key]=['patent'=>$p,'name'=>$cfg['name'],'inn'=>$cfg['inn'],'okpo'=>$cfg['okpo']??'','banks'=>$cfg['banks']??'','rows'=>$rows,'net_income'=>tx_totals($rows)['net_income'],'status'=>'draft','form_reference'=>'ФНС 07.11.2023 № ЕА-7-3/816@, приложения 3 и 6'];
 }return array_values($books);
}
function tx_psn_limits(array $s,string $from,string $to):array{
 $income=[];
 foreach($s['entries'] as $r)if(in_array($r['kind'],['income','refund'],true)){
  $year=(int)substr($r['date'],0,4);$income[$year]=($income[$year]??0)+($r['kind']==='income'?1:-1)*$r['amount'];
 }
 $out=[];
 for($year=max(2026,(int)substr($from,0,4));$year<=min(2099,(int)substr($to,0,4)+1);$year++){
  $limit=($year===2026?20000000:($year===2027?15000000:10000000))*100;
  $current=$income[$year]??0;$prev=$income[$year-1]??0;$peak=max($current,$prev);
  $out[]=['year'=>$year,'limit'=>$limit,'current'=>$current,'previous'=>$prev,'percent'=>round(100*$peak/$limit,2),'status'=>$peak>$limit?'exceeded':($peak>=$limit*.8?'warning':'incomplete')];
 }
 return $out;
}
function tx_report(array $s,array $c,string $from,string $to):array{
 tx_date($from);tx_date($to);if($from>$to)throw new InvalidArgumentException('Проверьте период.');
 $rows=array_values(array_filter($s['entries'],fn($r)=>$r['date']>=$from&&$r['date']<=$to));
 usort($rows,fn($a,$b)=>strcmp($a['date'],$b['date'])?:strcmp($a['id'],$b['id']));
 $used=[];foreach($s['entries'] as $r)if($r['source']!=='')$used[$r['source']]=$r;
 $review=[];foreach($c as $id=>$r)if($r['date']>=$from&&$r['date']<=$to){
  if(!isset($used[$id])||$used[$id]['fingerprint']!==$r['fingerprint'])$review[]=$r+['status'=>isset($used[$id])?'changed':'pending'];
 }
 foreach($used as $id=>$r)if($r['date']>=$from&&$r['date']<=$to&&!isset($c[$id]))$review[]=['id'=>$id,'date'=>$r['date'],'amount'=>$r['amount'],'label'=>$r['label'],'source'=>'register','status'=>'missing'];
 $groups=[];foreach($rows as $r){$key=substr($r['date'],0,4).'|'.$r['regime'].'|'.$r['patent_number'];$groups[$key][]=$r;}
 $summaries=[];foreach($groups as $key=>$a)$summaries[]=['key'=>$key,'totals'=>tx_totals($a)];
 $years=[];foreach($s['entries'] as $r){$year=substr($r['date'],0,4);$years[$year][]=$r;}
 $estimates=[];foreach($years as $year=>$a){
  if($year<substr($from,0,4)||$year>substr($to,0,4))continue;
  foreach(['usn_income','usn_profit'] as $reg){
   $u=array_values(array_filter($a,fn($r)=>$r['regime']===$reg));if(!$u)continue;
   $rates=array_unique(array_column($u,'rate'));$quarters=[];
   foreach(['03-31','06-30','09-30','12-31'] as $end){
    $q=tx_totals(array_filter($u,fn($r)=>$r['date']<=$year.'-'.$end));$base=$reg==='usn_income'?$q['net_income']:$q['net_income']-$q['net_expense'];
    $gross=count($rates)===1?(int)round(max(0,$base)*$rates[0]/10000):null;
    $min=$reg==='usn_profit'&&$end==='12-31'?(int)round(max(0,$q['net_income'])/100):null;
    $quarters[]=['to'=>$year.'-'.$end,'income'=>$q['net_income'],'expense'=>$q['net_expense'],'gross_tax'=>$gross,'minimum_annual_tax'=>$min,'before_adjustments'=>$gross===null?null:max($gross,$min??0)];
   }
   $estimates[]=['year'=>$year,'regime'=>$reg,'quarters'=>$quarters,'rate_conflict'=>count($rates)!==1];
  }
 }
 $block=['Официальные формы ФНС и XSD пока не реализованы.','Необходима сверка с ККТ/ОФД, банковскими выписками и доходами вне КЛИО.','Взносы, авансы, НДС, льготы и перенос убытков требуют отдельного расчёта.'];
 if(!$s['settings'])$block[]='Не настроен налоговый режим.';
 if($review)$block[]='Есть несверенные или изменённые источники: '.count($review);
 return ['ok'=>true,'from'=>$from,'to'=>$to,'status'=>'draft','official_ready'=>false,'settings'=>$s['settings'],'rows'=>$rows,'totals'=>tx_totals($rows),'groups'=>$summaries,'patent_books'=>tx_patent_books($s,$from,$to),'psn_limits'=>tx_psn_limits($s,$from,$to),'review'=>$review,'estimates'=>$estimates,'blockers'=>$block,'packages'=>$s['packages']];
}
require_once __DIR__.'/tax-usn.php';
function tx_handle($action,$b,$me,$method):void{
 if(($me['role']??'')!=='owner')out(['ok'=>false,'err'=>'Нет доступа.'],403);
 try{
  $d=tx_db();$s=tx_read($d);
  $c=fin_storage(false,fn($f)=>tx_candidates($f,book_load(),cash_load()));
  if($method==='GET'&&$action==='finance_tax_report'){
   $today=fin_day(time());out(tx_report($s,$c,$_GET['from']??substr($today,0,4).'-01-01',$_GET['to']??$today));
  }
  if($method==='GET'&&$action==='finance_tax_package'){
   $p=tx_q($d,"SELECT payload FROM tax_events WHERE id=? AND kind='package'",[$_GET['id']??''])->fetchColumn();
   if(!$p)out(['ok'=>false,'err'=>'Пакет не найден.'],404);
   out(['ok'=>true,'package'=>json_decode($p,true,512,JSON_THROW_ON_ERROR)]);
  }
  if($method!=='POST')out(['ok'=>false,'err'=>'Метод не поддерживается.'],405);
  $id=$b['op']??'';if(!is_string($id)||!preg_match('/^[a-zA-Z0-9_-]{8,64}$/D',$id))throw new InvalidArgumentException('Некорректный ID.');
  $d->exec('BEGIN IMMEDIATE');
  try{
   $s=tx_read($d);$kind=match($action){'finance_tax_setting'=>'setting','finance_tax_entry'=>'entry','finance_tax_generate','finance_tax_annual'=>'package',default=>throw new InvalidArgumentException('Неизвестная операция.')};
   if(isset($s['seen'][$id])){
    if($s['seen'][$id]!==$kind)throw new InvalidArgumentException('ID операции уже используется.');
    $d->exec('COMMIT');out(['ok'=>true,'id'=>$id,'duplicate'=>true]);
   }
   if($kind==='setting')$p=tx_setting($s,$b);
   elseif($kind==='entry')$p=tx_entry($s,$b,$c);
   else{
    if($action==='finance_tax_annual')$p=tx_annual_package($s,$c,$b);
    else{$p=tx_report($s,$c,tx_date($b['from']??null),tx_date($b['to']??null));unset($p['packages']);$p['schema']='klio-tax-draft-v1';}

    $p['generated_at']=time();$p['sha256']=hash('sha256',tx_json($p));
   }
   tx_append($d,$id,$kind,$p,$me);$d->exec('COMMIT');out(['ok'=>true,'id'=>$id]);
  }catch(Throwable $e){$d->exec('ROLLBACK');throw $e;}
 }catch(InvalidArgumentException $e){out(['ok'=>false,'err'=>$e->getMessage()],400);}
 catch(Throwable $e){error_log('Klio tax register unavailable');out(['ok'=>false,'err'=>'Налоговый регистр недоступен.'],503);}
}
