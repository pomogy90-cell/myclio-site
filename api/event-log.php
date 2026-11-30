<?php
/* One serialized event sequence for site, web panel and apps. History is append-only. */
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
        $ev['seq']=$buf['seq']=(int)($buf['seq']??0)+1;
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
