<?php
/* Read-only network acceptance preflight. No credential or device token is printed, no push is sent. */
if(PHP_SAPI!=='cli'){http_response_code(404);exit;}
$root=dirname(__DIR__);require $root.'/api/fcm-push.php';
$report=['php'=>PHP_VERSION,'extensions'=>[],'fcm_enabled'=>getenv('KLIO_STAGING_PUSH_ENABLED')==='1','fcm_config_valid'=>fcm_ready(),'data_dir'=>is_dir($root.'/api/data')&&is_writable($root.'/api/data'),'content_present'=>is_file($root.'/api/content.json'),'private_parent_writable'=>is_writable(dirname($root)),'turn_configured'=>(bool)(getenv('KLIO_TURN_URL')&&getenv('KLIO_TURN_SECRET')),'xsd_present'=>is_file(getenv('KLIO_USN_XSD_FILE')?:'/nonexistent')];
foreach(['curl','openssl','pdo_sqlite','mbstring','dom'] as $ext)$report['extensions'][$ext]=extension_loaded($ext);
$report['ready_for_network_acceptance']=$report['fcm_config_valid']&&$report['data_dir']&&$report['content_present']&&$report['private_parent_writable']&&!in_array(false,$report['extensions'],true);
echo json_encode($report,JSON_UNESCAPED_UNICODE|JSON_PRETTY_PRINT|JSON_THROW_ON_ERROR).PHP_EOL;
exit($report['ready_for_network_acceptance']?0:1);
