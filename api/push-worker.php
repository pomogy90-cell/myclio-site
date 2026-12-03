<?php
/* CLI only. Schedule on approved staging host during stage 10. */
if(PHP_SAPI!=='cli'){http_response_code(404);exit;}
require_once __DIR__.'/fcm-push.php';
try{echo json_encode(fcm_deliver_due(25),JSON_THROW_ON_ERROR).PHP_EOL;}catch(Throwable $e){fwrite(STDERR,"Push worker unavailable\n");exit(1);}
