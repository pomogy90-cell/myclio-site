<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/metrica.php';

function websiteActivity(MetricaClient $client,string $from,string $to,array $goals): array {
    $out=[];
    $out['audience']=$client->report($from,$to,['ym:s:users','ym:s:visits','ym:s:pageviews','ym:s:newUsers','ym:s:avgVisitDurationSeconds','ym:s:pageDepth','ym:s:bounceRate']);
    $out['daily']=$client->report($from,$to,['ym:s:users','ym:s:visits','ym:s:pageviews'],['ym:s:date']);
    $out['pages']=$client->report($from,$to,['ym:pv:pageviews'],['ym:pv:URL']);
    $out['sources']=$client->report($from,$to,['ym:s:visits'],['ym:s:lastTrafficSource']);
    $out['devices']=$client->report($from,$to,['ym:s:visits'],['ym:s:deviceCategory']);
    $out['geography']=$client->report($from,$to,['ym:s:visits'],['ym:s:regionCity']);
    $out['hours']=$client->report($from,$to,['ym:s:visits'],['ym:s:hour']);
    $out['actions']=[];
    foreach ($goals as $key=>$id) {
        if (!is_scalar($id)||!preg_match('/^[1-9][0-9]*$/D',(string)$id)) {$out['actions'][$key]=null;continue;}
        $out['actions'][$key]=$client->report($from,$to,['ym:s:goal'.$id.'reaches','ym:s:goal'.$id.'visits']);
    }
    return $out;
}
