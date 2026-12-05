<?php
/* KLIO: pure, backwards-compatible reward accounting. No storage or bank calls. */
function klio_reward_method($it){
    $m = $it['reward_pay'] ?? null;
    return in_array($m, ['cash','transfer'], true) ? $m : null;
}
function klio_reward_label($m){
    return ['cash'=>'Наличные','transfer'=>'Перевод (СБП)'][$m ?? ''] ?? 'Способ не указан (история)';
}
/* A historical positive reward may be left unchanged without fabricating a method. */
function klio_reward_resolve($old, $body, $reward, $now, $enabled = true){
    $old = $old ?? [];
    $previous = klio_reward_method($old);
    $raw = $body['reward_pay'] ?? null;
    if ($raw !== null && $raw !== '' && !in_array($raw, ['cash','transfer'], true))
        return ['err'=>'Недопустимый способ выплаты специалисту.'];
    if (($reward ?? 0) <= 0) return ['method'=>null,'at'=>null];
    $method = in_array($raw, ['cash','transfer'], true) ? $raw : null;
    if ($method === null && ($old['reward'] ?? null) === $reward && ($old['id'] ?? '') !== '')
        return ['method'=>$previous,'at'=>$previous ? ($old['reward_at'] ?? null) : null];
    if ($method === null && !$enabled) {
        /* Old UI can continue editing: never invent a method for historical records,
           and retain the explicitly recorded method on post-upgrade records. */
        return ['method'=>$previous,'at'=>$previous ? ($old['reward_at'] ?? $now) : null];
    }
    if ($method === null) return ['err'=>'Укажите способ выплаты специалисту: наличные или перевод (СБП).'];
    /* Corrections keep the original calculation date; the append-only audit records the correction time. */
    return ['method'=>$method,'at'=>($previous && !empty($old['reward_at'])) ? (int)$old['reward_at'] : $now];
}
function klio_reward_apply($it, $resolved){
    if ($resolved['method'] !== null || array_key_exists('reward_pay', $it)) {
        $it['reward_pay'] = $resolved['method'];
        $it['reward_at'] = $resolved['at'];
    }
    return $it;
}
/* Legacy receipts retain their exact net and historical timestamp. Explicit payments use
   independent receipt and cash reward entries, keyed by booking, never manual cash payouts. */
function klio_cash_receipts($b, $from){
    $in=0; $rw=0; $list=[]; $rewards=[];
    foreach (($b['items'] ?? []) as $it) {
        if (!empty($it['deleted']) || !empty($it['state'])) continue;
        $m=klio_reward_method($it);
        $a=max(0,(int)($it['amount'] ?? 0));
        $r=max(0,(int)($it['reward'] ?? 0));
        $ct=(int)($it['cash_at'] ?? 0);
        $rt=(int)($it['reward_at'] ?? 0);
        $svc='';
        if (!empty($it['services']) && is_array($it['services'])) {
            $svc=(string)$it['services'][0];
            if (count($it['services'])>1) $svc.=' +'.(count($it['services'])-1);
        } else $svc=(string)($it['service'] ?? '');
        $common=['bid'=>(string)($it['id'] ?? ''),'svc'=>$svc,'spec'=>(string)($it['spec'] ?? '')];
        if (($it['pay'] ?? null)==='cash' && $a>0 && $ct && $ct >= $from) {
            $legacy=$m===null ? min($a,$r) : 0;
            $in+=$a; $rw+=$legacy;
            $list[]=$common+['at'=>$ct,'amount'=>$a,'reward'=>$legacy,'net'=>$a-$legacy];
        }
        if ($m==='cash' && $r>0 && $rt && $rt >= $from) {
            $rw+=$r;
            $rewards[]=$common+['at'=>$rt,'amount'=>$r];
        }
    }
    return [$in,$rw,$list,$rewards];
}
function klio_reward_audit($it){
    $m=klio_reward_method($it);
    $r=max(0,(int)($it['reward'] ?? 0));
    $active=empty($it['state']) && empty($it['deleted']);
    $legacy=$m===null && ($it['pay'] ?? null)==='cash' && !empty($it['cash_at']) ? min(max(0,(int)($it['amount'] ?? 0)),$r) : 0;
    return ['reward_pay'=>$m,'reward'=>$r,'reward_at'=>$it['reward_at'] ?? null,'active'=>$active,
            'cash_reward'=>$active ? ($m==='cash' ? $r : $legacy) : 0,
            'transfer_reward'=>($active && $m==='transfer') ? $r : 0];
}
