<?php
declare(strict_types=1);
namespace Myclio\Advertising;

final class AttributionStore {
    public function __construct(private \PDO $db) {
        $db->setAttribute(\PDO::ATTR_ERRMODE,\PDO::ERRMODE_EXCEPTION);
        $db->exec('PRAGMA foreign_keys=ON');
        $db->exec('PRAGMA busy_timeout=3000');
    }
    private function id(string $id): string {
        if (!preg_match('/^[A-Za-z0-9_.:-]{1,128}$/D',$id)) throw new \InvalidArgumentException('Invalid attribution ID');
        return $id;
    }
    public function touch(?string $campaign,?string $source,?string $tag,?string $yclid): string {
        foreach ([$campaign,$source,$tag,$yclid] as $v) {
            if ($v!==null && (strlen($v)>512 || preg_match('/[\x00-\x1f]/',$v))) throw new \InvalidArgumentException('Invalid attribution value');
        }
        $id=bin2hex(random_bytes(24));
        $q=$this->db->prepare('INSERT INTO ad_touch(touch_id,occurred_at,campaign_id,utm_source,utm_campaign,yclid) VALUES(?,?,?,?,?,?)');
        $q->execute([$id,gmdate('c'),$campaign,$source,$tag,$yclid]);
        return $id;
    }
    private function link(string $table,string $key,string $target,string $id,string $value): void {
        $this->id($id); $this->id($value);
        $this->db->beginTransaction();
        try {
            $q=$this->db->prepare("INSERT INTO $table ($key,$target,linked_at) VALUES(?,?,?) ON CONFLICT($key) DO NOTHING");
            $q->execute([$id,$value,gmdate('c')]);
            $q=$this->db->prepare("SELECT $target FROM $table WHERE $key=?");
            $q->execute([$id]);
            if ($q->fetchColumn()!==$value) throw new \RuntimeException('Conflicting attribution link');
            $this->db->commit();
        } catch (\Throwable $e) {
            if ($this->db->inTransaction()) $this->db->rollBack();
            throw $e;
        }
    }
    public function linkLead(string $leadId,string $touchId): void {
        $this->link('ad_lead_link','lead_id','touch_id',$leadId,$touchId);
    }
    public function linkBooking(string $bookingId,string $leadId): void {
        $this->link('ad_booking_link','booking_id','lead_id',$bookingId,$leadId);
    }
    public function registerLeadBooking(string $leadId,string $bookingId,string $campaign,?string $source,?string $tag,?string $yclid): void {
        $this->id($leadId);$this->id($bookingId);
        $this->db->exec('BEGIN IMMEDIATE');
        try {
            $q=$this->db->prepare('SELECT t.campaign_id FROM ad_lead_link l JOIN ad_touch t ON t.touch_id=l.touch_id WHERE l.lead_id=?');
            $q->execute([$leadId]);$existing=$q->fetch(\PDO::FETCH_ASSOC);
            if ($existing===false) {
                $touch=$this->touch($campaign,$source,$tag,$yclid);
                $this->db->prepare('INSERT INTO ad_lead_link(lead_id,touch_id,linked_at) VALUES(?,?,?)')->execute([$leadId,$touch,gmdate('c')]);
            } elseif ($existing['campaign_id']!==$campaign) throw new \RuntimeException('Conflicting campaign');
            $this->db->prepare('INSERT INTO ad_booking_link(booking_id,lead_id,linked_at) VALUES(?,?,?) ON CONFLICT(booking_id) DO NOTHING')->execute([$bookingId,$leadId,gmdate('c')]);
            $q=$this->db->prepare('SELECT lead_id FROM ad_booking_link WHERE booking_id=?');$q->execute([$bookingId]);
            if ($q->fetchColumn()!==$leadId) throw new \RuntimeException('Conflicting booking link');
            $this->db->exec('COMMIT');
        } catch (\Throwable $e) {$this->db->exec('ROLLBACK');throw $e;}
    }
    public function bookingCampaigns(array $allowedCampaigns): array {
        $out=[];
        $q=$this->db->query('SELECT b.booking_id,t.campaign_id FROM ad_booking_link b JOIN ad_lead_link l ON l.lead_id=b.lead_id JOIN ad_touch t ON t.touch_id=l.touch_id');
        while ($r=$q->fetch(\PDO::FETCH_ASSOC)) {
            if ($r['campaign_id']!==null && in_array((string)$r['campaign_id'],$allowedCampaigns,true)) $out[$r['booking_id']]=(string)$r['campaign_id'];
        }
        return $out;
    }
}
