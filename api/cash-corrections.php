<?php
/* Manual cash operation corrections. The effective amount stays compatible with
   previous releases: cancelled operations have amount=0, never disappear. */
function klio_cash_snapshot($row,$kind){
    $x=['amount'=>(int)($row['amount'] ?? 0),'comment'=>(string)($row['comment'] ?? ''),'cancelled'=>!empty($row['cancelled'])];
    if ($kind==='deposit') $x['source']=(string)($row['source'] ?? '');
    else { $x['cat']=(string)($row['cat'] ?? 'cost'); $x['article']=(string)($row['article'] ?? ''); $x['receiver']=(string)($row['receiver'] ?? ''); }
    return $x;
}
function klio_cash_correct($row,$kind,$action,$body,$user,$now,$articles){
    $before=klio_cash_snapshot($row,$kind);
    if (!empty($row['cancelled'])) return ['err'=>'Операция уже отменена.','code'=>409];
    $after=$before;
    if ($action==='cash_cancel') { $after['amount']=0; $after['cancelled']=true; }
    else {
        $v=$body['amount'] ?? null;
        if (!is_int($v) && !(is_string($v) && preg_match('/^\d{1,9}$/D',$v))) return ['err'=>'Укажите корректную сумму.','code'=>400];
        $v=(int)$v;
        if ($v<1 || $v>100000000) return ['err'=>'Укажите сумму от 1 ₽.','code'=>400];
        $after['amount']=$v; $after['comment']=mb_substr(trim((string)($body['comment'] ?? '')),0,300);
        if ($kind==='deposit') {
            $after['source']=mb_substr(trim((string)($body['source'] ?? '')),0,160);
            if ($after['source']==='') return ['err'=>'Укажите источник внесения.','code'=>400];
        } else {
            $cat=$body['cat'] ?? '';
            if (!in_array($cat,['cost','profit'],true)) return ['err'=>'Выберите категорию.','code'=>400];
            $after['cat']=$cat;
            $after['article']=$cat==='cost' ? mb_substr(trim((string)($body['article'] ?? '')),0,120) : '';
            $after['receiver']=$cat==='cost' ? mb_substr(trim((string)($body['receiver'] ?? '')),0,80) : '';
            if ($cat==='cost' && (!in_array($after['article'],$articles,true) || $after['receiver']==='')) return ['err'=>'Укажите статью расходов и получателя.','code'=>400];
        }
    }
    if ($before===$after) return ['row'=>$row,'unchanged'=>true];
    $reason=mb_substr(trim((string)($body['reason'] ?? '')),0,300);
    if (!isset($row['original'])) $row['original']=$before;
    $row=array_merge($row,$after);
    $row['revision']=(int)($row['revision'] ?? 0)+1;
    $delta=($after['amount']-$before['amount'])*($kind==='deposit'?1:-1);
    $event=['revision'=>$row['revision'],'t'=>$now,'by'=>$user,'action'=>$action,'before'=>$before,'after'=>$after,'delta'=>$delta,'reason'=>$reason,'op'=>(string)($body['op'] ?? '')];
    if (!isset($row['changes']) || !is_array($row['changes'])) $row['changes']=[];
    $row['changes'][]=$event;
    return ['row'=>$row,'event'=>$event];
}
function klio_cash_public_details($row){
    return ['id'=>(string)($row['id'] ?? ''),'revision'=>(int)($row['revision'] ?? 0),
        'cancelled'=>!empty($row['cancelled']),'original'=>$row['original'] ?? null,'changes'=>$row['changes'] ?? []];
}
function klio_cash_audit_fields($s,$kind){
    $a=['Сумма'=>number_format((int)$s['amount'],0,'',' ').' ₽','Статус'=>!empty($s['cancelled'])?'Отменена':'Действует'];
    if ($kind==='deposit') $a['Источник']=$s['source'] ?? '';
    else { $a['Категория']=($s['cat'] ?? '')==='profit'?'Прибыль':'Затраты';$a['Статья']=$s['article'] ?? '';$a['Получатель']=$s['receiver'] ?? ''; }
    $a['Комментарий']=$s['comment'] ?? '';
    return $a;
}
