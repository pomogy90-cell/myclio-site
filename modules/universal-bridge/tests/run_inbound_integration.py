#!/usr/bin/env python3
from __future__ import annotations

import glob
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
CLIENT_1 = "ТЕСТ КЛИЕНТ ПЕРВЫЙ — НЕ ПЕРЕДАВАТЬ"
CLIENT_2 = "ТЕСТ КЛИЕНТ ВТОРОЙ — НЕ ПЕРЕДАВАТЬ"
CLIENT_3 = "ТЕСТ КЛИЕНТ ТРЕТИЙ — НЕ ПЕРЕДАВАТЬ"
STAFF_1 = "ТЕСТ МАСТЕР ПЕРВЫЙ — НЕ ПЕРЕДАВАТЬ"
STAFF_2 = "ТЕСТ МАСТЕР ВТОРОЙ — НЕ ПЕРЕДАВАТЬ"
STAFF_3 = "Дарья"
STAFF_4 = "ТЕСТ МАСТЕР ЧЕТВЁРТЫЙ — НЕ ПЕРЕДАВАТЬ"
PHONE = "+79998887766"
SERVICE_3 = "Маникюр комплекс аппаратный сухой (снятие, выравнивание, маникюр, покрытие)"
HTML = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Journal mock</title><link rel="icon" href="data:,"></head><body>
<button class="journal458-calendar-date">Пн, 21 декабря</button>
<div class="journal458-record booking-card" data-record-id="record-abc-001" onclick="openRecord('record-abc-001')">
  <div class="time">12:00–13:00</div><div>{CLIENT_1}</div><div class="record-service">Тестовая услуга А</div>
  <span data-record-id="record-abc-001">12:00</span>
</div>
<div class="journal458-record booking-card" data-record-id="record-abc-002" onclick="openRecord('record-abc-002')">
  <div class="time">15:00 · 30 мин · Отменена</div><div>{CLIENT_2}</div><div class="record-service">Тестовая услуга Б</div>
</div>
<div class="journal458-record online" data-record-id="record-abc-003" onclick="openRecord('record-abc-003')">
  <div class="time">16:00</div><div>{CLIENT_3}</div><div class="record-service">{SERVICE_3}</div>
  <div>Можно прийти пораньше? В 15:20?</div>
</div>
<div class="journal458-record reservation" data-record-id="record-abc-004" onclick="openRecord('record-abc-004')">
  <div class="time">10:00 – 11:001 час</div>
</div>
<div id="record-dialog" class="modal" role="dialog" aria-modal="true" data-record-id="" style="display:block;position:fixed;inset:5%;background:white;visibility:hidden">
  <label for="dialog-client">Клиент</label><input id="dialog-client" name="client" value="">
  <div id="client-extra" style="display:none"><label>Клиент</label><span>i История записей</span></div>
  <label for="dialog-phone">Телефон</label><input id="dialog-phone" name="phone" value="">
  <label for="dialog-staff">Мастер</label><input id="dialog-staff" name="staff" value="">
  <label for="dialog-service">Услуга</label><input id="dialog-service" name="service" value="">
  <label for="dialog-time">Время</label><div id="dialog-time"></div>
  <label for="dialog-duration">Длительность</label><div id="dialog-duration"></div>
  <div id="dialog-date"></div><div id="dialog-status"></div><div id="dialog-audit"></div>
  <button type="button">Пришёл</button><button type="button">Не пришёл</button>
  <div class="price">1000 ₽</div>
  <button type="button" onclick="saveRecord()">Сохранить</button>
</div>
<script>
const details = {{
  'record-abc-001': {{client: {json.dumps(CLIENT_1)}, phone: {json.dumps(PHONE)}, staff: {json.dumps(STAFF_1)}, service: 'Тестовая услуга А', date: '21.12.2026', time: '12:00', duration: '', status: 'Запланирована', audit: 'Добавлена 6 дек 2026 12:50'}},
  'record-abc-002': {{client: {json.dumps(CLIENT_2)}, phone: '', staff: {json.dumps(STAFF_2)}, service: 'Тестовая услуга Б', date: 'Пн, 21 декабря', time: '15:00', duration: '30 мин', status: 'Отменена', audit: ''}},
  'record-abc-003': {{client: {json.dumps(CLIENT_3)}, phone: '', staff: {json.dumps(STAFF_3)}, service: {json.dumps(SERVICE_3 + ' 2 ч 0 %')}, date: '21.12.2026', time: '', duration: '2 ч', status: '', audit: 'Добавлена 19 дек 2026 12:28'}},
  'record-abc-004': {{client: '', phone: '', staff: {json.dumps(STAFF_4)}, service: '', date: '21.12.2026', time: '10:00', duration: '1 час', status: 'Занять время', audit: 'Добавлена 21 дек 2026 11:39'}}
}};
function emit(name) {{ fetch('/__test_event?name=' + encodeURIComponent(name)).catch(() => {{}}); }}
function openRecord(id) {{
  emit('open:' + id);
  const value = details[id];
  const dialog = document.getElementById('record-dialog');
  dialog.setAttribute('data-record-id', id);
  for (const field of ['client', 'phone', 'staff', 'service']) document.getElementById('dialog-' + field).value = value[field];
  for (const field of ['date', 'time', 'duration', 'status', 'audit']) document.getElementById('dialog-' + field).textContent = value[field];
  document.getElementById('client-extra').style.display = id === 'record-abc-003' ? 'block' : 'none';
  dialog.style.visibility = 'visible';
}}
document.addEventListener('keydown', event => {{
  if (event.key !== 'Escape') return;
  const dialog = document.getElementById('record-dialog');
  if (dialog.style.visibility !== 'visible') return;
  if (document.visibilityState !== 'visible') return;
  setTimeout(() => {{
    emit('escape:' + dialog.getAttribute('data-record-id'));
    dialog.style.visibility = 'hidden';
    dialog.setAttribute('data-record-id', '');
  }}, 650);
}});
function saveRecord() {{ emit('save'); }}
</script>
</body></html>""".encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    events: list[str] = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/__test_event":
            self.events.append(parsed.query)
            self.send_response(204)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(HTML)))
        self.end_headers()
        self.wfile.write(HTML)


def run_case(server: ThreadingHTTPServer, chrome: str, unknown_response: bool) -> None:
    Handler.events.clear()
    with tempfile.TemporaryDirectory() as temp:
        output = Path(temp) / "out"
        data = Path(temp) / "data"
        env = os.environ.copy()
        env.update({
            "MYCLIO_POC_ALLOW_LOOPBACK": "1", "MYCLIO_POC_HEADLESS": "1", "MYCLIO_POC_NO_PAUSE": "1",
            "MYCLIO_POC_CHROME_PATH": chrome,
            "MYCLIO_POC_START_URL": f"http://127.0.0.1:{server.server_port}/journal",
            "MYCLIO_POC_OUTPUT_DIR": str(output), "MYCLIO_DATA_DIR": str(data),
            "MYCLIO_BRIDGE_MODE": "STAGING_V4",
        })
        if unknown_response:
            env["MYCLIO_STAGE_DROP_SAVE_RESPONSE_ONCE"] = "1"
        else:
            env.pop("MYCLIO_STAGE_DROP_SAVE_RESPONSE_ONCE", None)
        result = subprocess.run(
            ["dotnet", str(ROOT / "src" / "bin" / "Release" / "net8.0" / "MYCLIO-DIKIDI-TwoTab.dll")],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=150,
        )
        if result.returncode != 0:
            raise AssertionError(f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")

        public_path = next(output.glob("dikidi-scan-summary-*.json"))
        local_path = next(output.glob("dikidi-existing-records-*.json"))
        public_raw = public_path.read_text(encoding="utf-8")
        public = json.loads(public_raw)
        local = json.loads(local_path.read_text(encoding="utf-8"))
        page = public["pages"][0]
        assert public["version"] == "4.0"
        assert public["result"] == "PASS", public
        assert public["mode"] == "TWO_TAB_STAGING_IMPORT"
        assert public["writes_to_dikidi"] is False
        assert public["writes_to_myclio_production"] is False
        assert public["writes_to_myclio_staging"] is True
        assert public["browser"]["same_browser_instance"] is True
        assert public["browser"]["myclio_tab_open"] is True
        assert public["browser"]["dikidi_tab_open"] is True
        assert page["record_count"] == 4, page
        assert page["records_with_source_id"] == 4
        assert page["duplicate_dom_nodes_removed"] == 1
        assert page["details_records_read"] == 4
        assert page["details_escape_completed"] == 4
        assert page["details_failures"] == 0
        assert page["repeat_scan"]["same_ids"] is True
        assert page["repeat_scan"]["same_normalized_records"] is True
        assert page["records_requiring_review"] == 1, page

        imported = public["staging_import"]
        assert imported["status"] == "PASS"
        assert imported["mapping_kind"] == "exact_catalog"
        assert imported["internal_id"] == "b1"
        assert imported["read_back_fields_match"] is True
        assert imported["duplicate_recognized"] is True
        assert imported["same_internal_id"] is True
        assert imported["matching_external_id_count"] == 1
        assert imported["ui_card_found"] is True and imported["ui_fields_match"] is True
        assert imported["ui_error_count"] == 0
        assert imported["recovered_after_unknown"] is unknown_response
        stats = imported["staging_stats"]
        assert stats["created_records"] == 1, stats
        assert stats["duplicate_requests"] == 1, stats
        assert stats["save_requests"] == 2, stats
        assert stats["http_404"] == 0, stats
        assert stats["external_side_effects"] == 0
        assert stats["fcm_enabled"] is False and stats["mail_enabled"] is False
        assert stats["google_calendar_enabled"] is False and stats["production_myclio_enabled"] is False

        for secret in (CLIENT_1, CLIENT_2, CLIENT_3, STAFF_1, STAFF_2, STAFF_3, STAFF_4, PHONE,
                       "record-abc-001", "record-abc-002", "record-abc-003", "record-abc-004", SERVICE_3):
            assert secret not in public_raw, secret

        records = local["pages"][0]["records"]
        assert len(records) == 4
        assert records[0]["start"] == "12:00" and records[0]["end"] == "13:00"
        assert records[1]["start"] == "15:00" and records[1]["end"] == "15:30"
        assert records[2]["start"] == "16:00" and records[2]["end"] == "18:00"
        assert records[2]["end_source"] == "merged_start_plus_duration", records[2]
        assert records[3]["start"] == "10:00" and records[3]["end"] == "11:00"
        assert records[0]["review_required"] is False
        assert records[2]["review_required"] is False, records[2]
        assert "ambiguous_duration" not in records[0]["review_reasons"]
        assert "ambiguous_duration" not in records[2]["review_reasons"]
        assert records[2]["service"] == SERVICE_3 and records[2]["staff"] == STAFF_3
        assert local["staging_import"]["plan"]["source_id"] == "record-abc-003"
        assert local["staging_import"]["plan"]["payload"]["client"] == CLIENT_3
        assert local["staging_import"]["initial_result"].get("recovered_after_unknown", False) is unknown_response
        if unknown_response:
            assert local["staging_import"]["initial_result"]["retry_sent"] is False
        assert local["staging_import"]["ui_read_back"]["console_and_resource_errors"] == 0
        screenshots = list(output.glob("myclio-ui-readback-*.png"))
        assert screenshots
        evidence_dir = os.environ.get("MYCLIO_TEST_EVIDENCE_DIR")
        if evidence_dir:
            evidence = Path(evidence_dir)
            evidence.mkdir(parents=True, exist_ok=True)
            shutil.copy2(screenshots[0], evidence / ("unknown-recovery.png" if unknown_response else "normal.png"))
            shutil.copy2(local_path, evidence / ("unknown-recovery.json" if unknown_response else "normal.json"))
        assert not list(output.glob("*.csv"))

        storage = data / "myclio-staging"
        bookings = json.loads((storage / "bookings.json").read_text(encoding="utf-8"))
        ledger = json.loads((storage / "import-ledger.json").read_text(encoding="utf-8"))
        assert bookings["version"] == 1 and bookings["seq"] == 1
        assert len(bookings["items"]) == 1
        assert bookings["items"][0]["id"] == "b1"
        assert bookings["items"][0]["external_id"] == "record-abc-003"
        assert bookings["items"][0]["amount"] is None
        assert bookings["items"][0]["pay"] is None
        assert bookings["items"][0]["reward"] is None
        assert ledger["items"]["record-abc-003"]["internal_id"] == "b1"

        deadline = time.time() + 3
        while time.time() < deadline and len([x for x in Handler.events if x.startswith("name=escape")]) < 4:
            time.sleep(0.1)
        opens = sorted(x for x in Handler.events if x.startswith("name=open"))
        escapes = sorted(x for x in Handler.events if x.startswith("name=escape"))
        assert len(opens) == 4, Handler.events
        assert len(escapes) == 4, Handler.events
        assert not any(x == "name=save" for x in Handler.events), Handler.events
        label = "UNKNOWN_RECOVERY" if unknown_response else "NORMAL"
        print(f"TWO_TAB_V4_{label}_PASS: 2 tabs, 4 DIKIDI reads, 4 Escape, 0 DIKIDI saves, 1 MYCLIO staging create, read-back, UI match, duplicate blocked, 0 side effects")


def main() -> None:
    program_source = (ROOT / "src" / "Program.cs").read_text(encoding="utf-8")
    for forbidden in ("document.cookie", "localStorage", "sessionStorage", "fetch(", "XMLHttpRequest", ".submit("):
        assert forbidden not in program_source, forbidden
    assert program_source.count("node.click();") == 1
    chrome = sorted(glob.glob("/opt/ms-playwright/chromium-*/chrome-linux64/chrome"))[-1]
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run_case(server, chrome, unknown_response=False)
        run_case(server, chrome, unknown_response=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
