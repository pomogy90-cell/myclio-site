<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/http.php';
require_once __DIR__.'/metrics.php';

final class MetricaClient {
    public function __construct(private string $token, private string $counter) {
        if ($token === '' || preg_match('/[\r\n]/', $token) || !ctype_digit($counter)) throw new \InvalidArgumentException('Invalid Metrica configuration');
    }
    public function report(string $from, string $to, array $metrics, array $dimensions = [], ?string $filters = null): array {
        period($from, $to);
        $query = ['ids'=>$this->counter,'date1'=>$from,'date2'=>$to,'metrics'=>implode(',', $metrics),'accuracy'=>'full','limit'=>1000];
        if ($dimensions) $query['dimensions'] = implode(',', $dimensions);
        if ($filters !== null) $query['filters'] = $filters;
        $result=null;$rows=[];$offset=1;
        for ($page=0;$page<20;$page++) {
            $query['offset']=$offset;
            $part=apiJson(apiRequest('https://api-metrika.yandex.net/stat/v1/data?'.http_build_query($query), ['Authorization: OAuth '.$this->token,'Accept: application/json']));
            if (!is_array($part['data']??null)||!is_array($part['totals']??null)) throw new \RuntimeException('Incomplete Metrica response');
            if ($result===null) $result=$part;
            $rows=array_merge($rows,$part['data']);
            if (count($part['data'])<1000 || (isset($part['total_rows'])&&count($rows)>=(int)$part['total_rows'])) {$result['data']=$rows;return $result;}
            $offset+=count($part['data']);
        }
        throw new \RuntimeException('Metrica pagination limit reached');
    }
    public function traffic(string $from, string $to): array {
        $data = $this->report($from,$to,['ym:s:users','ym:s:visits','ym:s:pageviews','ym:s:bounceRate','ym:s:pageDepth']);
        $totals = $data['totals'] ?? [];
        $out = [];
        foreach (['visitors','visits','pageviews','bounce_rate','page_depth'] as $i=>$key) $out[$key] = isset($totals[$i]) && is_numeric($totals[$i]) ? (float)$totals[$i] : null;
        return $out;
    }
    public function sources(string $from,string $to): array {
        return $this->report($from,$to,['ym:s:visits'],['ym:s:lastTrafficSource']);
    }
    public function advertisingVisits(string $from,string $to): array {
        return $this->report($from,$to,['ym:s:visits'],[], "ym:s:lastTrafficSource=='ad'");
    }
    public function goal(string $from,string $to,string $goal): array {
        if (!ctype_digit($goal)) throw new \InvalidArgumentException('Invalid goal ID');
        return $this->report($from,$to,['ym:s:goal'.$goal.'reaches','ym:s:goal'.$goal.'visits']);
    }
    public function devices(string $from,string $to): array {
        return $this->report($from,$to,['ym:s:visits'],['ym:s:deviceCategory']);
    }
    public function pages(string $from,string $to): array {
        return $this->report($from,$to,['ym:pv:pageviews'],['ym:pv:URL']);
    }
}
