<?php
/* Stage employee UI: only scoped data. No standalone HTTP entry point. */
if(!defined('KLIO_ACCESS')){http_response_code(403);exit;}
function emp_profile($me){
    global $F_META;
    $p=klio_find_master(klio_profiles(jread($F_META,[])),'',$me['master_id']??'');
    if(!$p||empty($p['active']))out(['ok'=>false,'err'=>'Профиль сотрудника отключён.'],403);
    return $p;
}
function emp_own($it,$me){return !empty($me['master_id'])&&($it['spec_id']??'')===$me['master_id']&&empty($it['deleted']);}
function emp_items($me,$b){
    $out=[];foreach($b['items'] as $it)if(emp_own($it,$me)){
        $row=array_intersect_key($it,array_flip(['id','v','date','start','end','client','phone','dir','service','services','spec','spec_id','comment','done','amount','pay','reward','state','price','history']));
        $out[]=pub_item($row,time());
    }return $out;
}
function emp_service($p,$s){
    foreach($p['services']??[] as $x)if(($x['name']??'')===$s)return $x['dir'];
    out(['ok'=>false,'err'=>'Услуга не назначена вам.'],422);
}
function emp_money($v){if($v===''||$v===null)return null;if(!is_scalar($v)||!preg_match('/^\d{1,8}$/D',(string)$v)||(int)$v>10000000)out(['ok'=>false,'err'=>'Суммы — целые рубли от 0 до 10 млн.'],422);return (int)$v;}
function emp_date($d){return is_string($d)&&preg_match('/^\d{4}-\d{2}-\d{2}$/D',$d)&&checkdate((int)substr($d,5,2),(int)substr($d,8,2),(int)substr($d,0,4));}
function emp_time($t){return is_string($t)&&preg_match('/^(?:[01]\d|2[0-3]):[0-5]\d$/D',$t);}
function emp_shifts($me){global $DATA;$all=jread($DATA.'/employee-shifts.json',[]);return array_values(array_filter($all[$me['master_id']]??[],function($s){return is_array($s)&&emp_date($s['date']??null);}));}
function emp_leads($me){
    global $F_LEADS,$F_LEADSP;
    $items=klio_lead_latest($F_LEADS);$proc=klio_lead_statuses(dirname($F_LEADSP));
    $items=array_filter($items,function($x)use($me,$proc){return klio_lead_master_id($x)===$me['master_id']&&($proc[$x['id']]['s']??'')!=='deleted';});
    $out=[];foreach($items as $x){$p=$proc[$x['id']]??[];$r=lead_row($x);$r['service']=$x['fields']['Услуга']??'';$r['comment']=$x['fields']['Комментарий']??'';$r['status']=!empty($p['done'])?'done':(!empty($p['del'])?'canceled':'new');$out[]=$r;}return array_reverse($out);
}
function emp_history($me){
    global $F_HIST;
    $out=[];if(is_file($F_HIST)){$f=fopen($F_HIST,'rb');if($f){while(($l=fgets($f))!==false){$e=json_decode($l,true);if(!is_array($e))continue;$mid=$e['spec_id']??$e['snap']['spec_id']??$e['after']['spec_id']??(($e['obj']??'')==='lead'?klio_lead_master_id($e['snap']??[]):'');if($mid!==$me['master_id'])continue;$out[]=['title'=>$e['title']??'','text'=>$e['info']??'','t'=>(int)($e['t']??0),'seq'=>(int)($e['seq']??0)];if(count($out)>300)array_shift($out);}fclose($f);}}return array_reverse($out);
}
function emp_validate_save($b,$me,$book){
    $p=emp_profile($me);$id=(string)($b['id']??'');$old=null;
    if($id!==''){foreach($book['items'] as $it)if(($it['id']??'')===$id&&emp_own($it,$me)){$old=$it;break;}if(!$old)out(['ok'=>false,'err'=>'Запись недоступна.'],403);}
    $lead=(string)($b['source_lead']??'');
    if($lead!==''&&$id===''){
        $found=false;foreach(emp_leads($me) as $l)if($l['id']===$lead&&$l['status']!=='canceled')$found=true;
        if(!$found)out(['ok'=>false,'err'=>'Заявка недоступна.'],403);
        foreach($book['items'] as $it)if(emp_own($it,$me)&&($it['source_lead']??'')===$lead)out(['ok'=>true,'version'=>$book['version'],'item'=>pub_item($it,time())]);
    }
    $date=$b['date']??null;$start=$b['start']??null;$end=$b['end']??null;
    if(!emp_date($date)||!emp_time($start)||!emp_time($end)||$start>=$end||trim((string)($b['client']??''))==='')out(['ok'=>false,'err'=>'Проверьте клиента, дату и время.'],422);
    $b['dir']=emp_service($p,$b['service']??'');$b['services']=[$b['service']];$b['spec']=$p['name'];
    $b['state']=($b['state']??'')==='canceled'?'canceled':'';
    foreach(['price','amount','reward'] as $k)$b[$k]=emp_money(array_key_exists($k,$b)?$b[$k]:($old[$k]??null));
    if(($b['amount']??0)>0&&!in_array($b['pay']??'',['cash','qr','sbp','term'],true))out(['ok'=>false,'err'=>'Укажите способ оплаты.'],422);
    if(($b['reward']??0)>($b['amount']??0)||(!empty($b['done'])&&($b['amount']??0)>0&&$b['reward']===null))out(['ok'=>false,'err'=>'Проверьте вознаграждение.'],422);
    if(($old['amount']??0)>0&&($b['amount']!==$old['amount']||($b['pay']??null)!==($old['pay']??null)||$b['reward']!==($old['reward']??null)))out(['ok'=>false,'err'=>'Изменение проведённой оплаты согласуйте с владельцем.'],409);
    if($b['state']==='canceled'&&(($old['amount']??0)>0||($b['amount']??0)>0))out(['ok'=>false,'err'=>'Отмену оплаченной записи согласуйте с владельцем.'],409);
    if($b['state']===''){
        $shifts=emp_shifts($me);$min='10:00';$max='21:00';
        if($shifts){$shift=null;foreach($shifts as $s)if($s['date']===$date&&!empty($s['working']))$shift=$s;if(!$shift)out(['ok'=>false,'err'=>'На этот день смена не назначена.'],422);$min=$shift['start'];$max=$shift['end'];}
        if($start<$min||$end>$max)out(['ok'=>false,'err'=>'Время вне рабочих часов.'],422);
        foreach($book['items'] as $it)if(emp_own($it,$me)&&$it['id']!==$id&&$it['date']===$date&&empty($it['state'])&&$it['start']<$end&&$it['end']>$start)out(['ok'=>false,'err'=>'Это время уже занято.'],409);
    }
    if(($b['amount']??0)===0)$b['pay']=null;
    return $b;
}
function emp_dispatch($action,$body,$me,$method){
    global $DATA,$F_META,$F_LEADS,$F_LEADSP,$F_EV;
    $p=emp_profile($me);
    if($action==='save'){if($method!=='POST')out(['ok'=>false],405);return;}
    if(in_array($action,['state','employee_state','events','leads','employee_shifts','employee_payments','employee_history','employee_notifications'],true)&&$method!=='GET')out(['ok'=>false],405);
    if($action==='state'||$action==='employee_state'){
        $b=book_load();$items=emp_items($me,$b);$meta=['specialists'=>[$p['name']],'master_profiles'=>[$p],'master_profiles_view'=>[$p],'v'=>(int)(jread($F_META,[])['v']??1)];
        out(['ok'=>true,'name'=>$me['name'],'version'=>(int)$b['version'],'now'=>time(),'items'=>$items,'meta'=>$meta]);
    }
    if($action==='employee_shifts')out(['ok'=>true,'shifts'=>emp_shifts($me)]);
    if($action==='employee_history'||$action==='employee_notifications')out(['ok'=>true,'rows'=>emp_history($me)]);
    if($action==='events'){$rows=emp_history($me);out(['ok'=>true,'seq'=>(int)($rows[0]['seq']??0),'items'=>[]]);}
    if($action==='employee_payments'){
        $tot=['received'=>0,'reward'=>0,'salon'=>0,'unpaid'=>0,'cash'=>0,'noncash'=>0];$rows=[];
        foreach(emp_items($me,book_load()) as $x){if(!empty($x['state'])||($x['price']??null)===null&&($x['amount']??null)===null&&($x['reward']??null)===null)continue;$a=(int)($x['amount']??0);$r=(int)($x['reward']??0);$tot['received']+=$a;$tot['reward']+=$r;$tot['salon']+=$a-$r;$tot['unpaid']+=max(0,(int)($x['price']??0)-$a);$tot[($x['pay']??'')==='cash'?'cash':'noncash']+=$a;$rows[]=$x;}out(['ok'=>true,'rows'=>$rows,'totals'=>$tot]);
    }
    if($action==='leads')out(['ok'=>true,'leads'=>emp_leads($me)]);
    if(in_array($action,['lead_save','lead_cancel','lead_done'],true)){
        if($method!=='POST')out(['ok'=>false],405);
        $lock=fopen($DATA.'/employee-leads-write.lock','c+b');if(!$lock||!flock($lock,LOCK_EX))out(['ok'=>false,'err'=>'Хранилище занято.'],503);
        register_shutdown_function(function()use($lock){flock($lock,LOCK_UN);fclose($lock);});
        $id=(string)($body['id']??'');$old=null;foreach(emp_leads($me) as $x)if($x['id']===$id)$old=$x;
        if($id!==''&&!$old)out(['ok'=>false,'err'=>'Заявка недоступна.'],403);
        if($action==='lead_save'){
            if($old&&$old['status']!=='new')out(['ok'=>false,'err'=>'Заявка закрыта.'],409);
            $n=trim((string)($body['name']??''));$s=(string)($body['service']??'');$d=$body['wdate']??null;$t=$body['wtime']??null;
            if($n===''||!emp_date($d)||!emp_time($t))out(['ok'=>false,'err'=>'Проверьте поля заявки.'],422);
            emp_service($p,$s);$id=$id?:'klio-emp-'.bin2hex(random_bytes(12));
            $item=['id'=>$id,'ts'=>time(),'date'=>$old['date']??date('Y-m-d'),'type'=>'employee','page'=>'app','master_id'=>$me['master_id'],'name'=>mb_substr($n,0,80),'phone'=>mb_substr((string)($body['phone']??''),0,30),'fields'=>['Мастер'=>$p['name'],'ID мастера'=>$me['master_id'],'Направление'=>emp_service($p,$s),'Услуга'=>$s,'Желаемая дата'=>$d,'Желаемое время'=>$t,'Комментарий'=>mb_substr((string)($body['comment']??''),0,500)]];
            if(file_put_contents($F_LEADS,json_encode($item,JSON_UNESCAPED_UNICODE)."\n",FILE_APPEND|LOCK_EX)===false)out(['ok'=>false,'err'=>'Ошибка записи.'],503);
            hist_log('employee_lead_save','lead',$id,'Заявка сохранена',$n.' · '.$s,$me['name'],$me['src'],['spec_id'=>$me['master_id']]);
            out(['ok'=>true,'item'=>$item]);
        }
        if(!$old)out(['ok'=>false,'err'=>'Заявка недоступна.'],403);
        $proc=klio_lead_statuses($DATA);if(!empty($proc[$id]['done'])||!empty($proc[$id]['del']))out(['ok'=>true]);
        try {klio_lead_status_write_locked($DATA,$id,$action==='lead_done'?'done':'cancel',$me['name']);} catch(Throwable $e) {out(['ok'=>false,'err'=>'Ошибка сохранения статуса.'],503);}hist_log($action,'lead',$id,$action==='lead_done'?'Заявка обработана':'Заявка отменена',$old['name'],$me['name'],$me['src'],['spec_id'=>$me['master_id']]);out(['ok'=>true]);
    }
    out(['ok'=>false,'err'=>'Недостаточно прав.'],403);
}
