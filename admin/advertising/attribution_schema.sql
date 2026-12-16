-- Separate private SQLite database; apply only during approved integration.
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS ad_touch (
 touch_id TEXT PRIMARY KEY,
 occurred_at TEXT NOT NULL,
 campaign_id TEXT,
 utm_source TEXT,
 utm_campaign TEXT,
 yclid TEXT
);
CREATE TABLE IF NOT EXISTS ad_lead_link (
 lead_id TEXT PRIMARY KEY,
 touch_id TEXT NOT NULL REFERENCES ad_touch(touch_id),
 linked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ad_booking_link (
 booking_id TEXT PRIMARY KEY,
 lead_id TEXT NOT NULL REFERENCES ad_lead_link(lead_id),
 linked_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ad_booking_lead_idx ON ad_booking_link(lead_id);
CREATE INDEX IF NOT EXISTS ad_touch_campaign_idx ON ad_touch(campaign_id, occurred_at);
-- Existing records without verified links remain unattributed.
