<?php
/* Local-only router. A random per-process header must accompany every request. */
$secret=getenv('KLIO_LOCAL_SECRET');
if(!is_string($secret)||strlen($secret)!==64||!hash_equals($secret,$_SERVER['HTTP_X_KLIO_LOCAL']??'')||
    ($_SERVER['REMOTE_ADDR']??'')!=='127.0.0.1'||
    !preg_match('/^127\.0\.0\.1:\d+$/D',$_SERVER['HTTP_HOST']??'')){http_response_code(403);exit;}
header('Cache-Control: no-store');
$root=realpath(getenv('KLIO_LOCAL_ROOT'));$uri=rawurldecode(parse_url($_SERVER['REQUEST_URI'],PHP_URL_PATH)??'');
if($uri==='/__klio_health'){echo 'klio-local-ok';exit;}
if(!preg_match('~^/[A-Za-z0-9_./-]*$~D',$uri)||strpos($uri,'..')!==false||preg_match('~(?:^|/)\.~',$uri)||preg_match('~^/api/data(?:/|$)~i',$uri)){http_response_code(403);exit;}
if($uri==='/'||$uri==='/admin/'||$uri==='/admin'){$uri='/admin/index.php';}
$aliases=['/api/lead'=>'/api/lead.php','/api/masters'=>'/api/masters.php','/api/availability'=>'/api/availability.php'];$uri=$aliases[$uri]??$uri;
$allowed=['/admin/index.php','/api/manage.php','/api/lead.php','/api/masters.php','/api/availability.php','/api/loyalty-quote.php','/api/master-card.php','/api/comms.php'];
$p=realpath($root.$uri);
if(!$p||!is_file($p)){http_response_code(404);exit;}
$prefix=str_replace('\\','/',$root).'/';$real=str_replace('\\','/',$p);
if(strncasecmp($real,$prefix,strlen($prefix))!==0){http_response_code(403);exit;}
if(strtolower(pathinfo($p,PATHINFO_EXTENSION))==='php'){
    if(!in_array($uri,$allowed,true)){http_response_code(403);exit;}
    $_SERVER['SCRIPT_FILENAME']=$p;$_SERVER['SCRIPT_NAME']=$uri;chdir(dirname($p));require $p;exit;
}
$ext=strtolower(pathinfo($p,PATHINFO_EXTENSION));
$types=['html'=>'text/html; charset=utf-8','css'=>'text/css; charset=utf-8','js'=>'application/javascript; charset=utf-8','json'=>'application/json; charset=utf-8','webp'=>'image/webp','jpg'=>'image/jpeg','jpeg'=>'image/jpeg','png'=>'image/png','ico'=>'image/x-icon','svg'=>'image/svg+xml','woff2'=>'font/woff2','webmanifest'=>'application/manifest+json'];
if(!isset($types[$ext])||($ext==='json'&&!in_array($uri,['/api/content.json','/api/rating.json'],true))){http_response_code(403);exit;}
header('Content-Type: '.$types[$ext]);readfile($p);
