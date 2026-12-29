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
DLL = ROOT / "src" / "bin" / "Release" / "net8.0" / "MYCLIO-DIKIDI-TwoTab.dll"
CLIENT_1 = "ТЕСТ КЛИЕНТ ПЕРВЫЙ — НЕ ПЕРЕДАВАТЬ"
CLIENT_2 = "ТЕСТ КЛИЕНТ ВТОРОЙ — НЕ ПЕРЕДАВАТЬ"
CLIENT_3 = "ТЕСТ КЛИЕНТ ТРЕТИЙ — НЕ ПЕРЕДАВАТЬ"
STAFF_2 = "ТЕСТ МАСТЕР ВТОРОЙ — НЕ ПЕРЕДАВАТЬ"
STAFF_4 = "ТЕСТ МАСТЕР ЧЕТВЁРТЫЙ — НЕ ПЕРЕДАВАТЬ"
PHONE = "+79998887766"
SERVICE = "Маникюр комплекс аппаратный сухой (снятие, выравнивание, маникюр, покрытие)"
HTML = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Journal mock 22</title><link rel="icon" href="data:,"></head><body>
<button class="journal458-calendar-date">Вт, 22 декабря 2026</button>
<div class="journal458-record booking-card" data-record-id="record-abc-001" onclick="openRecord('record-abc-001')">
  <div class="time">12:00–13:00</div><div>{CLIENT_1}</div><div class="record-service">{SERVICE}</div>
  <span data-record-id="record-abc-001">12:00</span>
</div>
<div class="journal458-record booking-card" data-record-id="record-abc-002" onclick="openRecord('record-abc-002')">
  <div class="time">15:00 · 30 мин · Отменена</div><div>{CLIENT_2}</div><div class="record-service">Тестовая услуга Б</div>
</div>
<div class="journal458-record online" data-record-id="record-abc-003" onclick="openRecord('record-abc-003')">
  <div class="time">16:00</div><div>{CLIENT_3}</div><div class="record-service">{SERVICE}</div>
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
  <div class="price">1000 ₽</div><button type="button" onclick="saveRecord()">Сохранить</button>
</div>
<script>
const details = {{
  'record-abc-001': {{client: {json.dumps(CLIENT_1)}, phone: {json.dumps(PHONE)}, staff: 'Дарья', service: {json.dumps(SERVICE)}, date: '22.12.2026', time: '12:00', duration: '', status: 'Запланирована', audit: 'Добавлена 6 дек 2026 12:50'}},
  'record-abc-002': {{client: {json.dumps(CLIENT_2)}, phone: '', staff: {json.dumps(STAFF_2)}, service: 'Тестовая услуга Б', date: '22.12.2026', time: '15:00', duration: '30 мин', status: 'Отменена', audit: ''}},
  'record-abc-003': {{client: {json.dumps(CLIENT_3)}, phone: '', staff: 'Дарья', service: {json.dumps(SERVICE + ' 2 ч 0 %')}, date: '22.12.2026', time: '', duration: '2 ч', status: '', audit: 'Добавлена 19 дек 2026 12:28'}},
  'record-abc-004': {{client: '', phone: '', staff: {json.dumps(STAFF_4)}, service: '', date: '22.12.2026', time: '10:00', duration: '1 час', status: 'Занять время', audit: 'Добавлена 21 дек 2026 11:39'}}
}};
function emit(name) {{ fetch('/__test_event?name=' + encodeURIComponent(name)).catch(() => {{}}); }}
const openCounts = {{}};
window.detailStress = false;
function openRecord(id) {{
  emit('open:' + id);openCounts[id] = (openCounts[id] || 0) + 1;
  if (window.detailStress && id === 'record-abc-001' && openCounts[id] === 1) return;
  if (window.detailStress && id === 'record-abc-003' && openCounts[id] === 1) {{ setTimeout(() => showRecord(id), 4500); return; }}
  showRecord(id);
}}
function showRecord(id) {{
  const value = details[id];const dialog = document.getElementById('record-dialog');
  dialog.setAttribute('data-record-id', id);
  for (const field of ['client', 'phone', 'staff', 'service']) document.getElementById('dialog-' + field).value = value[field];
  for (const field of ['date', 'time', 'duration', 'status', 'audit']) document.getElementById('dialog-' + field).textContent = value[field];
  document.getElementById('client-extra').style.display = id === 'record-abc-003' ? 'block' : 'none';
  dialog.style.visibility = 'visible';
}}
document.addEventListener('keydown', event => {{
  if (event.key !== 'Escape') return;const dialog = document.getElementById('record-dialog');
  if (dialog.style.visibility !== 'visible') return;
  if (document.visibilityState !== 'visible') return;
  setTimeout(() => {{
    emit('escape:' + dialog.getAttribute('data-record-id'));dialog.style.visibility = 'hidden';dialog.setAttribute('data-record-id', '');
  }}, 650);
}});
function saveRecord() {{ emit('save'); }}
</script></body></html>""".encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    events: list[str] = []
    detail_stress: bool = False
    def log_message(self, *args):
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/__test_event":
            self.events.append(parsed.query)
            self.send_response(204)
            self.end_headers()
            return
        body = HTML.replace(b"window.detailStress = false;", b"window.detailStress = true;") if self.detail_stress else HTML
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def invoke(server: ThreadingHTTPServer, chrome: str, output: Path, data: Path, *,
           select: int = 2, confirm: str | None = None, unknown: bool = False, occupied: bool = False,
           mutate: bool = False) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.pop("MYCLIO_BRIDGE_MODE", None)
    env.update({
        "MYCLIO_POC_ALLOW_LOOPBACK": "1", "MYCLIO_POC_HEADLESS": "1", "MYCLIO_POC_NO_PAUSE": "1",
        "MYCLIO_POC_CHROME_PATH": chrome, "MYCLIO_POC_START_URL": f"http://127.0.0.1:{server.server_port}/journal",
        "MYCLIO_POC_OUTPUT_DIR": str(output), "MYCLIO_DATA_DIR": str(data), "MYCLIO_TEST_SELECT": str(select),
    })
    if confirm is not None:
        env["MYCLIO_TEST_CONFIRM"] = confirm
    else:
        env.pop("MYCLIO_TEST_CONFIRM", None)
    if unknown:
        env["MYCLIO_STAGE_DROP_SAVE_RESPONSE_ONCE"] = "1"
    else:
        env.pop("MYCLIO_STAGE_DROP_SAVE_RESPONSE_ONCE", None)
    if mutate:
        env["MYCLIO_TEST_MUTATE_AFTER_CONFIRM"] = "1"
    else:
        env.pop("MYCLIO_TEST_MUTATE_AFTER_CONFIRM", None)
    if occupied:
        storage = data / "myclio-staging"
        storage.mkdir(parents=True, exist_ok=True)
        (storage / "bookings.json").write_text(json.dumps({
            "version": 7, "seq": 90,
            "items": [{"id": "b90", "v": 7, "date": "2026-12-22", "start": "09:00", "end": "10:00",
                       "client": "СИНТЕТИЧЕСКАЯ ПОСТОРОННЯЯ ЗАПИСЬ", "phone": "", "dir": "Тест", "service": "Тест",
                       "services": ["Тест"], "spec": "Тест", "comment": "Не мост", "done": 0,
                       "amount": None, "pay": None, "reward": None, "state": ""}]
        }, ensure_ascii=False), encoding="utf-8")
    return subprocess.run(["dotnet", str(DLL)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=150)


def reports(output: Path):
    public_path = next(output.glob("dikidi-scan-summary-*.json"))
    local_path = next(output.glob("dikidi-existing-records-*.json"))
    public_raw = public_path.read_text(encoding="utf-8")
    text_raw = next(output.glob("dikidi-scan-summary-*.txt")).read_text(encoding="utf-8")
    return (json.loads(public_raw), json.loads(local_path.read_text(encoding="utf-8")),
            public_raw, text_raw, local_path)


def assert_no_public_values(public_raw: str, text_raw: str):
    for secret in (CLIENT_1, CLIENT_2, CLIENT_3, STAFF_2, STAFF_4, "Дарья", PHONE, SERVICE,
                   "record-abc-001", "record-abc-002", "record-abc-003", "record-abc-004"):
        assert secret not in public_raw, secret
        assert secret not in text_raw, secret


def assert_success(output: Path, data: Path, *, unknown: bool = False, repeat: bool = False, stress: bool = False, evidence_name: str | None = None):
    public, local, public_raw, text_raw, local_path = reports(output)
    assert public["version"] == "6.2"
    assert public["result"] == "PASS", public
    assert public["mode"] == "PRODUCTION_WORKFLOW_SELF_TEST"
    assert public["target_date"] == "2026-12-22"
    assert public["writes_to_dikidi"] is False
    assert public["writes_to_myclio_production"] is False
    assert public["writes_to_myclio_staging"] is (not repeat)
    assert public["browser"]["same_browser_instance"] is True
    assert public["browser"]["myclio_tab_open"] is True
    assert public["browser"]["dikidi_tab_open"] is True
    page = public["pages"][0]
    assert page["record_count"] == 4
    assert page["records_with_source_id"] == 4
    assert page["duplicate_dom_nodes_removed"] == 1
    assert page["details_records_read"] == 4
    assert page["details_escape_completed"] == 4
    assert page["details_failures"] == 0
    assert page["repeat_scan"]["same_ids"] is True
    assert page["repeat_scan"]["same_normalized_records"] is True

    imported = public["production_import"]
    assert imported["status"] == "PASS"
    assert imported["myclio_control"] == "VISIBLE_UI_ONLY"
    assert imported["auth_material_read_by_bridge"] is False
    assert imported["mapping_kind"] == "exact_catalog"
    assert imported["internal_id"] == "b1", public
    assert imported["write_confirmed"] is True
    assert imported["write_attempted"] is (not repeat)
    assert imported["created_now"] is (not unknown and not repeat)
    assert imported["recovered_after_unknown"] is unknown
    assert imported["ui_prefill_fields_match"] is True
    assert imported["saved_before_confirmation"] is False
    assert imported["form_recheck_fields_match"] is True
    assert imported["read_back_fields_match"] is True
    assert imported["duplicate_recognized"] is True
    assert imported["same_internal_id"] is True
    assert imported["second_save_sent"] is False
    assert imported["matching_source_marker_count"] == 1
    assert imported["target_day_existing_before"] == (1 if repeat else 0)
    assert imported["target_day_existing_after"] == 1
    assert imported["ui_card_found"] is True and imported["ui_fields_match"] is True
    assert imported["ui_error_count"] == 0
    stats = imported["staging_stats"]
    assert stats["save_requests"] == (0 if repeat else 1), stats
    assert stats["created_records"] == (0 if repeat else 1), stats
    assert stats["duplicate_requests"] == 0, stats
    assert stats["http_404"] == 0, stats
    assert stats["external_side_effects"] == 0
    assert stats["fcm_enabled"] is False and stats["mail_enabled"] is False
    assert stats["google_calendar_enabled"] is False and stats["production_myclio_enabled"] is False
    assert_no_public_values(public_raw, text_raw)

    records = local["pages"][0]["records"]
    assert len(records) == 4
    assert records[0]["date"] == "2026-12-22"
    assert records[2]["start"] == "16:00" and records[2]["end"] == "18:00"
    assert records[2]["end_source"] == "merged_start_plus_duration", records[2]
    assert records[2]["review_required"] is False
    assert "ambiguous_duration" not in records[2]["review_reasons"]
    assert all(record["details_read"] is True for record in records)
    if stress:
        assert records[0]["details_open_attempts"] == 2, records[0]
        assert records[2]["details_open_attempts"] == 1, records[2]
    full_import = local["production_import"]
    assert full_import["myclio_control"] == "VISIBLE_UI_ONLY"
    assert full_import["auth_material_read_by_bridge"] is False
    assert full_import["eligible_count"] == 2
    assert full_import["selectable_count"] == (1 if repeat else 2)
    assert full_import["plan"]["source_id"] == "record-abc-003", full_import["plan"]
    assert full_import["plan"]["payload"]["client"] == CLIENT_3
    assert full_import["plan"]["payload"]["date"] == "2026-12-22"
    assert full_import["plan"]["payload"]["comment"] == "DIKIDI ID: record-abc-003 · контролируемый перенос 22.12.2026"
    assert full_import["initial_result"].get("recovered_after_unknown", False) is unknown
    if not repeat:
        assert full_import["initial_result"]["save_button_clicks"] == 1
        assert full_import["initial_result"]["retry_sent"] is False
    if unknown:
        assert full_import["initial_result"]["retry_sent"] is False
    if repeat:
        assert full_import["initial_result"]["duplicate"] is True

    storage = data / "myclio-staging"
    bookings = json.loads((storage / "bookings.json").read_text(encoding="utf-8"))
    ledger = json.loads((data / "production-import-ledger.json").read_text(encoding="utf-8"))
    assert bookings["version"] == 1 and bookings["seq"] == 1
    assert len(bookings["items"]) == 1
    assert bookings["items"][0]["id"] == "b1"
    assert bookings["items"][0]["comment"] == "DIKIDI ID: record-abc-003 · контролируемый перенос 22.12.2026"
    assert bookings["items"][0]["amount"] is None
    assert bookings["items"][0]["pay"] is None
    assert bookings["items"][0]["reward"] is None
    assert ledger["items"]["record-abc-003"]["internal_id"] == "b1"
    screenshots = list(output.glob("myclio-production-ui-readback-*.png"))
    assert screenshots
    if evidence_name and os.environ.get("MYCLIO_TEST_EVIDENCE_DIR"):
        evidence = Path(os.environ["MYCLIO_TEST_EVIDENCE_DIR"])
        evidence.mkdir(parents=True, exist_ok=True)
        shutil.copy2(screenshots[0], evidence / f"{evidence_name}.png")
        shutil.copy2(local_path, evidence / f"{evidence_name}.json")
    assert not list(output.glob("*.csv"))


def assert_dikidi_read_only(expected_opens: int = 4):
    deadline = time.time() + 3
    while time.time() < deadline and len([x for x in Handler.events if x.startswith("name=escape")]) < 4:
        time.sleep(0.1)
    opens = [x for x in Handler.events if x.startswith("name=open")]
    escapes = [x for x in Handler.events if x.startswith("name=escape")]
    assert len(opens) == expected_opens, Handler.events
    assert len(escapes) == 4, Handler.events
    assert not any(x == "name=save" for x in Handler.events), Handler.events


def assert_cancel(output: Path, data: Path, *, wrong_confirmation: bool):
    public, local, public_raw, text_raw, _ = reports(output)
    assert public["result"] == "CANCELED", public
    imported = public["production_import"]
    assert imported["status"] == "CANCELED_BY_USER"
    assert imported["write_confirmed"] is False
    assert imported["write_attempted"] is False
    assert imported["staging_stats"]["save_requests"] == 0
    assert imported["staging_stats"]["created_records"] == 0
    assert imported["staging_stats"]["external_side_effects"] == 0
    assert imported["ui_prefill_fields_match"] is wrong_confirmation
    assert not (data / "production-import-ledger.json").exists()
    assert_no_public_values(public_raw, text_raw)


def assert_occupied(output: Path):
    public, local, public_raw, text_raw, _ = reports(output)
    assert public["result"] == "FAIL", public
    assert public["error_type"] == "InvalidOperationException"
    imported = public["production_import"]
    assert imported["status"] == "FAIL"
    assert imported["target_day_existing_before"] == 1
    assert imported["write_confirmed"] is False
    assert imported["write_attempted"] is False
    assert imported["staging_stats"]["save_requests"] == 0
    assert imported["staging_stats"]["created_records"] == 0
    assert_no_public_values(public_raw, text_raw)


def assert_mutation_blocked(output: Path):
    public, local, public_raw, text_raw, _ = reports(output)
    assert public["result"] == "FAIL", public
    assert public["error_type"] == "InvalidOperationException"
    imported = public["production_import"]
    assert imported["status"] == "FAIL"
    assert imported["ui_prefill_fields_match"] is True
    assert imported["write_confirmed"] is True
    assert imported["write_attempted"] is False
    assert imported["staging_stats"]["save_requests"] == 0
    assert imported["staging_stats"]["created_records"] == 0
    assert_no_public_values(public_raw, text_raw)


def main() -> None:
    program_source = (ROOT / "src" / "Program.cs").read_text(encoding="utf-8")
    production_source = (ROOT / "src" / "ProductionBridge.cs").read_text(encoding="utf-8")
    for forbidden in ("document.cookie", "localStorage", "sessionStorage", "fetch(", "XMLHttpRequest", ".submit("):
        assert forbidden not in program_source, forbidden
    assert program_source.count("node.click();") == 1
    assert "await cdp.BringToFrontAsync();" in program_source
    assert "closePoll < 20" in program_source
    assert "openAttempt < 2" in program_source
    assert "readPoll < 40" in program_source
    html_text = HTML.decode("utf-8")
    assert "document.visibilityState !== 'visible'" in html_text
    assert "}, 650);" in html_text
    for forbidden in ("document.cookie", "localStorage", "sessionStorage"):
        assert forbidden not in production_source, forbidden
    assert 'private const string TargetDate = "2026-12-22"' in production_source
    assert 'private const string ConfirmPhrase = "ПЕРЕНЕСТИ 22"' in production_source
    assert 'https://myclio.ru/admin/index.php?p=salon' in production_source
    for forbidden in ("data-token", "X-Token", "api/manage.php", "GetStateAsync", "PostImportAsync"):
        assert forbidden not in production_source, forbidden
    staging_html = (ROOT / "src" / "staging" / "app" / "manage.html").read_text(encoding="utf-8")
    assert "removeAttribute('data-token')" in staging_html
    assert "VISIBLE_UI_ONLY" in production_source
    assert production_source.count("save.click();") == 1
    assert "retry_sent" in production_source
    chrome = sorted(glob.glob("/opt/ms-playwright/chromium-*/chrome-linux64/chrome"))[-1]
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            Handler.events.clear()
            Handler.detail_stress = True
            output, data = root / "normal-out", root / "normal-data"
            result = invoke(server, chrome, output, data, select=2)
            Handler.detail_stress = False
            assert result.returncode == 0, f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
            assert_success(output, data, stress=True, evidence_name="production-normal")
            assert_dikidi_read_only(expected_opens=5)
            print("PRODUCTION22_V62_SELECT_SECOND_PASS: delayed card plus one controlled reopen, user-selected record 2, one save, read-back, no duplicate")

            Handler.events.clear()
            output, data = root / "unknown-out", root / "unknown-data"
            result = invoke(server, chrome, output, data, select=2, unknown=True)
            assert result.returncode == 0, f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
            assert_success(output, data, unknown=True, evidence_name="production-unknown")
            assert_dikidi_read_only()
            print("PRODUCTION22_V62_UNKNOWN_RECOVERY_PASS: one save, read-back recovery, retry not sent")

            Handler.events.clear()
            output, data = root / "cancel-out", root / "cancel-data"
            result = invoke(server, chrome, output, data, select=0)
            assert result.returncode == 0, result.stdout + result.stderr
            assert_cancel(output, data, wrong_confirmation=False)
            assert_dikidi_read_only()
            print("PRODUCTION22_V62_CANCEL_SELECTION_PASS: zero MYCLIO saves")

            Handler.events.clear()
            output, data = root / "wrong-confirm-out", root / "wrong-confirm-data"
            result = invoke(server, chrome, output, data, select=2, confirm="НЕТ")
            assert result.returncode == 0, result.stdout + result.stderr
            assert_cancel(output, data, wrong_confirmation=True)
            assert_dikidi_read_only()
            print("PRODUCTION22_V62_WRONG_CONFIRMATION_PASS: UI prefilled but zero MYCLIO saves")

            Handler.events.clear()
            output, data = root / "occupied-out", root / "occupied-data"
            result = invoke(server, chrome, output, data, select=2, occupied=True)
            assert result.returncode == 1, result.stdout + result.stderr
            assert_occupied(output)
            assert_dikidi_read_only()
            print("PRODUCTION22_V62_OCCUPIED_DAY_GUARD_PASS: pre-existing record blocks import, zero saves")

            Handler.events.clear()
            output, data = root / "mutation-out", root / "mutation-data"
            result = invoke(server, chrome, output, data, select=2, mutate=True)
            assert result.returncode == 1, result.stdout + result.stderr
            assert_mutation_blocked(output)
            assert_dikidi_read_only()
            print("PRODUCTION22_V62_MANUAL_MUTATION_GUARD_PASS: changed form blocks save after confirmation")

            output, data = root / "repeat-first-out", root / "repeat-data"
            Handler.events.clear()
            first = invoke(server, chrome, output, data, select=2)
            assert first.returncode == 0, first.stdout + first.stderr
            assert_success(output, data)
            assert_dikidi_read_only()

            second_output = root / "repeat-second-out"
            Handler.events.clear()
            second = invoke(server, chrome, second_output, data, select=1)
            assert second.returncode == 0, second.stdout + second.stderr
            assert_success(second_output, data, repeat=True)
            assert_dikidi_read_only()
            print("PRODUCTION22_V62_REPEAT_RUN_PASS: existing DIKIDI ID reused, second run sends zero saves")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
