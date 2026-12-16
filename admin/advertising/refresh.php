<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/cache.php';

function refreshSources(AnalyticsCache $cache,array $loaders,string $periodKey,bool $force=false): array {
    $out=[];
    foreach ($loaders as $name=>$loader) {
        if (!in_array($name,['metrica','direct','crm','calls'],true)||!is_callable($loader)) throw new \InvalidArgumentException('Invalid source');
        $out[$name]=$cache->refresh($name.':'.$periodKey,function() use ($loader) {
            for ($attempt=0;$attempt<2;$attempt++) {
                $result=$loader();
                if (is_array($result)&&($result['complete']??false)===true) return $result;
                if ($attempt===0 && ($result['retryable']??false)===true) {
                    $delay=max(1,min(10,(int)($result['retry_after']??2)));
                    sleep($delay);
                } else break;
            }
            throw new \RuntimeException('Source incomplete');
        },$force);
    }
    return $out;
}

function runScheduledRefresh(callable $job,string $privateDirectory): int {
    if (PHP_SAPI!=='cli') throw new \RuntimeException('CLI only');
    $fp=fopen($privateDirectory.'/advertising-cron.lock','c');
    if ($fp===false) return 1;
    try {
        if (!flock($fp,LOCK_EX|LOCK_NB)) return 0;
        $job();
        return 0;
    } catch (\Throwable $e) {
        error_log('MYCLIO scheduled advertising refresh failed: '.get_class($e));
        return 1;
    } finally {fclose($fp);}
}
