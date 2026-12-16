<?php
declare(strict_types=1);
namespace Myclio\Advertising;
require_once __DIR__.'/http.php';
require_once __DIR__.'/metrics.php';

final class DirectClient {
    public function __construct(private string $token, private ?string $login = null) {
        if ($token === '' || preg_match('/[\r\n]/', $token.($login ?? ''))) throw new \InvalidArgumentException('Invalid Direct configuration');
    }
    private function headers(): array {
        $h = ['Authorization: Bearer '.$this->token,'Accept-Language: ru','Content-Type: application/json; charset=utf-8'];
        if ($this->login !== null && $this->login !== '') $h[] = 'Client-Login: '.$this->login;
        return $h;
    }
    public function campaigns(): array {
        $rows = []; $offset = 0;
        do {
            $response = apiJson(apiRequest('https://api.direct.yandex.com/json/v5/campaigns',$this->headers(),json_encode([
                'method'=>'get','params'=>['SelectionCriteria'=>(object)[],'FieldNames'=>['Id','Name','State','Status','Type','DailyBudget'],'Page'=>['Limit'=>1000,'Offset'=>$offset]]
            ],JSON_THROW_ON_ERROR)));
            $result = $response['result'] ?? null;
            if (!is_array($result) || !isset($result['Campaigns'])) throw new \RuntimeException('Missing Direct campaigns');
            $rows = array_merge($rows,$result['Campaigns']);
            $next = $result['LimitedBy'] ?? null;
            if ($next !== null && (int)$next <= $offset) throw new \RuntimeException('Invalid Direct pagination');
            $offset = (int)$next;
        } while ($next !== null);
        foreach ($rows as &$row) {
            if (isset($row['DailyBudget']['Amount'])) $row['DailyBudget']['Amount'] = (float)$row['DailyBudget']['Amount']/1000000;
        }
        unset($row);
        return $rows;
    }
    public function report(string $from,string $to,array $campaignIds = [],array $goalIds = []): array {
        period($from,$to);
        $fields = ['Date','CampaignId','CampaignName','AdGroupId','AdGroupName','AdNetworkType','Impressions','Clicks','Cost','Conversions'];
        $criteria = ['DateFrom'=>$from,'DateTo'=>$to];
        if ($campaignIds) $criteria['Filter'] = [['Field'=>'CampaignId','Operator'=>'IN','Values'=>array_map('strval',$campaignIds)]];
        $params = ['SelectionCriteria'=>$criteria,'FieldNames'=>$fields,'ReportName'=>'MYCLIO advertising performance','ReportType'=>'CUSTOM_REPORT','DateRangeType'=>'CUSTOM_DATE','Format'=>'TSV','IncludeVAT'=>'YES','IncludeDiscount'=>'NO'];
        if ($goalIds) {
            $params['Goals'] = array_map('strval',$goalIds);
            $params['AttributionModels'] = ['LYDC'];
        }
        $response = apiRequest('https://api.direct.yandex.com/json/v5/reports',array_merge($this->headers(),['processingMode: auto','returnMoneyInMicros: false','skipReportHeader: true','skipReportSummary: true']),json_encode(['params'=>$params],JSON_THROW_ON_ERROR));
        if (in_array($response['status'],[201,202],true)) return ['state'=>'pending','rows'=>[]];
        if ($response['status'] !== 200) throw new \RuntimeException('Direct report HTTP '.$response['status']);
        $lines = preg_split('/\r?\n/',trim($response['body']));
        $header = explode("\t",array_shift($lines) ?? '');
        if (!in_array('CampaignId',$header,true)) throw new \RuntimeException('Invalid Direct report header');
        $rows = [];
        foreach ($lines as $line) {
            if ($line === '') continue;
            $values = explode("\t",$line);
            if (count($values) !== count($header)) throw new \RuntimeException('Invalid Direct report row');
            $row = array_combine($header,$values);
            foreach ($row as $key=>$value) {
                if (in_array($key,['Impressions','Clicks','Cost','Conversions'],true) || str_starts_with($key,'Conversions_')) $row[$key] = is_numeric($value) ? (float)$value : null;
            }
            $rows[] = $row;
        }
        return ['state'=>'ready','rows'=>$rows];
    }
}
