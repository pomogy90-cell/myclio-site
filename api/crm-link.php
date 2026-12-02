<?php
/* Shared CRM linkage and recoverable confirmation event. No public endpoint. */
if(!defined('KLIO_ACCESS')){http_response_code(403);exit;}
function klio_crm_write_book($dir,$book){
    $raw=json_encode($book,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
    $tmp=tempnam($dir,'booking-');if($tmp===false)throw new RuntimeException('Calendar storage unavailable');
    try{
        if(file_put_contents($tmp,$raw)!==strlen($raw)||!chmod($tmp,0600)||!rename($tmp,$dir.'/bookings.json'))
            throw new RuntimeException('Cannot commit calendar');
    }finally{if(is_file($tmp))unlink($tmp);}
}
function klio_crm_has_pending($book){
    foreach($book['items'] as $it)if(is_array($it['confirmation_event']??null))return true;
    return false;
}
/* Called under the calendar write lock. Confirmation event is stored with the
   booking, so a crash between calendar and event writes is recoverable.
   The append-only event key makes recovery/retry idempotent. */
function klio_crm_flush_confirmations($dir,$book){
    $next=$book;$changed=false;$emitted=[];
    foreach($next['items'] as &$it){
        if(!is_array($it['confirmation_event']??null))continue;
        try{
            $ev=klio_event_append($dir,$it['confirmation_event']);
            if(empty($ev['_replayed']))$emitted[]=$ev;
            unset($it['confirmation_event']);$changed=true;
        }catch(Throwable $e){error_log('CLIO: confirmation event pending retry');}
    }
    unset($it);
    if($changed){
        try{klio_crm_write_book($dir,$next);$book=$next;}
        catch(Throwable $e){error_log('CLIO: confirmation event checkpoint pending retry');}
    }
    foreach($emitted as $ev)push_later($ev);
    return $book;
}
/* Ordinary state poll is read-only unless an event really needs recovery.
   Nonblocking lock avoids delaying normal polling behind a booking write. */
function klio_crm_recover_pending($dir,$book){
    if(!klio_crm_has_pending($book))return $book;
    $f=@fopen($dir.'/bookings-write.lock','c+b');if(!$f)return $book;
    if(!flock($f,LOCK_EX|LOCK_NB)){fclose($f);return $book;}
    try{return klio_crm_flush_confirmations($dir,klio_av_book($dir));}
    catch(Throwable $e){return $book;}
    finally{klio_av_unlock($f);}
}
