<?php
/* Annual USN reconciliation and export, format 5.09, FNS order 26.11.2025 ED-7-3/1017@.
 * Limited to ordinary annual IP declarations, unchanged standard rate, no VAT, no special deductions.
 * Unsupported cases fail closed. Owner supplies documented contribution allocation and confirms completeness. */
if(!defined('KLIO_FINANCE_AUTH')){http_response_code(403);exit;}
function tx_rub(int $k):int{return $k>=0?intdiv($k+50,100):-intdiv(-$k+50,100);}
function tx_usn_year(array $s,int $year,array $b):array{
 if(!in_array($year,[2025,2026],true))throw new InvalidArgumentException('Формат 5.09 проверяется только для 2025–2026 годов.');
 $start=$year.'-01-01';$end=$year.'-12-31';$cfg=tx_config($s,$start);
 if(!$cfg||$cfg['entity']!=='ip'||!in_array($cfg['mode'],['usn_income','usn_profit'],true))throw new InvalidArgumentException('XML поддерживает только обычную годовую УСН ИП без совмещения; прочие случаи — отдельно.');
 foreach($s['settings'] as $v)if($v['start']>$start&&$v['start']<=$end)throw new InvalidArgumentException('Внутри года изменились настройки. Нужна отдельная проверка.');
 $reg=$cfg['mode'];$income=$reg==='usn_income';
 if($cfg['rate']!==($income?600:1500))throw new InvalidArgumentException('Льготная или изменённая ставка требует отдельного расчёта.');
 if(!in_array($b['workers']??null,['yes','no'],true))throw new InvalidArgumentException('Укажите выплаты физическим лицам.');
 if(($b['vat_status']??'')!=='exempt')throw new InvalidArgumentException('Для этого расчёта подтвердите освобождение от НДС.');
 $family=tx_text($b['family']??null,60);$first=tx_text($b['first']??null,60);$middle=tx_text($b['middle']??'',60,false);
 $correction=$b['correction']??'0';if(!is_string($correction)||!preg_match('/^(0|[1-9]\d{0,2})$/D',$correction))throw new InvalidArgumentException('Номер корректировки.');
 $basis=tx_text($b['allocation_basis']??null,500);
 $fixed=tx_rub(fin_money($b['fixed']??''));$one=tx_rub(fin_money($b['one_current']??''));$prior=tx_rub(fin_money($b['one_prior']??''));
 $fixed_limit=$year===2026?57390:53658;$one_limit=$year===2026?321818:300888;
 if($fixed>$fixed_limit||$one>$one_limit||$prior>($year===2026?300888:277571))throw new InvalidArgumentException('Взносы превышают годовой предел.');
 $lost=tx_rub(fin_money($b['prior_loss']??''));if($income&&$lost)throw new InvalidArgumentException('Перенос убытков только для УСН Д-Р.');
 $contrib=[];for($i=1;$i<=4;$i++)$contrib[]=tx_rub(fin_money($b['contrib'.$i]??''));
 for($i=1;$i<4;$i++)if($contrib[$i]<$contrib[$i-1])throw new InvalidArgumentException('Взносы вводятся нарастающим итогом.');
 if(!$income&&array_sum($contrib))throw new InvalidArgumentException('УСН Д-Р: взносы включаются в признанные расходы, не уменьшают налог повторно.');
 $rows=array_values(array_filter($s['entries'],fn($r)=>$r['date']>=$start&&$r['date']<=$end));
 foreach($rows as $r)if($r['regime']!==$reg)throw new InvalidArgumentException('Налоговые проводки разных режимов в одном году.');
 $q=[];$prev=0;$minimum=0;
 foreach(['03-31','06-30','09-30','12-31'] as $i=>$suffix){
  $v=tx_totals(array_filter($rows,fn($r)=>$r['date']<=$year.'-'.$suffix));
  $in=tx_rub($v['net_income']);$ex=tx_rub($v['net_expense']);
  if($in<0||$ex<0)throw new InvalidArgumentException('Отрицательные накопленные доходы или расходы требуют проверки.');
  $base=$income?$in:$in-$ex;
  if(!$income&&$i===3){if($lost>max(0,$base))throw new InvalidArgumentException('Сумма переносимого убытка превышает годовую базу.');$base-=$lost;}
  $gross=(int)round(max(0,$base)*$cfg['rate']/10000);
  $cap=$b['workers']==='yes'?intdiv($gross,2):$gross;
  $deduct=$income?min($cap,$contrib[$i]):0;
  if(!$income&&$i===3)$minimum=(int)round($in/100);
  $net=$income?$gross-$deduct:max($gross,$minimum);
  $q[]=['end'=>$year.'-'.$suffix,'income'=>$in,'expense'=>$ex,'base'=>$base,'gross'=>$gross,'deduction'=>$deduct,'cumulative'=>$net,'delta'=>$net-$prev];
  $prev=$net;
 }
 if($income&&$fixed+$one+$prior>$q[3]['deduction'])throw new InvalidArgumentException('Взносы ИП, отражаемые в декларации, превышают годовое уменьшение налога.');
 if(!$income&&$fixed+$one+$prior>$q[3]['expense'])throw new InvalidArgumentException('Взносы ИП превышают признанные расходы.');
 if($one>999999||$prior>999999||$one+$prior>999999)throw new InvalidArgumentException('Проверьте суммы 1%.');
 return ['year'=>$year,'regime'=>$reg,'cfg'=>$cfg,'quarters'=>$q,'minimum'=>$minimum,'workers'=>$b['workers'],'fixed'=>$fixed,'one_current'=>$one,'one_prior'=>$prior,'loss'=>$lost,'family'=>$family,'first'=>$first,'middle'=>$middle,'correction'=>$correction,'basis'=>$basis,'rows'=>$rows,'as_of'=>fin_day(time()),'annual_closed'=>fin_day(time())>$end,'complete'=>($b['complete']??'')==='yes','status'=>'draft'];
}
function tx_el(DOMDocument $d,DOMNode $parent,string $name,array $attr=[]):DOMElement{
 $el=$d->createElement($name);foreach($attr as $k=>$v)$el->setAttribute($k,(string)$v);$parent->appendChild($el);return $el;
}
function tx_usn_xml(array $a):array{
 $c=$a['cfg'];$q=$a['quarters'];$inc=$a['regime']==='usn_income';
 $date=new DateTimeImmutable('now',new DateTimeZone('Europe/Moscow'));
 $id='NO_USN_'.$c['ifns'].'_'.$c['ifns'].'_'.$c['inn'].'_'.$date->format('Ymd').'_'.bin2hex(random_bytes(16));
 $d=new DOMDocument('1.0','windows-1251');$d->formatOutput=true;
 $f=tx_el($d,$d,'Файл',['ИдФайл'=>$id,'ВерсПрог'=>'KLIO V18','ВерсФорм'=>'5.09']);
 $doc=tx_el($d,$f,'Документ',['КНД'=>'1152017','ДатаДок'=>$date->format('d.m.Y'),'Период'=>'34','ОтчетГод'=>$a['year'],'КодНО'=>$c['ifns'],'НомКорр'=>$a['correction'],'ПоМесту'=>'120']);
 $np=tx_el($d,tx_el($d,$doc,'СвНП'),'НПФЛ',['ИННФЛ'=>$c['inn']]);$fio=['Фамилия'=>$a['family'],'Имя'=>$a['first']];if($a['middle']!=='')$fio['Отчество']=$a['middle'];
 tx_el($d,$np,'ФИО',$fio);tx_el($d,$doc,'Подписант',['ПрПодп'=>'1']);
 $usn=tx_el($d,$doc,'УСН',['ОбНал'=>$inc?1:2]);
 $attr=['ОКТМО'=>$c['oktmo'],'АвПУКв'=>$q[0]['delta'],'АвПУУменПг'=>$q[1]['delta'],'АвПУУмен9м'=>$q[2]['delta']];
 $last=$q[3]['delta'];
 if($inc)$attr['НалПУУменПер']=$last;
 $p=tx_el($d,$usn,$inc?'СумНалПУ_НП':'СумНалПУ_СмНП',$attr);
 if(!$inc){$minimal=$a['minimum']>$q[3]['gross']&&$last>0;tx_el($d,$p,$minimal?'НалПУМин':'НалПУУменПер')->appendChild($d->createTextNode((string)$last));}
 $calc=tx_el($d,$p,$inc?'РасчНал1':'РасчНал2',$inc?['ПризНП'=>$a['workers']==='yes'?1:2]:['УбытПред'=>$a['loss'],'ИсчислМин'=>$a['minimum']]);
 $sum=function($name,$key)use($d,$calc,$q){$attrs=[];foreach(['СумЗаКв','СумЗаПг','СумЗа9м','СумЗаНалПер'] as $i=>$n)$attrs[$n]=$q[$i][$key];tx_el($d,$calc,$name,$attrs);};
 $sum('Доход','income');if(!$inc){$sum('Расход','expense');$sum('НалБазаУбыт','base');}
 $rate=number_format($c['rate']/100,1,'.','');tx_el($d,$calc,'Ставка',array_fill_keys(['СтавкаКв','СтавкаПг','Ставка9м','СтавкаНалПер'],$rate));
 $sum('Исчисл','gross');if($inc)$sum('УменНал','deduction');
 tx_el($d,$calc,$inc?'Стр143Разд2.1.1':'Стр223Разд2.2',['ФиксРазм'=>$a['fixed'],'ДохПрев300'=>$a['one_current']+$a['one_prior'],'РасПерТекГод'=>$a['one_current'],'РасПерПредГод'=>$a['one_prior']]);
 $xml=$d->saveXML();if($xml===false)throw new RuntimeException('XML serialization');
 return ['filename'=>$id.'.xml','xml_base64'=>base64_encode($xml)];
}
function tx_xsd_check(array $xml):array{
 // Only a trusted locally installed FNS schema, never fetched from arbitrary user-supplied URLs.
 $path=getenv('KLIO_USN_XSD_FILE')?:'';
 if(!$path||!is_file($path)||basename($path)!=='NO_USN_1_030_00_05_09_01.xsd')return ['valid'=>false,'reason'=>'Официальная XSD 5.09 не установлена.'];
 $schema=file_get_contents($path);if(!$schema||strlen($schema)>1000000||preg_match('/<!DOCTYPE|<!ENTITY|<(?:\w+:)?(?:include|import|redefine)\b/i',$schema))return ['valid'=>false,'reason'=>'Схема не прошла проверку безопасности.'];
 $old=libxml_use_internal_errors(true);try{
  $d=new DOMDocument();$ok=$d->loadXML(base64_decode($xml['xml_base64'],true),LIBXML_NONET)&&$d->schemaValidateSource($schema);
  return ['valid'=>$ok,'schema_sha256'=>hash('sha256',$schema),'reason'=>$ok?'XSD проверена':'XML не соответствует XSD.'];
 }finally{libxml_clear_errors();libxml_use_internal_errors($old);}
}
function tx_annual_package(array $s,array $c,array $b):array{
 $year=(int)($b['year']??0);$a=tx_usn_year($s,$year,$b);
 $report=tx_report($s,$c,$year.'-01-01',$year.'-12-31');$block=[];
 if($report['review'])$block[]='Есть несверенные источники.';
 if(!$a['annual_closed'])$block[]='Налоговый год ещё не завершён.';
 if(!$a['complete'])$block[]='Не подтверждена полнота всех доходов и документов.';
 $xml=tx_usn_xml($a);$check=tx_xsd_check($xml);
 if(!$check['valid'])$block[]=$check['reason'];
 // Until official control ratios are independently verified, no filing-ready XML.
 $block[]='Требуется независимая проверка контрольных соотношений ФНС и полноты взносов.';
 return ['ok'=>true,'from'=>$year.'-01-01','to'=>$year.'-12-31','schema'=>'klio-usn-5.09-review','notification_rows'=>array_map(fn($i)=>['period'=>['34/01','34/02','34/03'][$i],'year'=>$year,'oktmo'=>$a['cfg']['oktmo'],'amount_rub'=>$a['quarters'][$i]['delta']],range(0,2)),'status'=>'draft','official_ready'=>false,'calculation'=>$a,'xsd'=>$check,'blockers'=>$block,'xml_preview'=>$xml];
}
