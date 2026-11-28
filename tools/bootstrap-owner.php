<?php
if(PHP_SAPI!=='cli'){http_response_code(403);exit;}
define('KLIO_ACCESS',true);require __DIR__.'/../api/access.php';
if($argc!==3){fwrite(STDERR,"Usage: php tools/bootstrap-owner.php LOGIN NAME (password via stdin)\n");exit(2);}
$p=rtrim((string)fgets(STDIN),"\r\n");
try{ka_bootstrap($argv[1],$p,$argv[2]);echo "Owner created. Legacy sessions are not accepted.\n";}catch(Throwable $e){fwrite(STDERR,$e->getMessage()."\n");exit(1);}
