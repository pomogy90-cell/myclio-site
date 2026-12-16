<?php
declare(strict_types=1);
namespace Myclio\Advertising;
final class AnalyticsCache {
    public function __construct(private string $directory,private int $ttl=900) {
        if (!is_dir($directory)||!is_writable($directory)) throw new \RuntimeException('Private cache directory unavailable');
    }
    private function path(string $key): string {return $this->directory.'/'.hash('sha256',$key).'.json';}
    public function read(string $key): ?array {
        $path=$this->path($key);
        if (!is_file($path)) return null;
        try {
        $raw=file_get_contents($path);
        if ($raw===false) throw new \RuntimeException('Cache read failed');
        $v=json_decode($raw,true,512,JSON_THROW_ON_ERROR);
        if (!is_array($v)||!is_int($v['updated']??null)||$v['updated']>time()+60||!is_array($v['data']??null)||($v['data']['complete']??false)!==true) throw new \RuntimeException('Invalid cache');
        $v['stale']=time()-$v['updated'] >= $this->ttl;
        return $v;
        } catch (\Throwable $e) {error_log('Analytics cache invalid: '.get_class($e));return null;}
    }
    public function refresh(string $key,callable $loader,bool $force=false): ?array {
        $old=$this->read($key);
        if (!$force&&$old!==null&&!$old['stale']) return $old;
        $lock=fopen($this->path($key).'.lock','c');
        if ($lock===false) throw new \RuntimeException('Cache lock unavailable');
        try {
            if (!flock($lock,LOCK_EX|LOCK_NB)) return $old;
            $old=$this->read($key);
            if (!$force&&$old!==null&&!$old['stale']) return $old;
            try {
                $data=$loader();
                if (!is_array($data)||($data['complete']??false)!==true) throw new \RuntimeException('Incomplete refresh');
                $value=['updated'=>time(),'data'=>$data];
                $raw=json_encode($value,JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE);
                $tmp=tempnam($this->directory,'ad-');
                if ($tmp===false) throw new \RuntimeException('Cache temp unavailable');
                try {
                    if (!chmod($tmp,0600)||file_put_contents($tmp,$raw)!==strlen($raw)||!rename($tmp,$this->path($key))) throw new \RuntimeException('Cache write failed');
                } finally {if (is_file($tmp)) unlink($tmp);}
                return $value+['stale'=>false];
            } catch (\Throwable $e) {
                // Never log tokens, response bodies, or customer data.
                error_log('MYCLIO advertising refresh failed: '.get_class($e));
                if ($old!==null) return array_merge($old,['stale'=>true,'refresh_failed'=>true]);
                return null;
            }
        } finally {fclose($lock);}
    }
}
