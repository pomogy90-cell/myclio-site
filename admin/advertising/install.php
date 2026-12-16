<?php
declare(strict_types=1);
namespace Myclio\Advertising;
function advertisingEnabled(): bool {return getenv('MYCLIO_ADVERTISING_ENABLED')==='1';}
function privateAdvertisingDirectory(): string {
    $path=getenv('MYCLIO_ADVERTISING_PRIVATE_DIR');
    $root=realpath(dirname(__DIR__,2));
    $dir=is_string($path)&&$path!==''?realpath($path):false;
    if ($dir===false||$root===false||$dir===$root||str_starts_with($dir,$root.DIRECTORY_SEPARATOR)||!is_dir($dir)||!is_writable($dir)) throw new \RuntimeException('Private directory required outside site root');
    return $dir;
}
function migrateAdvertising(): void {
    if (PHP_SAPI!=='cli') throw new \RuntimeException('CLI only');
    $dir=privateAdvertisingDirectory();
    $db=$dir.'/attribution.sqlite';
    $old=umask(0077);
    try {
        $pdo=new \PDO('sqlite:'.$db,null,null,[\PDO::ATTR_ERRMODE=>\PDO::ERRMODE_EXCEPTION]);
        $pdo->exec('PRAGMA foreign_keys=ON');
        $pdo->exec('PRAGMA busy_timeout=5000');
        $schema=file_get_contents(__DIR__.'/attribution_schema.sql');
        if ($schema===false) throw new \RuntimeException('Schema unavailable');
        $pdo->beginTransaction();
        try {$pdo->exec($schema);$pdo->commit();}
        catch (\Throwable $e) {if ($pdo->inTransaction()) $pdo->rollBack();throw $e;}
        if (!chmod($db,0600)) throw new \RuntimeException('Cannot protect database');
    } finally {umask($old);}
}
