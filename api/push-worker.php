<?php
/* CLI only. Schedule on approved staging host during stage 10. */
if(PHP_SAPI!=='cli'){http_response_code(404);exit;}
require_once __DIR__.'/fcm-push.php';
try{$reminders=fcm_ready()?kp_enqueue_reminders(kp_outbox_db(),time()):0;echo json_encode(fcm_deliver_due(25)+['reminders_queued'=>$reminders],JSON_THROW_ON_ERROR).PHP_EOL;}catch(Throwable $e){fwrite(STDERR,"Push worker unavailable\n");exit(1);}
