<?php
/* Authoritative call lifecycle; all transitions execute inside the caller's SQLite write transaction. */
if(!defined('KLIO_ACCESS')){http_response_code(403);exit;}
function kc_schema(PDO $db):void{
    $db->exec("CREATE TABLE IF NOT EXISTS calls_v18(call_id TEXT PRIMARY KEY,caller TEXT NOT NULL,callee TEXT NOT NULL,state TEXT NOT NULL,created INTEGER NOT NULL,expires INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS calls_v18_caller ON calls_v18(caller,state,expires);
    CREATE INDEX IF NOT EXISTS calls_v18_callee ON calls_v18(callee,state,expires);
    CREATE TABLE IF NOT EXISTS call_signals_v18(call_id TEXT NOT NULL,sender TEXT NOT NULL,kind TEXT NOT NULL,digest TEXT NOT NULL,event_id INTEGER NOT NULL,PRIMARY KEY(call_id,sender,kind,digest));");
}
function kc_q(PDO $db,string $sql,array $args=[]):PDOStatement{$q=$db->prepare($sql);$q->execute($args);return $q;}
function kc_error(string $msg,int $status=409):array{return ['error'=>$msg,'status'=>$status];}
function kc_digest(string $kind,array $data):string{
    return hash('sha256',json_encode($kind==='ice'?($data['candidate']??[]):($kind==='end'?[]:($data['sdp']??'')),JSON_THROW_ON_ERROR));
}
function kc_transition(PDO $db,string $from,string $to,string $kind,array $data,int $now):array{
    $call=$data['call'];
    if(!preg_match('/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/D',$call))return kc_error('Некорректный идентификатор вызова',400);
    kc_q($db,"UPDATE calls_v18 SET state='expired' WHERE state IN ('ringing','answered') AND expires<=?",[$now]);
    $row=kc_q($db,'SELECT * FROM calls_v18 WHERE call_id=?',[$call])->fetch(PDO::FETCH_ASSOC);
    if($row){
        if(!(($row['caller']===$from&&$row['callee']===$to)||($row['caller']===$to&&$row['callee']===$from)))return kc_error('Вызов недоступен',403);
        $replay=kc_q($db,'SELECT event_id FROM call_signals_v18 WHERE call_id=? AND sender=? AND kind=? AND digest=?',[$call,$from,$kind,kc_digest($kind,$data)])->fetchColumn();
        if($replay!==false)return ['replay'=>(int)$replay];
    }
    if($kind==='offer'){
        if($row)return kc_error('Идентификатор вызова уже использован');
        $busy=kc_q($db,"SELECT 1 FROM calls_v18 WHERE state IN ('ringing','answered') AND expires>? AND (caller IN (?,?) OR callee IN (?,?)) LIMIT 1",[$now,$from,$to,$from,$to])->fetchColumn();
        if($busy)return kc_error('Собеседник занят');
        kc_q($db,"INSERT INTO calls_v18 VALUES(?,?,?,'ringing',?,?)",[$call,$from,$to,$now,$now+55]);
        return [];
    }
    if(!$row)return kc_error('Вызов не найден',404);
    if(!in_array($row['state'],['ringing','answered'],true)||$row['expires']<=$now)return kc_error('Вызов уже завершён');
    if($kind==='answer'){
        if($row['state']!=='ringing'||$row['callee']!==$from)return kc_error('Ответ на вызов недоступен');
        kc_q($db,"UPDATE calls_v18 SET state='answered',expires=? WHERE call_id=?",[$now+14400,$call]);
    }elseif($kind==='end'){
        kc_q($db,"UPDATE calls_v18 SET state='ended',expires=? WHERE call_id=?",[$now,$call]);
    }elseif($kind==='ice'){
        if($row['state']==='ringing'&&$from!==$row['caller'])return kc_error('Сначала ответьте на вызов');
        $count=(int)kc_q($db,"SELECT COUNT(*) FROM call_signals_v18 WHERE call_id=? AND sender=? AND kind='ice'",[$call,$from])->fetchColumn();
        if($count>=128)return kc_error('Слишком много ICE-сигналов',429);
    }
    return [];
}
function kc_record(PDO $db,string $from,string $to,string $kind,array $data,int $event):void{
    kc_q($db,'INSERT INTO call_signals_v18 VALUES(?,?,?,?,?)',[$data['call'],$from,$kind,kc_digest($kind,$data),$event]);
}
