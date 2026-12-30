CREATE TABLE jobs (
 id INTEGER PRIMARY KEY,
 tenant TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN ('myclio','dikidi')),
 entity TEXT NOT NULL, revision TEXT NOT NULL, operation TEXT NOT NULL,
 idem TEXT NOT NULL, payload TEXT NOT NULL, payload_hash TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('WAITING_DETAILS','READY','PROCESSING','VERIFYING','SYNCED','NO_CHANGE','RETRY_SCHEDULED','NEEDS_REVIEW','CONFLICT','UNKNOWN','BLOCKED','SUPERSEDED','CANCELLED_BEFORE_SEND')),
 attempts INTEGER NOT NULL DEFAULT 0, available REAL NOT NULL,
 lease_token TEXT, lease_until REAL, send_intent INTEGER NOT NULL DEFAULT 0 CHECK(send_intent IN (0,1)),
 target_id TEXT, safe_error TEXT,
 UNIQUE(tenant, idem)
);
CREATE INDEX jobs_ready ON jobs(tenant,state,available,id);
CREATE UNIQUE INDEX one_active_lease_per_tenant ON jobs(tenant) WHERE state IN ('PROCESSING','VERIFYING');
CREATE TABLE deliveries (
 tenant TEXT NOT NULL, origin TEXT NOT NULL, event_id TEXT NOT NULL, event_hash TEXT NOT NULL,
 job_id INTEGER NOT NULL REFERENCES jobs(id), PRIMARY KEY(tenant,origin,event_id)
);
CREATE TABLE links (
 tenant TEXT NOT NULL, myclio_id TEXT NOT NULL, dikidi_id TEXT NOT NULL,
 myclio_revision TEXT NOT NULL, dikidi_revision TEXT NOT NULL, canonical_hash TEXT NOT NULL,
 confirmed_at REAL NOT NULL, PRIMARY KEY(tenant,myclio_id), UNIQUE(tenant,dikidi_id)
);
CREATE TABLE link_history (
 id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, job_id INTEGER NOT NULL REFERENCES jobs(id),
 myclio_id TEXT NOT NULL, dikidi_id TEXT NOT NULL, myclio_revision TEXT NOT NULL,
 dikidi_revision TEXT NOT NULL, canonical_hash TEXT NOT NULL, confirmed_at REAL NOT NULL
);
CREATE TABLE audit (
 id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, job_id INTEGER REFERENCES jobs(id),
 transition TEXT NOT NULL, at REAL NOT NULL
);
CREATE TABLE daily_creates (
 tenant TEXT NOT NULL, business_day TEXT NOT NULL, used INTEGER NOT NULL CHECK(used BETWEEN 1 AND 10),
 PRIMARY KEY(tenant,business_day)
);
CREATE TABLE tenant_control (tenant TEXT PRIMARY KEY, paused INTEGER NOT NULL CHECK(paused IN (0,1)));
