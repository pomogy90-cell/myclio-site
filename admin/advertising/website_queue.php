<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/website_loader.php';
function websiteQueue(callable $operation): mixed {
    $dir=privateAdvertisingDirectory();
    $old=umask(0077);
    try {
        $db=new \PDO('sqlite:'.$dir.'/website-queue.sqlite',null,null,[\PDO::ATTR_ERRMODE=>\PDO::ERRMODE_EXCEPTION]);
        $db->exec('PRAGMA busy_timeout=2000');
        $db->exec('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, date_from TEXT NOT NULL, date_to TEXT NOT NULL, requested INTEGER NOT NULL)');
        return $operation($db);
    } finally {umask($old);}
}
function enqueueWebsitePeriod(string $from,string $to,callable $authorize,callable $csrf): bool {
    if (!advertisingEnabled()||($_SERVER['REQUEST_METHOD']??'')!=='POST'||$authorize('advertising_view')!==true||$csrf()!==true) return false;
    period($from,$to);
    return websiteQueue(static function(\PDO $db) use ($from,$to): bool {
        $db->exec('BEGIN IMMEDIATE');
        try {
            $db->prepare('DELETE FROM jobs WHERE requested < ?')->execute([time()-86400]);
            if ((int)$db->query('SELECT COUNT(*) FROM jobs')->fetchColumn()>=20) {$db->exec('COMMIT');return false;}
            $s=$db->prepare('INSERT OR IGNORE INTO jobs VALUES (?,?,?,?)');
            $s->execute([hash('sha256',$from.':'.$to),$from,$to,time()]);
            $db->exec('COMMIT');return true;
        } catch (\Throwable $e) {$db->exec('ROLLBACK');throw $e;}
    });
}
function drainWebsiteQueue(array $goals,?callable $combined=null): void {
    if (PHP_SAPI!=='cli') throw new \RuntimeException('CLI only');
    websiteQueue(static function(\PDO $db) use ($goals,$combined): void {
        $rows=$db->query('SELECT * FROM jobs ORDER BY requested LIMIT 2')->fetchAll(\PDO::FETCH_ASSOC);
        foreach ($rows as $row) {
            try {
            $result=refreshWebsiteSnapshot($row['date_from'],$row['date_to'],$goals);
            if ($result!==null&&empty($result['stale'])&&($combined===null||$combined($row['date_from'],$row['date_to'])===true)) $db->prepare('DELETE FROM jobs WHERE id=?')->execute([$row['id']]);
            } catch (\Throwable $e) {error_log('Analytics queued refresh: '.get_class($e));}
        }
    });
}
