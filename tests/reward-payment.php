<?php
require __DIR__.'/../api/reward-payment.php';
$n=0;
function eq($actual,$expected,$label){global $n; if($actual!==$expected){fwrite(STDERR,"FAIL ".$label." ".json_encode([$actual,$expected]).PHP_EOL);exit(1);} $n++;echo "OK ".$label.PHP_EOL;}
$base=['id'=>'b1','amount'=>5000,'reward'=>2000,'cash_at'=>100,'reward_at'=>100,'state'=>''];
foreach(['cash','qr','sbp','term'] as $pay)foreach(['cash','transfer'] as $m){
 $it=$base+['pay'=>$pay,'reward_pay'=>$m];
 [$in,$rw,$receipts,$rewards]=klio_cash_receipts(['items'=>[$it]],50);
 eq($in-$rw,($pay==='cash'?5000:0)-($m==='cash'?2000:0),$pay.'/'.$m);
 eq(count($rewards),$m==='cash'?1:0,'separate reward '.$pay.'/'.$m);
}
$legacy=$base+['pay'=>'cash'];unset($legacy['reward_at']);
eq(klio_cash_receipts(['items'=>[$legacy]],50)[1],2000,'legacy cash');
$legacy['reward']=6000;eq(klio_cash_receipts(['items'=>[$legacy]],50)[1],5000,'legacy cap');
$legacy['pay']='sbp';eq(klio_cash_receipts(['items'=>[$legacy]],50)[1],0,'legacy noncash');
eq(klio_cash_receipts(['items'=>[$base+['pay'=>'cash','reward_pay'=>'cash']]],101)[0],0,'opening boundary receipt');
eq(klio_cash_receipts(['items'=>[$base+['pay'=>'cash','reward_pay'=>'cash']]],101)[1],0,'opening boundary reward');
$cancel=$base+['pay'=>'sbp','reward_pay'=>'cash'];$cancel['state']='canceled';eq(klio_cash_receipts(['items'=>[$cancel]],50)[1],0,'cancel');
$cancel['state']='';eq(klio_cash_receipts(['items'=>[$cancel]],50)[1],2000,'return');
eq(isset(klio_reward_resolve(null,[],2000,100)['err']),true,'new positive requires method');
eq(isset(klio_reward_resolve(null,['reward_pay'=>'unknown'],2000,100)['err']),true,'invalid method rejected');
eq(klio_reward_resolve(null,[],0,100),['method'=>null,'at'=>null],'zero');
eq(klio_reward_resolve(null,[],null,100),['method'=>null,'at'=>null],'empty');
eq(klio_reward_resolve($legacy,[],6000,100),['method'=>null,'at'=>null],'unchanged historical');
eq(isset(klio_reward_resolve($legacy,[],7000,100)['err']),true,'changed historical requires method');
$old=$base+['reward_pay'=>'cash'];eq(klio_reward_resolve($old,['reward_pay'=>'transfer'],2000,200),['method'=>'transfer','at'=>100],'correction date');
eq(klio_reward_resolve($old,[],2000,200),['method'=>'cash','at'=>100],'repeat / legacy client');
eq(klio_reward_resolve(null,[],2000,100,false),['method'=>null,'at'=>null],'rollback legacy mode');
eq(klio_reward_resolve($old,[],2000,200,false),['method'=>'cash','at'=>100],'rollback preserves explicit accounting');
eq(klio_reward_resolve($old,[],3500,200,false),['method'=>'cash','at'=>100],'rollback old UI can edit explicit reward');
$big=$base+['pay'=>'cash','reward_pay'=>'cash'];$big['reward']=6000;
eq(klio_cash_receipts(['items'=>[$big]],50)[1],6000,'explicit full cash payout is not capped');
$only=$base+['pay'=>'term','reward_pay'=>'cash'];$only['amount']=0;
eq(klio_cash_receipts(['items'=>[$only]],50)[1],2000,'cash payout independent of client amount');
$zero=$only;$zero['reward']=0;
eq(klio_cash_receipts(['items'=>[$zero]],50)[1],0,'zero payout has no cash effect');
$deleted=$base+['pay'=>'cash','reward_pay'=>'cash','deleted'=>true];
eq(klio_cash_receipts(['items'=>[$deleted]],50)[1],0,'deleted entry has no cash effect');
echo "$n tests passed".PHP_EOL;
