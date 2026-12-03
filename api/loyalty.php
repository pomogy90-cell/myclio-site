<?php
/* V4 issued coupon + one atomic calendar ledger. No duplicate wallet or SQLite writes.
   Test campaign only: commercial activation requires explicit approved terms. */
if(realpath($_SERVER['SCRIPT_FILENAME']??'')===__FILE__){http_response_code(403);exit;}
require_once __DIR__.'/master-catalog.php';
require_once __DIR__.'/booking-availability.php';
function klio_loy_enabled(){
    if(getenv('KLIO_LOYALTY_TEST')!=='1')return false;
    return in_array(strtolower($_SERVER['HTTP_HOST']??''),['ca904736.tw1.ru','test.ca904736.tw1.ru'],true)||
        (PHP_SAPI==='cli-server'&&preg_match('/^(127\.0\.0\.1|localhost)(:[0-9]+)?$/D',$_SERVER['HTTP_HOST']??''));
}
function klio_loy_key($cid,$campaign,$service){return hash('sha256',$cid.'|'.$campaign.'|'.$service);}
function klio_loy_today(){return (new DateTimeImmutable('now',new DateTimeZone('Europe/Moscow')))->format('Y-m-d');}
function klio_loy_state($book,$key,$exclude=''){
    $reserved=false;
    foreach($book['items']??[] as $it){
        if(($it['id']??'')===$exclude)continue;
        $l=$it['loyalty']??null;
        if(!is_array($l)||($l['key']??null)!==$key)continue;
        if(($l['status']??'')==='used')return 'used';
        if(($l['status']??'')==='reserved'&&empty($it['deleted'])&&empty($it['state']))$reserved=true;
    }
    return $reserved?'reserved':'active';
}
function klio_loy_effective($book,$cid,$campaign,$row){
    $base=$row['status']??'active';
    if($base!=='active')return $base;
    $state=klio_loy_state($book,klio_loy_key($cid,$campaign,$row['service']));
    if($state!=='active')return $state;
    return ($row['expires']??'')<klio_loy_today()?'expired':'active';
}
function klio_loy_category($dir,$service=''){
    // Published UI uses one nail-service catalog; distinguish actual service, not the selected tab.
    if($dir==='Ногтевой сервис'){
        $n=mb_strtolower((string)$service);
        if(preg_match('/педикюр|стоп|пальчик/u',$n))return 'pedicure';
        if(preg_match('/маникюр|наращивание|моделирование|укрепление/u',$n))return 'manicure';
        return null; // Ambiguous nail services need approved terms.
    }
    if(in_array($dir,['Визаж','Брови, ресницы'],true))return 'brows';
    if($dir==='Массаж и СПА'){
        $n=mb_strtolower((string)$service);
        if(preg_match('/спа|spa/u',$n))return 'spa';
        return 'massage';
    }
    return ['Парикмахерский зал'=>'hair','Парикмахерские услуги'=>'hair','Маникюр'=>'manicure','Педикюр'=>'pedicure',
        'Массаж'=>'massage','Массаж и SPA'=>'massage','Косметология'=>'cosmetology','Макияж и брови'=>'brows',
        'Солярий'=>'tan','СПА-программы'=>'spa','СПА'=>'spa'][$dir]??null;
}
function klio_loy_wallet($cid){
    if(!is_string($cid)||!preg_match('/^[a-f0-9]{32}$/D',$cid))return [];
    $p=dirname(__DIR__,2).'/.klio-client-'.substr(hash('sha256',__DIR__),0,16).'/clients.sqlite';
    if(!is_file($p)||!is_readable($p))throw new RuntimeException('Wallet unavailable');
    $db=new PDO('sqlite:'.$p,null,null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC,PDO::SQLITE_ATTR_OPEN_FLAGS=>PDO::SQLITE_OPEN_READONLY]);
    $db->exec('PRAGMA busy_timeout=3000; PRAGMA query_only=ON;');
    if(!$db->query("SELECT 1 FROM sqlite_master WHERE type='table' AND name='client_gift_coupons'")->fetchColumn())return [];
    $q=$db->prepare('SELECT campaign,service,title,expires,status FROM client_gift_coupons WHERE client_id=? ORDER BY created_at,service');$q->execute([$cid]);return $q->fetchAll();
}
function klio_loy_price($dir,$service){
    foreach(klio_catalog() as $row)if($row['dir']===$dir&&$row['name']===$service){
        $v=trim($row['price']);
        if(!preg_match('/^([0-9]+(?:[ \x{00A0}\x{202F}][0-9]{3})*)\s*(?:₽|руб\.?)?$/uD',$v,$m))return null;
        $n=(int)preg_replace('/\D/','',$m[1]);return $n>0&&$n<=10000000?$n:null;
    }
    return null;
}
function klio_loy_quote($book,$cid,$dir,$services,$date='',$exclude=''){
    if(!$cid||!klio_loy_enabled()||!$services)return null;
    $category=klio_loy_category($dir,$services[0]);if(!$category)return null;
    $today=klio_loy_today();
    $target=klio_av_date($date)?max($today,$date):$today;
    foreach(klio_loy_wallet($cid) as $c){
        if($c['campaign']!=='christmas-2026'||$c['service']!==$category||$c['status']!=='active'||$c['expires']<$target)continue;
        $key=klio_loy_key($cid,$c['campaign'],$category);
        if(klio_loy_state($book,$key,$exclude)!=='active')continue;
        if(!preg_match('/^Скидка (10|15|20)%$/uD',$c['title'],$m))return ['status'=>'manual','title'=>$c['title'],'reason'=>'manual_terms','test'=>true];
        $prices=[];foreach($services as $s){$p=klio_loy_price($dir,$s);if($p===null)return ['status'=>'manual','title'=>$c['title'],'reason'=>'variable_price','test'=>true];$prices[]=$p;}
        // One coupon applies to the first selected service; extras are full-price.
        $percent=(int)$m[1];$base=array_sum($prices);$discount=(int)round($prices[0]*$percent/100);
        return ['key'=>$key,'campaign'=>$c['campaign'],'category'=>$category,'title'=>$c['title'],'percent'=>$percent,
            'base'=>$base,'discount'=>$discount,'total'=>$base-$discount,'service'=>$services[0],
            'services'=>array_values($services),'expires'=>$c['expires'],'status'=>'quoted','test'=>true];
    }
    return null;
}
function klio_loy_display($l){
    if(!is_array($l))return null;
    return array_intersect_key($l,array_flip(['title','percent','base','discount','total','service','expires','status','test','reason']));
}
function klio_loy_closed($it){
    return !empty($it['done'])&&empty($it['state'])&&isset($it['amount'],$it['reward'])&&!empty($it['pay']);
}
function klio_loy_apply($book,$it,$old,$source,$allowFull=false){
    $prev=$old['loyalty']??null;
    if(is_array($prev)&&($prev['status']??'')==='used'){
        if(($it['dir']??'')!==($old['dir']??'')||($it['services']??[])!==($old['services']??[])||
           !klio_loy_closed($it))throw new DomainException('Купон уже использован. Изменение закрытой услуги требует отдельной корректировки владельцем.');
        if(isset($it['amount'])&&(int)$it['amount']>$prev['total'])throw new DomainException('Полученная сумма выше стоимости со скидкой.');
        $it['loyalty']=$prev;$it['price']=$prev['total'];return $it;
    }
    if(!empty($it['state'])){
        if($prev){$prev['status']='released';$it['loyalty']=$prev;}
        return $it;
    }
    // Never attach a newly earned benefit retroactively to an existing full-price visit.
    if($old!==null&&!is_array($prev))return $it;
    $cid=$it['client_id']??null;if(!$cid)return $it;
    $services=$it['services']??[$it['service']??''];
    if(is_array($prev)&&($prev['status']??'')==='reserved'){
        if(($old['dir']??'')!==$it['dir']||$prev['services']!==$services||$it['date']>$prev['expires'])
            throw new DomainException('За записью закреплена скидка. Для изменения услуги или срока сначала согласуйте отмену и новую запись.');
        $quote=$prev;
    }else{
        $quote=klio_loy_quote($book,$cid,$it['dir'],$services,$it['date'],$it['id']);
        $promised=$source['loyalty']??$prev;
        if(($promised['status']??'')==='quoted'||($promised['status']??'')==='released'){
            if((!$quote||($quote['key']??null)!==($promised['key']??null)||($quote['total']??null)!==($promised['total']??null))&&!$allowFull)
                throw new DomainException('Предварительная скидка изменилась или уже занята. Согласуйте новую стоимость с клиентом.');
        }
        if(!$quote||($quote['status']??'')!=='quoted'){
            if($allowFull&&in_array($promised['status']??'',['quoted','released'],true)){
                $sum=0;foreach($services as $s){$p=klio_loy_price($it['dir'],$s);if($p===null){$sum=null;break;}$sum+=$p;}
                $it['price']=$sum;unset($it['loyalty']);
            }
            return $it;
        }
    }
    if(isset($it['amount'])&&(int)$it['amount']>$quote['total'])throw new DomainException('Полученная сумма выше стоимости со скидкой.');
    $quote['status']=klio_loy_closed($it)?'used':'reserved';
    $quote['reserved_at']=$prev['reserved_at']??time();
    if($quote['status']==='used')$quote['used_at']=time();
    $it['loyalty']=$quote;$it['price']=$quote['total'];return $it;
}
