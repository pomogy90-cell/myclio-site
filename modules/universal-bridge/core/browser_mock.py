"""Loopback-only synthetic browser fixture; not a DIKIDI or MYCLIO production UI."""
import copy
import html
import hashlib
import json
import sqlite3
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import Error as PlaywrightError
from core.mock_worker import LostResponse, MockWorker
from core.store import StoreError, canonical_booking, safe_id, tenant_id, validate


class MockCabinet:
    """Persistent fixture. SQLite CAS prevents a stale-browser overwrite."""
    def __init__(self, path, origin, page_size=20):
        if origin not in ("myclio", "dikidi") or not 1 <= page_size <= 100:
            raise StoreError("MOCK_CONFIG")
        self.path, self.origin, self.page_size = str(path), origin, page_size
        self.lock = threading.RLock()
        self.lose_next_response = False
        self.broken_ui = False
        self.incomplete = False
        self.before_update = None
        self.secret = uuid.uuid4().hex
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS records(tenant TEXT, id TEXT, body TEXT, PRIMARY KEY(tenant,id))")
            db.execute("CREATE TABLE IF NOT EXISTS saves(id INTEGER PRIMARY KEY)")
            db.execute("CREATE TABLE IF NOT EXISTS metadata(origin TEXT PRIMARY KEY)")
            db.execute("INSERT OR IGNORE INTO metadata SELECT ? WHERE NOT EXISTS(SELECT 1 FROM metadata)", (origin,))
            if db.execute("SELECT origin FROM metadata").fetchone()[0] != origin:
                raise StoreError("MOCK_ORIGIN_MISMATCH")
        cabinet = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, body, status=200):
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy", "default-src 'none'; form-action 'self'; base-uri 'none'")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def params(self):
                url = urlsplit(self.path)
                if url.path != "/" + cabinet.secret:
                    raise StoreError("MOCK_ROUTE")
                params = parse_qs(url.query, strict_parsing=True)
                if set(params) != {"tenant", "page"} or any(len(v) != 1 for v in params.values()):
                    raise StoreError("MOCK_QUERY")
                return tenant_id(params["tenant"][0]), int(params["page"][0])

            def do_GET(self):
                try:
                    tenant, page = self.params()
                    self.reply(cabinet.render(tenant, page))
                except (StoreError, ValueError):
                    self.reply("Fixture rejected request", 400)

            def do_POST(self):
                try:
                    tenant, page = self.params()
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 100000:
                        raise StoreError("MOCK_BODY")
                    fields = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True, strict_parsing=True)
                    if set(fields) != {"operation", "target", "revision", "source"} or any(len(v) != 1 for v in fields.values()):
                        raise StoreError("MOCK_FORM")
                    op, target, revision, source = (fields[k][0] for k in ("operation", "target", "revision", "source"))
                    result = cabinet.save(tenant, op, target, revision, json.loads(source))
                    self.reply(cabinet.render(tenant, page, result=result))
                except LostResponse:
                    self.reply("Simulated lost response", 503)
                except (StoreError, ValueError):
                    self.reply("Fixture rejected write", 409)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/{self.secret}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def seed(self, event):
        validate(event)
        if event["origin"] != self.origin or event["entity_type"] != "booking":
            raise StoreError("MOCK_ORIGIN_MISMATCH")
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?)",
                       (event["tenant_id"], event["source_entity_id"], json.dumps(event)))

    @property
    def writes(self):
        with sqlite3.connect(self.path) as db:
            return db.execute("SELECT count(*) FROM saves").fetchone()[0]

    def render(self, tenant, page, result=None):
        with self.lock, sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT body FROM records WHERE tenant=? ORDER BY id", (tenant,)).fetchall()
        snapshot = hashlib.sha256(json.dumps(rows).encode()).hexdigest()
        total = len(rows)
        pages = max(1, (total + self.page_size - 1) // self.page_size)
        if not 1 <= page <= pages:
            raise StoreError("MOCK_PAGE")
        esc = html.escape
        items = "".join(f'<pre data-testid="booking">{esc(row[0])}</pre>'
                        for row in rows[(page-1)*self.page_size:page*self.page_size])
        if self.incomplete:
            items = ""
        version = "unexpected" if self.broken_ui else "1"
        success = f'<p data-testid="saved-id">{esc(result)}</p>' if result else ""
        return f"""<!doctype html><html><head><title>Synthetic fixture</title></head><body>
<h1>MOCK ONLY</h1><p data-testid="version">{version}</p>
<p data-testid="scope">{esc(tenant)}|{self.origin}</p>
<p data-testid="coverage">{page}|{pages}|{total}|{snapshot}</p>{items}{success}
<form method="post"><label>Operation<select name="operation"><option>create</option><option>update</option></select></label>
<label>Target<input name="target"></label><label>Revision<input name="revision"></label>
<label>Synthetic event<textarea name="source"></textarea></label><button>Save synthetic booking</button></form>
</body></html>"""

    def save(self, tenant, op, target, revision, source):
        validate(source)
        if source["tenant_id"] != tenant or source["origin"] == self.origin or source["entity_type"] != "booking":
            raise StoreError("MOCK_SCOPE")
        with self.lock:
            if op == "update" and self.before_update:
                cb, self.before_update = self.before_update, None
                cb()
            with sqlite3.connect(self.path, isolation_level=None) as db:
                db.execute("BEGIN IMMEDIATE")
                if op == "create" and not target and not revision and source["operation"] != "cancel":
                    target = "mock-" + self.origin + "-" + uuid.uuid4().hex
                elif op == "update":
                    safe_id(target)
                    prior = db.execute("SELECT body FROM records WHERE tenant=? AND id=?", (tenant, target)).fetchone()
                    if not prior or json.loads(prior[0])["source_revision"] != revision:
                        raise StoreError("MOCK_STALE_TARGET")
                else:
                    raise StoreError("MOCK_OPERATION")
                e = copy.deepcopy(source)
                e.update(origin=self.origin, event_id="mock-event-"+uuid.uuid4().hex,
                         source_entity_id=target, source_revision="mock-rev-"+uuid.uuid4().hex,
                         causation_id=source["event_id"])
                e["record"]["booking_id"] = target
                validate(e)
                db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?)", (tenant, target, json.dumps(e)))
                db.execute("INSERT INTO saves DEFAULT VALUES")
                db.commit()
            if self.lose_next_response:
                self.lose_next_response = False
                raise LostResponse
        return target


class BrowserMockAdapter:
    """Browser only sees visible synthetic HTML; no arbitrary URL or browser profile."""
    def __init__(self, browser, cabinet):
        if type(cabinet) is not MockCabinet:
            raise StoreError("MOCK_CABINET_ONLY")
        self.origin, self.url = cabinet.origin, cabinet.url
        self.context = browser.new_context(service_workers="block")
        self.context.route("**/*", self._route)
        self.page = self.context.new_page()
        self.page.set_default_timeout(2000)

    def _route(self, route):
        url = urlsplit(route.request.url)
        base = urlsplit(self.url)
        if (url.scheme, url.netloc, url.path) == (base.scheme, base.netloc, base.path):
            route.continue_()
        else:
            route.abort()

    def close(self):
        self.context.close()

    def _text(self, testid):
        loc = self.page.get_by_test_id(testid)
        if loc.count() != 1 or not loc.is_visible():
            raise StoreError("MOCK_UI_CHANGED")
        return loc.inner_text()

    def _load(self, tenant, page=1):
        try:
            response = self.page.goto(self.url + "?" + urlencode({"tenant":tenant_id(tenant), "page":page}),
                                      wait_until="domcontentloaded", timeout=3000)
            if not response or not response.ok or self._text("version") != "1" or self._text("scope") != tenant+"|"+self.origin:
                raise StoreError("MOCK_UI_CHANGED")
            p, pages, total, snapshot = self._text("coverage").split("|")
            p, pages, total = map(int, (p, pages, total))
            if p != page or not 1 <= p <= pages <= 100 or not 0 <= total <= 10000:
                raise StoreError("MOCK_INCOMPLETE")
            rows = []
            for loc in self.page.get_by_test_id("booking").all():
                if not loc.is_visible():
                    raise StoreError("MOCK_INCOMPLETE")
                e = json.loads(loc.inner_text())
                validate(e)
                if e["tenant_id"] != tenant or e["origin"] != self.origin or e["entity_type"] != "booking":
                    raise StoreError("MOCK_SCOPE")
                rows.append(e)
            return pages, total, snapshot, rows
        except (PlaywrightError, ValueError, TypeError) as exc:
            raise StoreError("MOCK_UI_CHANGED") from exc

    def observe(self, tenant):
        pages, total, snapshot, rows = self._load(tenant)
        for p in range(2, pages+1):
            a, b, version, part = self._load(tenant, p)
            if (a,b,version) != (pages,total,snapshot):
                raise StoreError("MOCK_INCOMPLETE")
            rows.extend(part)
        if len(rows) != total or len({e["source_entity_id"] for e in rows}) != total:
            raise StoreError("MOCK_INCOMPLETE")
        return rows

    def lookup(self, tenant, entity):
        safe_id(entity)
        return next((e for e in self.observe(tenant) if e["source_entity_id"] == entity), None)

    def candidates(self, source):
        return [e for e in self.observe(source["tenant_id"])
                if canonical_booking(e["record"]) == canonical_booking(source["record"])]

    def correlated(self, tenant, event_id):
        return [e for e in self.observe(tenant) if e["causation_id"] == event_id]

    def _submit(self, source, op, target="", revision=""):
        validate(source)
        if source["origin"] == self.origin:
            raise StoreError("MOCK_SCOPE")
        self.observe(source["tenant_id"])
        try:
            self.page.get_by_label("Operation").select_option(op)
            self.page.get_by_label("Target").fill(target)
            self.page.get_by_label("Revision").fill(revision)
            self.page.get_by_label("Synthetic event").fill(json.dumps(source))
            # The save navigation must finish; a missing/ambiguous acknowledgement is UNKNOWN.
            with self.page.expect_navigation(wait_until="domcontentloaded", timeout=3000) as nav:
                self.page.get_by_role("button", name="Save synthetic booking", exact=True).click()
            if not nav.value or not nav.value.ok:
                raise LostResponse
            if self._text("version") != "1" or self._text("scope") != source["tenant_id"]+"|"+self.origin:
                raise LostResponse
            return safe_id(self._text("saved-id"))
        except (PlaywrightError, StoreError) as exc:
            raise LostResponse from exc

    def create(self, source):
        return self._submit(source, "create")

    def update(self, source, target_id, expected_revision):
        return self._submit(source, "update", safe_id(target_id), safe_id(expected_revision))


class BrowserMockWorker(MockWorker):
    def __init__(self, store, myclio, dikidi):
        if type(myclio) is not BrowserMockAdapter or type(dikidi) is not BrowserMockAdapter or myclio.origin != "myclio" or dikidi.origin != "dikidi":
            raise StoreError("MOCK_ADAPTERS_ONLY")
        self.store, self.adapters = store, {"myclio":myclio, "dikidi":dikidi}

    def run_one(self, tenant):
        try:
            return super().run_one(tenant)
        except StoreError:
            self.store.pause(tenant_id(tenant))
            raise
