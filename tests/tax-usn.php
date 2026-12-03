<?php
/* Independent synthetic fixtures for year-end USN, XML serialization and schema gate. */
define('KLIO_FINANCE_AUTH',true);
require __DIR__.'/../api/finance.php';
require __DIR__.'/../api/tax-register.php';
function ck($x,$msg){if(!$x)throw new RuntimeException($msg);}
function refuse($f,$msg){try{$f();}catch(InvalidArgumentException $e){return;}throw new RuntimeException($msg);}
$cfg=['id'=>'fixture','entity'=>'ip','mode'=>'usn_income','start'=>'2025-01-01','name'=>'Тестовый ИП','inn'=>'770000000001','ifns'=>'7701','oktmo'=>'45300000','rate'=>600];
$base=['workers'=>'yes','vat_status'=>'exempt','family'=>'Тестов','first'=>'Иван','middle'=>'','correction'=>'0','allocation_basis'=>'Синтетические документы','fixed'=>'1000','one_current'=>'0','one_prior'=>'0','prior_loss'=>'0','contrib1'=>'5000','contrib2'=>'8000','contrib3'=>'10000','contrib4'=>'20000','complete'=>'yes'];
$row=fn($date,$amount,$kind='income',$reg='usn_income')=>['date'=>$date,'kind'=>$kind,'amount'=>$amount,'regime'=>$reg,'rate'=>$reg==='usn_income'?600:1500];
$s=['settings'=>[$cfg],'entries'=>[$row('2025-03-01',10000000),$row('2025-04-01',10000000),$row('2025-08-01',10000000),$row('2025-11-01',10000000)]];
$a=tx_usn_year($s,2025,$base);
ck(array_column($a['quarters'],'gross')===[6000,12000,18000,24000],'gross');
ck(array_column($a['quarters'],'deduction')===[3000,6000,9000,12000],'50 percent cap');
ck(array_column($a['quarters'],'delta')===[3000,3000,3000,3000],'quarter differences');
$no=tx_usn_year($s,2025,array_replace($base,['workers'=>'no']));
ck($no['quarters'][3]['deduction']===20000&&$no['quarters'][3]['cumulative']===4000,'IP without workers');
refuse(fn()=>tx_usn_year($s,2025,array_replace($base,['vat_status'=>'unknown'])),'VAT not checked');
refuse(fn()=>tx_usn_year($s,2025,array_replace($base,['contrib2'=>'1'])),'non-cumulative contributions');
refuse(fn()=>tx_usn_year($s,2025,array_replace($base,['fixed'=>'1000000'])),'contribution limit');
$xml=tx_usn_xml($a);$d=new DOMDocument();ck($d->loadXML(base64_decode($xml['xml_base64']),LIBXML_NONET),'parse XML');
ck($d->documentElement->getAttribute('ВерсФорм')==='5.09','format');
ck($d->getElementsByTagName('Документ')->item(0)->getAttribute('КНД')==='1152017','KND');
ck($d->getElementsByTagName('СумНалПУ_НП')->item(0)->getAttribute('НалПУУменПер')==='3000','annual due');
$profit=$s;$profit['settings'][0]['mode']='usn_profit';$profit['settings'][0]['rate']=1500;
$profit['entries']=[$row('2025-03-01',10000000,'income','usn_profit'),$row('2025-03-01',9900000,'expense','usn_profit')];
$p=tx_usn_year($profit,2025,array_replace($base,['contrib1'=>'0','contrib2'=>'0','contrib3'=>'0','contrib4'=>'0','fixed'=>'0']));
ck($p['minimum']===1000&&$p['quarters'][3]['gross']===150&&$p['quarters'][3]['cumulative']===1000,'minimum');
ck($p['quarters'][3]['delta']===850,'minimum less advance');
$px=tx_usn_xml($p);$d=new DOMDocument();ck($d->loadXML(base64_decode($px['xml_base64']),LIBXML_NONET),'parse profit XML');
ck($d->getElementsByTagName('НалПУМин')->item(0)->textContent==='850','minimum XML');
if(getenv('KLIO_USN_XSD_FILE')){
 foreach([$xml,$px] as $x){$r=tx_xsd_check($x);ck($r['valid'],$r['reason']);}
 echo "PASS both annual USN XML variants validated with locally installed official schema\n";
}else{
 ck(!tx_xsd_check($xml)['valid'],'fail closed without schema');
 echo "PASS XML preview only; official XSD not installed, filing gate closed\n";
}
echo "PASS annual USN: 50/100 percent deductions, cumulative advances, annual minimum, invalid inputs and serialization\n";
