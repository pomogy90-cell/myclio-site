<?php
/* One serialized event sequence for site, web panel and apps. History is append-only. */
/* Read only the last nonempty history line in the ordinary hot path. */
function klio_event_tail_seq($path){
    if(!is_file($path))return 0;
    $f=fopen($path,'rb');if(!$f)throw new RuntimeException('Cannot read event history');
    try{
        fseek($f,0,SEEK_END);$pos=ftell($f);$tail='';
        while($pos>0){
            $n=min(8192,$pos);$pos-=$n;fseek($f,$pos);
            $part=fread($f,$n);if($part===false||strlen($part)!==$n)throw new RuntimeException('Cannot read event tail');
            $tail=$part.$tail;$trim=rtrim($tail,"\r\n");
            $last=strrpos($trim,"\n");
            if($last!==false||$pos===0){
                $raw=$last===false?$trim:substr($trim,$last+1);
                if($raw==='')return 0;
                $row=json_decode($raw,true,512,JSON_THROW_ON_ERROR);
                if(!is_array($row)||!is_int($row['seq']??null))throw new RuntimeException('Invalid event tail');
                return $row['seq'];
            }
        }
        return 0;
    }finally{fclose($f);}
}
function klio_event_history_scan($path,$key){
    $recent=[];$match=null;$seq=0;
    if(!is_file($path))return [$recent,$match,$seq];
    $f=fopen($path,'rb');if(!$f)throw new RuntimeException('Cannot read event history');
    try{
        while(($line=fgets($f))!==false){
            if(trim($line)==='')continue;
            $row=json_decode($line,true,512,JSON_THROW_ON_ERROR);
            if(!is_array($row)||!is_int($row['seq']??null))throw new RuntimeException('Invalid event history');
            $seq=max($seq,$row['seq']);$recent[]=$row;if(count($recent)>300)array_shift($recent);
            if($key!==null&&($row['event_key']??null)===$key)$match=$row;
        }
    }finally{fclose($f);}
    return [$recent,$match,$seq];
}
function klio_event_publish($dir,$file,$buf){
    $raw=json_encode($buf,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
    $tmp=tempnam($dir,'event-');
    if($tmp===false)throw new RuntimeException('Cannot write event');
    try{
        if(file_put_contents($tmp,$raw)!==strlen($raw)||!chmod($tmp,0600)||!rename($tmp,$file))throw new RuntimeException('Cannot publish event');
    }finally{if(is_file($tmp))unlink($tmp);}
}
function klio_event_append($dir,$ev) {
    $lock=fopen($dir.'/events-write.lock','c+b');
    if (!$lock) throw new RuntimeException('Event storage unavailable');
    try {
        if (!flock($lock,LOCK_EX)) throw new RuntimeException('Event lock unavailable');
        $file=$dir.'/manage-events.json';$buf=['seq'=>0,'items'=>[]];
        if (is_file($file)) {
            $buf=json_decode((string)file_get_contents($file),true);
            if (!is_array($buf)||!is_array($buf['items']??null)) throw new RuntimeException('Invalid event storage');
        }
        $history=$dir.'/manage-history.jsonl';
        $key=$ev['event_key']??null;
        $tail=klio_event_tail_seq($history);
        if($key!==null||$tail>(int)($buf['seq']??0)){
            [$recent,$match,$max]=klio_event_history_scan($history,$key);
            if($max>(int)($buf['seq']??0)){
                $buf=['seq'=>$max,'items'=>$recent];
                klio_event_publish($dir,$file,$buf);
            }
            if($match!==null){
                if(($match['obj']??null)!==($ev['obj']??null)||($match['oid']??null)!==($ev['oid']??null)||($match['type']??null)!==($ev['type']??null))throw new RuntimeException('Event key conflict');
                return $match+['_replayed'=>true];
            }
        }
        $ev['seq']=$buf['seq']=max((int)($buf['seq']??0),$tail)+1;
        $buf['items']=array_slice(array_merge($buf['items'],[$ev]),-300);
        $raw=json_encode($buf,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
        $line=json_encode($ev,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR)."\n";
        $tmp=tempnam($dir,'event-');
        if ($tmp===false) throw new RuntimeException('Cannot write event');
        try {
            if (file_put_contents($tmp,$raw)!==strlen($raw)||!chmod($tmp,0600)) throw new RuntimeException('Cannot prepare event');
            if (file_put_contents($dir.'/manage-history.jsonl',$line,FILE_APPEND|LOCK_EX)!==strlen($line)) throw new RuntimeException('Cannot append history');
            if (!rename($tmp,$file)) throw new RuntimeException('Cannot publish event');
        } finally {if (is_file($tmp)) unlink($tmp);}
        return $ev;
    } finally {flock($lock,LOCK_UN);fclose($lock);}
}
