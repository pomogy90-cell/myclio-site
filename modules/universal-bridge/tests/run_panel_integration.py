#!/usr/bin/env python3
from __future__ import annotations

import glob
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DLL = ROOT / "src" / "bin" / "Release" / "net8.0" / "MYCLIO-DIKIDI-TwoTab.dll"
EVIDENCE = Path(os.environ.get("MYCLIO_TEST_EVIDENCE_DIR", str(ROOT / "test-evidence-v73")))
EVIDENCE.mkdir(parents=True, exist_ok=True)
SPEC = importlib.util.spec_from_file_location("production22", ROOT / "tests" / "run_production22_integration.py")
assert SPEC and SPEC.loader
base = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(base)

NORMAL_NOW = "2026-12-22T06:00:00Z"
DUPLICATE_NOW = "2026-12-24T07:15:00Z"
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def rec(source_id, date, start, duration=60, client=None, phone=base.PHONE, service=base.SERVICE,
        staff="Дарья", status="planned", kind="booking"):
    return {"source_id": source_id, "date": date, "start": start, "duration": duration,
            "client": client or f"ТЕСТ {source_id} — НЕ ПЕРЕДАВАТЬ", "phone": phone,
            "service": service, "staff": staff, "status": status, "kind": kind}


def normal_records(date):
    if date == "2026-12-22":
        return [
            rec("record-abc-001", date, "12:00", client=base.CLIENT_1),
            rec("record-abc-002", date, "15:00", 30, base.CLIENT_2, "", "Тестовая услуга Б", base.STAFF_2, "canceled"),
            rec("record-abc-003", date, "16:00", 120, base.CLIENT_3, ""),
            rec("record-abc-004", date, "10:00", 60, "", "", "", "Дарья", "planned", "time_block"),
        ]
    if date == "2026-12-23":
        return [rec("record-abc-005", date, "10:00", client="ТЕСТ КЛИЕНТ ПЯТЫЙ — НЕ ПЕРЕДАВАТЬ")]
    return []


def duplicate_records(date):
    rows = [
        rec("new-1", "2026-12-25", "11:00", client="ТЕСТ НОВЫЙ", phone="+79990000001"),
        rec("linked-1", "2026-12-25", "12:00", client="ТЕСТ СВЯЗАННЫЙ", phone="+79990000002"),
        rec("tech-1", "2026-12-26", "13:00", client="ТЕСТ ТЕХНИЧЕСКИЙ ДУБЛЬ", phone="+79990000003"),
        rec("possible-1", "2026-12-27", "14:00", client="ТЕСТ ВОЗМОЖНОЕ СОВПАДЕНИЕ", phone="+79990000004"),
        rec("conflict-1", "2026-12-28", "15:00", client="ТЕСТ КОНФЛИКТ ПОЛЕЙ", phone="+79990000005"),
        rec("time-a", "2026-12-29", "10:00", client="ТЕСТ ОДНОВРЕМЕННЫЙ A", phone="+79990000006"),
        rec("time-b", "2026-12-29", "10:00", client="ТЕСТ ОДНОВРЕМЕННЫЙ B", phone="+79990000007"),
        rec("outside-before", "2026-12-24", "10:00", client="ТЕСТ ДО НАЧАЛА ОКНА", phone="+79990000008"),
        rec("outside-end", "2026-12-31", "10:15", client="ТЕСТ НА ГРАНИЦЕ КОНЦА", phone="+79990000009"),
    ]
    return [x for x in rows if x["date"] == date]


def journal_html(date, records):
    parsed = datetime.strptime(date, "%Y-%m-%d")
    label = f"{WEEKDAYS[parsed.weekday()]}, {parsed.day} {MONTHS[parsed.month - 1]} {parsed.year}"
    details = {}
    cards = []
    for row in records:
        source_id = row["source_id"]
        start_parts = [int(x) for x in row["start"].split(":")]
        end_minutes = start_parts[0] * 60 + start_parts[1] + row["duration"]
        end = f"{end_minutes // 60:02d}:{end_minutes % 60:02d}"
        status_text = {"planned": "Запланирована", "canceled": "Отменена", "noshow": "Не пришёл", "done": "Завершена"}[row["status"]]
        if row["kind"] == "time_block":
            status_text = "Занять время"
        details[source_id] = {"client": row["client"], "phone": row["phone"], "staff": row["staff"], "service": row["service"],
                              "date": f"{parsed.day:02d}.{parsed.month:02d}.{parsed.year}", "time": row["start"],
                              "duration": f"{row['duration'] // 60} ч" if row["duration"] % 60 == 0 else f"{row['duration']} мин",
                              "status": status_text, "audit": "Добавлена 19 дек 2026 12:28"}
        css = "reservation" if row["kind"] == "time_block" else "booking-card"
        time_text = f"{row['start']}–{end}" if row["source_id"] != "record-abc-003" else row["start"]
        if row["status"] == "canceled": time_text += " · Отменена"
        cards.append(f'''<div class="journal458-record {css}" data-record-id="{source_id}" onclick="openRecord('{source_id}')">
          <div class="time">{time_text}</div><div>{row['client']}</div><div class="record-service">{row['service']}</div>
        </div>''')
    picker_days = []
    picker_date = datetime(2026, 12, 1)
    while picker_date <= datetime(2027, 1, 31):
        iso = picker_date.strftime("%Y-%m-%d")
        picker_days.append(f'<button type="button" data-date="{iso}" onclick="selectJournalDate(\'{iso}\')">{picker_date.day}</button>')
        picker_date += timedelta(days=1)
    template = '''<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Journal rolling mock</title><link rel="icon" href="data:,"></head><body>
    <button class="journal458-calendar-date" type="button" onclick="toggleDatePicker()">__LABEL__</button>
    <div id="journal-date-picker" style="display:none;position:fixed;left:10px;top:50px;z-index:4;background:white;color:black;padding:12px;max-height:70vh;overflow:auto">__DATE_PICKER__</div>
    <button id="journal-add" type="button" onclick="openCreate()">+</button>
    <form id="journal-create-form" onsubmit="return false" style="display:none;position:fixed;inset:8%;z-index:5;background:white;color:black;padding:20px;overflow:auto">
      <h2>Новая запись DIKIDI · стенд</h2>
      <label for="dc-date">Дата</label><input id="dc-date" name="date" required>
      <label for="dc-start">Начало</label><input id="dc-start" name="start" required>
      <label for="dc-end">Окончание</label><input id="dc-end" name="end" required>
      <label for="dc-client">Клиент</label><input id="dc-client" name="client" required>
      <label for="dc-phone">Телефон</label><input id="dc-phone" name="phone" type="tel">
      <label for="dc-service">Услуга</label><select id="dc-service" name="service" required><option value=""></option><option value="__SERVICE_VALUE__">__SERVICE_VALUE__</option></select>
      <label for="dc-staff">Мастер</label><select id="dc-staff" name="staff" required><option value=""></option><option value="Дарья">Дарья</option><option value="__STAFF_2_VALUE__">__STAFF_2_VALUE__</option></select>
      <label for="dc-comment">Комментарий</label><textarea id="dc-comment" name="comment"></textarea>
      <button id="dc-save" type="button" onclick="createRecord()">Сохранить</button>
    </form>
    __CARDS__
    <div id="record-dialog" class="modal" role="dialog" aria-modal="true" data-record-id="" style="display:block;position:fixed;inset:5%;background:white;visibility:hidden">
      <label for="dialog-client">Клиент</label><input id="dialog-client" name="client" value="">
      <div id="client-extra" style="display:none"><label>Клиент</label><span>i История записей</span></div>
      <label for="dialog-phone">Телефон</label><input id="dialog-phone" name="phone" value="">
      <label for="dialog-staff">Мастер</label><input id="dialog-staff" name="staff" value="">
      <label for="dialog-service">Услуга</label><input id="dialog-service" name="service" value="">
      <label for="dialog-time">Время</label><div id="dialog-time"></div><label for="dialog-duration">Длительность</label><div id="dialog-duration"></div>
      <div id="dialog-date"></div><div id="dialog-status"></div><div id="dialog-audit"></div>
      <button type="button">Пришёл</button><button type="button">Не пришёл</button><div class="price">1000 ₽</div>
      <button type="button" onclick="saveRecord()">Сохранить</button>
    </div>
    <script>
    const details = __DETAILS__;
    const currentDate = '__DATE__'; const currentDateDots = '__DATE_DOTS__';
    window.transportRetry = false;
    function emit(name) { fetch('/__test_event?name=' + encodeURIComponent(name)).catch(() => {}); }
    function toggleDatePicker() {
      const picker = document.getElementById('journal-date-picker');
      picker.style.display = picker.style.display === 'none' ? 'block' : 'none';
    }
    function selectJournalDate(date) { emit('select-date:' + date); location.href = '/journal?date=' + encodeURIComponent(date); }
    function openCreate() {
      const form = document.getElementById('journal-create-form'); form.reset(); form.style.display = 'block';
      document.getElementById('journal-add').style.display = 'none';
      document.getElementById('dc-date').value = currentDate; document.getElementById('dc-save').disabled = false;
    }
    function appendCreated(row, closeForm) {
      details[row.source_id] = {client:row.client,phone:row.phone,staff:row.staff,service:row.service,date:currentDateDots,time:row.start,
        duration:(row.duration % 60 === 0 ? (row.duration / 60) + ' ч' : row.duration + ' мин'),status:'Запланирована',audit:'Создана видимой формой стенда'};
      const card = document.createElement('div'); card.className = 'journal458-record booking-card'; card.dataset.recordId = row.source_id;
      card.onclick = () => openRecord(row.source_id);
      const minutes = Number(row.start.slice(0,2)) * 60 + Number(row.start.slice(3)) + Number(row.duration);
      const end = String(Math.floor(minutes / 60)).padStart(2,'0') + ':' + String(minutes % 60).padStart(2,'0');
      const time = document.createElement('div'); time.className = 'time'; time.textContent = row.start + '–' + end; card.appendChild(time);
      const client = document.createElement('div'); client.textContent = row.client; card.appendChild(client);
      const service = document.createElement('div'); service.className = 'record-service'; service.textContent = row.service; card.appendChild(service);
      document.body.insertBefore(card, document.getElementById('record-dialog'));
      if (closeForm) { document.getElementById('journal-create-form').style.display = 'none'; document.getElementById('journal-add').style.display = 'inline-block'; }
    }
    function createRecord() {
      const save = document.getElementById('dc-save'); if (save.disabled) return; save.disabled = true; emit('create-save');
      const value = id => document.getElementById(id).value;
      const payload = {date:value('dc-date'),start:value('dc-start'),end:value('dc-end'),client:value('dc-client'),phone:value('dc-phone'),service:value('dc-service'),staff:value('dc-staff'),comment:value('dc-comment')};
      fetch('/__test_create', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
        .then(async response => { const result = await response.json(); if (!response.ok || !result.ok) throw Error(result.error || 'create failed'); appendCreated(result.record, true); })
        .catch(() => {
          if (window.transportRetry) {
            setTimeout(() => {
              fetch('/__test_create', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
                .then(async response => { const result = await response.json(); if (response.ok && result.ok) appendCreated(result.record, true); })
                .catch(() => {});
            }, 900);
          }
          let tries = 0; const timer = setInterval(() => {
            tries += 1; if (tries > 30) { clearInterval(timer); return; }
            fetch('/__test_created?date=' + encodeURIComponent(currentDate)).then(response => response.json()).then(result => {
              const created = (result.records || []).find(row => !details[row.source_id] && row.client === payload.client && row.start === payload.start);
              if (created) { clearInterval(timer); appendCreated(created, false); }
            }).catch(() => {});
          }, 150);
        });
    }
    const openCounts = {}; window.detailStress = false; window.detailHardFailure = false;
    function openRecord(id) {
      emit('open:' + id); openCounts[id] = (openCounts[id] || 0) + 1;
      if (window.detailHardFailure && (id === 'record-abc-001' || id === 'd-new-1')) return;
      if (window.detailStress && id === 'record-abc-001' && openCounts[id] === 1) return;
      if (window.detailStress && id === 'record-abc-003' && openCounts[id] === 1) { setTimeout(() => showRecord(id), 4500); return; }
      showRecord(id);
    }
    function showRecord(id) {
      const value = details[id]; const dialog = document.getElementById('record-dialog'); dialog.setAttribute('data-record-id', id);
      for (const field of ['client', 'phone', 'staff', 'service']) document.getElementById('dialog-' + field).value = value[field];
      for (const field of ['date', 'time', 'duration', 'status', 'audit']) document.getElementById('dialog-' + field).textContent = value[field];
      dialog.style.visibility = 'visible';
    }
    document.addEventListener('keydown', event => {
      if (event.key !== 'Escape') return; const dialog = document.getElementById('record-dialog');
      if (dialog.style.visibility !== 'visible' || document.visibilityState !== 'visible') return;
      setTimeout(() => { emit('escape:' + dialog.getAttribute('data-record-id')); dialog.style.visibility = 'hidden'; dialog.setAttribute('data-record-id', ''); }, 650);
    });
    function saveRecord() { emit('save'); }
    </script></body></html>'''
    return (template.replace("__LABEL__", label).replace("__CARDS__", "\n".join(cards)).replace("__DATE_PICKER__", "\n".join(picker_days))
            .replace("__DETAILS__", json.dumps(details, ensure_ascii=False))
            .replace("__DATE__", date).replace("__DATE_DOTS__", parsed.strftime("%d.%m.%Y"))
            .replace("__SERVICE_VALUE__", base.SERVICE).replace("__STAFF_2_VALUE__", base.STAFF_2)).encode("utf-8")


class PanelHandler(base.Handler):
    hard_failure = False
    fixture_mode = "normal"
    transfer_records = {}
    create_attempts = 0
    create_seq = 0
    drop_create_response_once = False
    transport_retry = False
    store_lock = threading.RLock()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/__test_create" or self.fixture_mode != "transfers":
            self.send_response(404); self.end_headers(); return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            for field in ("date", "start", "end", "client", "service", "staff"):
                assert isinstance(payload.get(field), str) and payload[field]
            start = datetime.strptime(payload["start"], "%H:%M")
            end = datetime.strptime(payload["end"], "%H:%M")
            duration = int((end - start).total_seconds() // 60)
            assert duration > 0
        except (ValueError, AssertionError, json.JSONDecodeError):
            self.send_response(422); self.end_headers(); return
        with self.store_lock:
            type(self).create_attempts += 1
            type(self).create_seq += 1
            row = rec(f"dikidi-created-{type(self).create_seq:03d}", payload["date"], payload["start"], duration,
                      payload["client"], payload.get("phone", ""), payload["service"], payload["staff"])
            type(self).transfer_records.setdefault(payload["date"], []).append(row)
            drop = type(self).drop_create_response_once
            type(self).drop_create_response_once = False
        if drop:
            # Ответ оборван уже после HTTP-заголовков: браузер знает, что запрос обработан,
            # но JS не получает тело. Это не инициирует собственный transport retry Chromium.
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "1"); self.send_header("Connection", "close"); self.end_headers()
            self.close_connection = True
            return
        body = json.dumps({"ok": True, "record": row}, ensure_ascii=False).encode("utf-8")
        self.send_response(200); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/__test_event":
            self.events.append(parsed.query)
            self.send_response(204); self.end_headers(); return
        if parsed.path == "/__test_created":
            date = parse_qs(parsed.query).get("date", [""])[0]
            with self.store_lock: rows = list(type(self).transfer_records.get(date, []))
            body = json.dumps({"ok": True, "records": rows}, ensure_ascii=False).encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        default_date = "2026-12-24" if self.fixture_mode == "duplicates" else "2026-12-22"
        date = parse_qs(parsed.query).get("date", [default_date])[0]
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            self.send_response(400); self.end_headers(); return
        self.events.append("journal:" + date)
        if self.fixture_mode == "normal": records = normal_records(date)
        elif self.fixture_mode == "duplicates": records = duplicate_records(date)
        else:
            with self.store_lock: records = list(type(self).transfer_records.get(date, []))
        body = journal_html(date, records)
        if self.detail_stress:
            body = body.replace(b"window.detailStress = false;", b"window.detailStress = true;")
        if self.hard_failure:
            body = body.replace(b"window.detailHardFailure = false;", b"window.detailHardFailure = true;")
        if self.transport_retry:
            body = body.replace(b"window.transportRetry = false;", b"window.transportRetry = true;")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)


def wait_until(predicate, timeout=60, message="condition"):
    deadline = time.time() + timeout; last = None
    while time.time() < deadline:
        try:
            last = predicate()
            if last: return last
        except Exception:
            pass
        time.sleep(.15)
    raise AssertionError(f"Timeout: {message}; last={last}")


class PanelApi:
    def __init__(self, url: str):
        self.url = url
        html = urllib.request.urlopen(url, timeout=5).read().decode("utf-8")
        self.key = re.search(r'name="myclio-panel-key" content="([0-9a-f]{32})"', html).group(1)

    def call(self, path="/api/state", body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(self.url.rstrip("/") + path, data=data, method="POST" if body is not None else "GET")
        request.add_header("X-Panel-Key", self.key); request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                raw = response.read()
                try:
                    return response.status, json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    stamp = f"{time.time_ns()}"
                    (EVIDENCE / f"invalid-api-json-{stamp}.bin").write_bytes(raw)
                    excerpt = raw.decode("utf-8", errors="backslashreplace")
                    (EVIDENCE / f"invalid-api-json-{stamp}.txt").write_text(
                        f"path={path}\nstatus={response.status}\nlength={len(raw)}\nerror={error!r}\n{excerpt}", encoding="utf-8")
                    raise AssertionError(f"Invalid panel JSON from {path}: {error}; raw response saved as {stamp}") from error
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def state(self):
        status, payload = self.call(); assert status == 200, payload; return payload

    def idle(self, codes, timeout=120):
        if isinstance(codes, str): codes = {codes}
        else: codes = set(codes)
        deadline = time.time() + timeout
        last_state = None
        while time.time() < deadline:
            last_state = self.state()
            if last_state["operation"]["code"] in codes and not last_state["operation"]["busy"]:
                return last_state
            if last_state["operation"]["code"] == "ERROR" and "ERROR" not in codes and not last_state["operation"]["busy"]:
                (EVIDENCE / "idle-error-state.json").write_text(json.dumps(last_state, ensure_ascii=False, indent=2), encoding="utf-8")
                try:
                    (EVIDENCE / "idle-error-report.json").write_text(json.dumps(report(last_state), ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass
                raise AssertionError(f"Unexpected ERROR: {last_state['operation']}")
            time.sleep(.15)
        if last_state:
            (EVIDENCE / "idle-timeout-state.json").write_text(json.dumps(last_state, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                local_report = report(last_state)
                (EVIDENCE / "idle-timeout-report.json").write_text(json.dumps(local_report, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
        raise AssertionError(f"Timeout: idle {codes}; last operation={last_state['operation'] if last_state else None}; selection={last_state['selection'] if last_state else None}")


def wait_state(api: PanelApi, predicate, message: str, timeout=40):
    def check():
        state = api.state()
        return state if not state["operation"]["busy"] and predicate(state) else None
    return wait_until(check, timeout, message)


WINDOWS_EXE = os.environ.get("MYCLIO_TEST_WINDOWS_EXE", "")
WINE = os.environ.get("MYCLIO_TEST_WINE", "/home/kimi/wine11/bin/wine")
WINESERVER = os.environ.get("MYCLIO_TEST_WINESERVER", "/home/kimi/wine11/bin/wineserver")
WINE_PREFIX_ROOT = Path(os.environ.get("MYCLIO_TEST_WINE_PREFIX_ROOT", "/home/kimi/wine-panel-prefixes"))
WINE_PREFIXES = {}


def windows_path(path: Path): return "Z:\\" + str(path.resolve()).replace("/", "\\")


def seed_duplicates(data: Path):
    storage = data / "myclio-staging"; storage.mkdir(parents=True, exist_ok=True)
    source_rows = {x["source_id"]: x for date in ["2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29"] for x in duplicate_records(date)}
    specs = [("b101", "linked-1", "linked-1", None), ("b102", "tech-1", "tech-1", None), ("b103", "tech-1", "tech-1", None),
             ("b104", "possible-1", None, None), ("b105", "conflict-1", "conflict-1", "+79991111111"),
             ("b106", "time-a", None, None)]
    items = []
    for internal_id, source_id, marker, phone_override in specs:
        row = dict(source_rows[source_id])
        if internal_id == "b106":
            row.update(client="ТЕСТ ДРУГОЙ КЛИЕНТ В ТО ЖЕ ВРЕМЯ", phone="+79997777777")
        start = [int(x) for x in row["start"].split(":")]
        end_total = start[0] * 60 + start[1] + row["duration"]
        items.append({"id": internal_id, "v": 1, "date": row["date"], "start": row["start"], "end": f"{end_total // 60:02d}:{end_total % 60:02d}",
                      "client": row["client"], "phone": phone_override or row["phone"], "dir": "Ногтевой сервис", "service": row["service"],
                      "services": [row["service"]], "spec": row["staff"],
                      "comment": f"DIKIDI ID: {marker} · контролируемый перенос · скользящие 7 дней" if marker else "Обычная запись MYCLIO",
                      "done": 0, "amount": 2500 if internal_id == "b105" else None,
                      "pay": "cash" if internal_id == "b105" else None,
                      "reward": 500 if internal_id == "b105" else None, "state": "", "history": [], "src": "panel"})
    (storage / "bookings.json").write_text(json.dumps({"version": 6, "seq": 106, "items": items}, ensure_ascii=False), encoding="utf-8")


def myclio_seed_item(internal_id, start, end, client, phone, amount=None, pay=None, reward=None):
    return {"id": internal_id, "v": 1, "date": "2026-12-22", "start": start, "end": end,
            "client": client, "phone": phone, "dir": "Ногтевой сервис", "service": base.SERVICE,
            "services": [base.SERVICE], "spec": "Дарья", "comment": "Обычная запись MYCLIO",
            "done": 0, "amount": amount, "pay": pay, "reward": reward, "state": "", "history": [], "src": "panel"}


def write_myclio_seed(data: Path, items):
    storage = data / "myclio-staging"; storage.mkdir(parents=True, exist_ok=True)
    (storage / "bookings.json").write_text(json.dumps({"version": 8, "seq": 900, "items": items}, ensure_ascii=False), encoding="utf-8")


def seed_two_way(data: Path):
    write_myclio_seed(data, [
        myclio_seed_item("m-out-1", "08:00", "09:00", "ТЕСТ MYCLIO ПЕРВЫЙ", "+79991000001", 3300, "card", 700),
        myclio_seed_item("m-out-2", "09:00", "10:00", "ТЕСТ MYCLIO ВТОРОЙ", "+79991000002"),
        myclio_seed_item("m-skip", "18:00", "19:00", "ТЕСТ MYCLIO НЕ ПЕРЕНОСИТЬ", "+79991000003"),
    ])


def seed_single_two_way(data: Path):
    write_myclio_seed(data, [myclio_seed_item("m-single-1", "08:00", "09:00", "ТЕСТ ОДИНОЧНЫЙ MYCLIO", "+79992000001")])


def seed_auto_period(data: Path):
    later = myclio_seed_item("m-auto-24", "20:30", "21:00", "ТЕСТ АВТООБХОД MYCLIO 24", "+79992000024")
    later["date"] = "2026-12-24"
    write_myclio_seed(data, [later])


def seed_outbound_unknown(data: Path):
    write_myclio_seed(data, [myclio_seed_item("m-unknown-1", "08:00", "09:00", "ТЕСТ UNKNOWN MYCLIO", "+79993000001")])


def seed_empty_myclio(data: Path):
    write_myclio_seed(data, [])


def seed_target_coverage(data: Path):
    first = myclio_seed_item("m-existing-22", "08:00", "09:00", "ТЕСТ MYCLIO ДЕНЬ С ОШИБКОЙ", "+79994000001")
    second = myclio_seed_item("m-new-23", "08:00", "09:00", "ТЕСТ MYCLIO СЛЕДУЮЩИЙ ДЕНЬ", "+79994000002")
    second["date"] = "2026-12-23"
    write_myclio_seed(data, [first, second])


def seed_myclio_review(data: Path):
    canceled = myclio_seed_item("m-canceled", "08:00", "09:00", "ТЕСТ MYCLIO ОТМЕНЕНА", "+79996000001")
    canceled["state"] = "canceled"
    unconfirmed = myclio_seed_item("m-unconfirmed", "10:00", "11:00", "ТЕСТ MYCLIO СВЯЗЬ НЕ ПОДТВЕРЖДЕНА", "+79996000002")
    unconfirmed["comment"] = "DIKIDI ID: absent-source · существующая локальная связь требует чтения источника"
    write_myclio_seed(data, [canceled, unconfirmed])


def configure_transfer_fixture(kind):
    PanelHandler.fixture_mode = "transfers"
    PanelHandler.create_attempts = 0; PanelHandler.create_seq = 0
    PanelHandler.drop_create_response_once = kind in ("unknown", "unknown-retry")
    PanelHandler.transport_retry = kind == "unknown-retry"
    rows = []
    if kind == "batch":
        rows = [
            rec("d-new-1", "2026-12-22", "12:00", client="ТЕСТ DIKIDI ПЕРВЫЙ", phone="+79990010001"),
            rec("d-new-2", "2026-12-22", "14:00", client="ТЕСТ DIKIDI ВТОРОЙ", phone="+79990010002"),
            rec("d-skip", "2026-12-22", "16:00", client="ТЕСТ DIKIDI НЕ ПЕРЕНОСИТЬ", phone="+79990010003"),
        ]
    elif kind == "single":
        rows = [rec("d-single-1", "2026-12-22", "13:00", client="ТЕСТ ОДИНОЧНЫЙ DIKIDI", phone="+79992000002")]
    elif kind == "batch-failure":
        rows = [
            rec("d-fail-1", "2026-12-22", "10:00", client="ТЕСТ ПАКЕТ ПЕРВЫЙ", phone="+79995000001"),
            rec("d-fail-2", "2026-12-22", "12:00", client="ТЕСТ ПАКЕТ ВТОРОЙ ОШИБКА", phone="+79995000002"),
            rec("d-fail-3", "2026-12-22", "14:00", client="ТЕСТ ПАКЕТ ТРЕТИЙ НЕ ЗАПУСКАТЬ", phone="+79995000003"),
        ]
    PanelHandler.transfer_records = {"2026-12-22": rows}
    if kind == "auto-period":
        PanelHandler.transfer_records = {
            "2026-12-23": [rec("d-auto-23", "2026-12-23", "20:00", 30, "ТЕСТ АВТООБХОД DIKIDI 23", "+79992000023")],
            "2026-12-24": [rec("d-auto-24", "2026-12-24", "19:00", 30, "ТЕСТ АВТООБХОД DIKIDI 24", "+79992000024")],
        }
    if kind == "target-coverage":
        PanelHandler.transfer_records["2026-12-23"] = [
            rec("d-target-23", "2026-12-23", "12:00", client="ТЕСТ DIKIDI СЛЕДУЮЩИЙ ДЕНЬ", phone="+79994000003")
        ]


def read_panel_runtime(path: Path):
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict): return None
    if not isinstance(payload.get("panel_url_without_key"), str) or not payload["panel_url_without_key"]: return None
    if not isinstance(payload.get("cdp_port"), int) or payload["cdp_port"] <= 0: return None
    return payload


def start_panel(server, chrome, root: Path, name: str, unknown=False, now=NORMAL_NOW, seed=None):
    data = root / f"{name}-data"; output = root / f"{name}-out"
    data.mkdir(parents=True); output.mkdir(parents=True)
    if seed: seed(data)
    default_date = "2026-12-24" if PanelHandler.fixture_mode == "duplicates" else "2026-12-22"
    env = os.environ.copy()
    env.update({"MYCLIO_BRIDGE_MODE": "PANEL_V7", "MYCLIO_POC_ALLOW_LOOPBACK": "1", "MYCLIO_POC_HEADLESS": "1",
                "MYCLIO_POC_START_URL": f"http://127.0.0.1:{server.server_port}/journal?date={default_date}", "MYCLIO_TEST_NOW_UTC": now})
    if WINDOWS_EXE:
        prefix = WINE_PREFIX_ROOT / f"{root.name}-{name}"; prefix.mkdir(parents=True, exist_ok=True)
        host_chrome = os.environ.get("MYCLIO_TEST_HOST_CHROME", "")
        env.update({"WINEPREFIX": str(prefix), "WINEARCH": "win64", "WINEDLLOVERRIDES": "mscoree,mshtml=", "WINEDEBUG": "-all",
                    "DISPLAY": os.environ.get("MYCLIO_TEST_DISPLAY", ":98"), "DOTNET_gcServer": "0",
                    "MYCLIO_POC_CHROME_HEADLESS": os.environ.get("MYCLIO_TEST_WINDOWS_CHROME_HEADLESS", "0"),
                    "MYCLIO_POC_CHROME_PATH": r"C:\windows\system32\start.exe" if host_chrome else chrome,
                    "MYCLIO_POC_OUTPUT_DIR": windows_path(output), "MYCLIO_DATA_DIR": windows_path(data)})
        if host_chrome:
            host_home = root / f"{name}-host-home"; host_home.mkdir(parents=True, exist_ok=True)
            env["HOME"] = str(host_home); env["MYCLIO_POC_CHROME_UNIX"] = host_chrome
        else: env.pop("MYCLIO_POC_CHROME_UNIX", None)
        command = [WINE, WINDOWS_EXE]
    else:
        env.update({"MYCLIO_POC_CHROME_PATH": chrome, "MYCLIO_POC_OUTPUT_DIR": str(output), "MYCLIO_DATA_DIR": str(data)})
        command = ["dotnet", str(DLL)]
    env.pop("MYCLIO_TEST_MUTATE_AFTER_CONFIRM", None)
    if unknown: env["MYCLIO_STAGE_DROP_SAVE_RESPONSE_ONCE"] = "1"
    else: env.pop("MYCLIO_STAGE_DROP_SAVE_RESPONSE_ONCE", None)
    process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if WINDOWS_EXE: WINE_PREFIXES[process.pid] = prefix
    runtime_path = data / "panel-runtime.json"
    try:
        runtime = wait_until(lambda: read_panel_runtime(runtime_path), 150 if WINDOWS_EXE else 50, f"valid panel runtime {name}")
        assert runtime["version"] == "7.3"
        assert "panel_key" not in runtime and "key" not in runtime and not re.search(r'"[0-9a-f]{32}"', json.dumps(runtime))
        assert process.poll() is None
    except Exception:
        if process.poll() is None: process.kill()
        if WINDOWS_EXE:
            subprocess.run([WINESERVER, "-k"], env={**os.environ, "WINEPREFIX": str(prefix)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False)
        try:
            out, err = process.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            out, err = "", "Process cleanup timed out after wineserver shutdown."
        (EVIDENCE / f"{name}-startup-process.log").write_text(f"exit={process.returncode}\nSTDOUT:\n{out}\nSTDERR:\n{err}", encoding="utf-8")
        for log in data.glob("panel-*.log"): (EVIDENCE / f"{name}-startup-{log.name}").write_bytes(log.read_bytes())
        raise
    return process, runtime, PanelApi(runtime["panel_url_without_key"]), data, output


def stop_panel(process, api):
    if process.poll() is None:
        try:
            api.call("/api/test/shutdown", {}); process.wait(timeout=30)
        except Exception:
            process.kill(); process.wait(timeout=10)
    prefix = WINE_PREFIXES.pop(process.pid, None)
    if prefix is not None:
        subprocess.run([WINESERVER, "-k"], env={**os.environ, "WINEPREFIX": str(prefix)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False)
    if process.returncode not in (0, None):
        out, err = process.communicate(timeout=2)
        raise AssertionError(f"panel exit {process.returncode}\nSTDOUT:{out}\nSTDERR:{err}")


def close_test_browser(browser):
    try:
        browser.new_browser_cdp_session().send("Browser.close")
    except Exception:
        pass
    try:
        browser.close()
    except Exception:
        pass


def attach_panel(playwright, runtime):
    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{runtime['cdp_port']}")
    page = wait_until(lambda: next((p for c in browser.contexts for p in c.pages if p.url.startswith(runtime["panel_url_without_key"])), None), 20, "panel page")
    errors, bad_http = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.on("response", lambda response: bad_http.append((response.status, response.url)) if response.status >= 400 else None)
    page.set_viewport_size({"width": 1440, "height": 1000}); page.reload(wait_until="domcontentloaded", timeout=90000)
    wait_until(lambda: page.locator("body").get_attribute("data-ready") == "true", 20, "panel rendered")
    return browser, page, errors, bad_http


def open_coverage_pages(browser, server, dates):
    context = browser.contexts[0]
    existing = set()
    for page in context.pages:
        if "/journal" not in page.url: continue
        query = parse_qs(urlparse(page.url).query)
        if query.get("date"): existing.add(query["date"][0])
    for date in dates:
        if date in existing: continue
        extra = context.new_page()
        extra.goto(f"http://127.0.0.1:{server.server_port}/journal?date={date}", wait_until="domcontentloaded")
        extra.close() if False else None
    wait_until(lambda: len([p for p in context.pages if "/journal" in p.url]) >= len(dates), 20, "all date tabs")
    panel = next(p for p in context.pages if "/journal" not in p.url and "/app/manage.html" not in p.url)
    panel.bring_to_front()


def screenshot(page, name, operation=None):
    if operation: wait_until(lambda: page.locator("body").get_attribute("data-operation") == operation, 30, f"UI {operation}")
    if os.environ.get("MYCLIO_TEST_SKIP_SCREENSHOTS") == "1": return None
    path = EVIDENCE / f"{name}.png"; page.screenshot(path=str(path), full_page=True); return path


def prepare_selected(page, api, direction="Ногтевой сервис"):
    saves_before = api.state()["test_stats"]["save_requests"]
    page.locator("#syncButton").click()
    state = api.idle("AWAITING_DIRECTION")
    myclio = next(p for p in page.context.pages if "/app/manage.html" in p.url)
    assert myclio.locator("#mcDir").input_value() == "", "new MYCLIO form must start with neutral direction"
    assert myclio.locator("#mcClient").input_value() == state["selection"]["plan"]["payload"]["client"]
    assert api.state()["test_stats"]["save_requests"] == saves_before
    myclio.locator("#mcDir").select_option(label=direction)
    myclio.evaluate("""() => {
      window.__bridgeAskInputEvents = [];
      if (window.__bridgeAskInputObserver) window.__bridgeAskInputObserver.disconnect();
      window.__bridgeAskInputObserver = new MutationObserver(() => {
        if (document.getElementById('mngAskInp') && !window.__bridgeAskInputEvents.includes('Своя услуга'))
          window.__bridgeAskInputEvents.push('Своя услуга');
      });
      window.__bridgeAskInputObserver.observe(document.documentElement, {childList: true, subtree: true});
    }""")
    page.locator("#syncButton").click()
    state = api.idle("AWAITING_CONFIRMATION")
    assert myclio.locator("#mcDir").input_value() == direction
    assert myclio.locator("#mcSvcList select").input_value() == state["selection"]["plan"]["payload"]["service"]
    assert myclio.locator("#mcSpec").input_value() == state["selection"]["plan"]["payload"]["spec"]
    if state["selection"]["plan"]["payload"].get("custom_service"):
        assert "Своя услуга" in myclio.evaluate("window.__bridgeAskInputEvents"), "custom service must use visible MYCLIO askInput"
    page.locator("#confirmDialog").wait_for(state="visible"); return state


def select_and_prepare(page, api, source_id, direction="Ногтевой сервис"):
    if page.locator('[data-registry="new"]').get_attribute("aria-selected") != "true": page.locator('[data-registry="new"]').click()
    radio = page.locator(f'tr[data-source-id="{source_id}"] input[type="radio"]')
    radio.wait_for(state="visible"); wait_until(radio.is_enabled, 20, f"radio enabled {source_id}")
    radio.evaluate("el => el.click()")
    api.idle("SELECTED")
    return prepare_selected(page, api, direction)


def confirm_ui(page, api, phrase="СОХРАНИТЬ ОДНУ ЗАПИСЬ"):
    page.locator("#confirmInput").fill(phrase); page.locator("#dialogConfirmButton").click()


def assert_chrome_clean(page, errors, bad_http):
    assert not errors, errors; assert not bad_http, bad_http
    assert page.evaluate("document.fonts.check('14px \\\"IBM Plex Sans\\\"')")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def report(state):
    raw = str(state["latest_local_report"])
    if WINDOWS_EXE and raw.upper().startswith("Z:"):
        path = Path("/", *raw[2:].lstrip("\\/").replace("/", "\\").split("\\"))
    else: path = Path(raw)
    assert path.exists(), path
    return json.loads(path.read_text(encoding="utf-8"))


def refresh_ready(page, api, expected="READY"):
    previous_id = api.state()["operation"]["id"]
    page.locator("#refreshButton").click()
    deadline = time.time() + 150
    last_state = None
    while time.time() < deadline:
        last_state = api.state()
        if last_state["operation"]["id"] > previous_id and last_state["operation"]["code"] == expected and not last_state["operation"]["busy"]:
            return last_state
        time.sleep(.15)
    raise AssertionError(f"Refresh did not finish: previous={previous_id}; last={last_state['operation'] if last_state else None}")


def normal_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = True; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "normal"
    process, runtime, api, data, output = start_panel(server, chrome, root, "normal", now=NORMAL_NOW)
    try:
        unauthorized = urllib.request.Request(api.url + "api/state")
        try:
            urllib.request.urlopen(unauthorized, timeout=5); raise AssertionError("API without key must fail")
        except urllib.error.HTTPError as error: assert error.code == 401
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime)
            state = api.idle("READY_EMPTY"); assert state["scan"]["records"] == [] and page.locator("#syncButton").is_disabled()
            screenshot(page, "01-cold-start")
            open_coverage_pages(browser, server, [f"2026-12-{day:02d}" for day in range(22, 30)])
            previous_refresh_id = api.state()["operation"]["id"]
            page.locator("#refreshButton").click()
            wait_until(lambda: (lambda current: current["operation"]["busy"] and current["operation"]["id"] > previous_refresh_id)(api.state()),
                       30, "first refresh entered busy state")
            status, rejected = api.call("/api/refresh", {}); assert status == 409 and rejected["ok"] is False
            state = api.idle("READY", 150)
            assert state["scan"]["records_discovered"] == 5, state["scan"]
            assert state["scan"]["details_read"] == 5 and state["scan"]["new_count"] == 4 and state["scan"]["eligible_count"] == 3
            assert state["scan"]["review_count"] == 1 and state["scan"]["linked_count"] == 0
            block = next(x for x in state["registries"]["new"] if x["source_id"] == "record-abc-004")
            assert block["record_type"] == "time_block" and block["staff_phone_missing"] is True and block["eligible"] is False
            assert block["target_client"] == block["staff"] == "Дарья" and block["target_service"] == "Уточнить услугу"
            assert block["target_phone"] == "" and block["target_dir"] == ""
            assert state["coverage"]["complete"] is True
            assert state["window"]["start_local_display"] == "22.12.2026 09:00:00"
            assert state["window"]["end_local_display"] == "29.12.2026 09:00:00"
            first_report = report(state)
            records = next(x for x in first_report["pages"] if x["journal_date"] == "2026-12-22")["records"]
            assert next(x for x in records if x["source_id"] == "record-abc-001")["details_open_attempts"] == 2
            assert next(x for x in records if x["source_id"] == "record-abc-003")["details_open_attempts"] == 1
            assert first_report["writes_to_myclio_staging"] is False and first_report["staging_stats"]["save_requests"] == 0
            wait_until(lambda: page.locator("#recordsBody tr").count() == 4, 30, "four new rows including time block")
            page.locator('[data-registry="review"]').click(); assert page.locator("#recordsBody tr").count() == 1
            page.locator('[data-registry="linked"]').click(); assert page.locator("#filterEmpty").is_visible()
            page.locator('[data-registry="new"]').click(); assert page.locator("#recordsBody tr").count() == 4
            screenshot(page, "02-after-refresh")

            state = refresh_ready(page, api); assert state["operation"]["id"] >= 2 and process.poll() is None and not page.is_closed()
            state = select_and_prepare(page, api, "record-abc-001")
            assert state["test_stats"]["save_requests"] == 0 and "ТЕСТ КЛИЕНТ ПЕРВЫЙ" in page.locator("#confirmRecord").inner_text()
            screenshot(page, "03-selected-awaiting-confirmation")
            status, wrong = api.call("/api/confirm", {"source_id": "record-abc-001", "confirmation": "НЕТ"})
            assert status == 422 and wrong["state"]["test_stats"]["save_requests"] == 0
            page.locator("#confirmInput").fill("СОХРАНИТЬ ОДНУ ЗАПИСЬ"); page.locator("#dialogConfirmButton").click()
            status, repeated = api.call("/api/confirm", {"source_id": "record-abc-001", "confirmation": "СОХРАНИТЬ ОДНУ ЗАПИСЬ"})
            assert status == 409
            state = api.idle("SUCCESS", 150)
            assert state["last_sync"]["added_count"] == 1 and state["last_sync"]["added"][0]["internal_id"] == "b1"
            assert state["test_stats"]["save_requests"] == 1 and state["test_stats"]["created_records"] == 1
            assert report(state)["production_import"]["duplicate_check"]["second_save_sent"] is False
            screenshot(page, "04-added-last-sync", "SUCCESS")

            state = refresh_ready(page, api)
            assert state["scan"]["new_count"] == 3 and state["scan"]["linked_count"] == 1 and state["scan"]["eligible_count"] == 2
            status, blocked = api.call("/api/select", {"source_id": "record-abc-001"})
            assert status == 404 and state["test_stats"]["save_requests"] == 1
            select_and_prepare(page, api, "record-abc-003"); confirm_ui(page, api)
            state = api.idle("SUCCESS", 150)
            assert state["last_sync"]["added"][0]["internal_id"] == "b2"
            assert state["test_stats"]["save_requests"] == 2 and state["test_stats"]["created_records"] == 2
            second_report = report(state)
            assert second_report["production_import"]["target_day_existing_before"] == 1
            assert second_report["production_import"]["target_day_existing_after"] == 2
            bookings = json.loads((data / "myclio-staging" / "bookings.json").read_text(encoding="utf-8"))
            assert len(bookings["items"]) == 2 and {x["date"] for x in bookings["items"]} == {"2026-12-22"}
            screenshot(page, "05-second-record-same-day", "SUCCESS")

            state = refresh_ready(page, api)
            assert state["scan"]["new_count"] == 2 and state["scan"]["linked_count"] == 2
            select_and_prepare(page, api, "record-abc-005"); page.locator("#dialogCancelButton").click()
            state = api.idle("CANCELED"); assert state["test_stats"]["save_requests"] == 2 and process.poll() is None
            prepare_selected(page, api)
            myclio = next(p for c in browser.contexts for p in c.pages if "/app/manage.html" in p.url)
            myclio.evaluate("(() => {const el=document.getElementById('mcClient');el.value+=' · ИЗМЕНЕНО';el.dispatchEvent(new Event('input',{bubbles:true}));})()")
            confirm_ui(page, api); state = api.idle("ERROR", 90)
            assert "ручное изменение" in state["operation"]["message"] and state["test_stats"]["save_requests"] == 2
            assert state["selection"]["needs_refresh"] is True and process.poll() is None and not page.is_closed()
            screenshot(page, "06-error-panel-stays-open", "ERROR")
            state = refresh_ready(page, api); assert state["test_stats"]["save_requests"] == 2
            page.set_viewport_size({"width": 390, "height": 844}); page.locator('[data-registry="review"]').click()
            screenshot(page, "07-narrow-viewport", "READY")
            assert_chrome_clean(page, errors, bad_http)
            assert not any(x == "name=save" for x in PanelHandler.events), PanelHandler.events
            close_test_browser(browser)
        print("PANEL_V73_PERSISTENT_FULL_FLOW_PASS: rolling window, complete coverage, two saves same day, linked prefilter, cancel, mutation, narrow UI")
    finally:
        stop_panel(process, api)


def degraded_read_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = True; PanelHandler.fixture_mode = "normal"
    process, runtime, api, data, output = start_panel(server, chrome, root, "degraded", now=NORMAL_NOW)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            open_coverage_pages(browser, server, [f"2026-12-{day:02d}" for day in range(22, 30)])
            state = refresh_ready(page, api)
            assert state["scan"]["details_read"] == 4 and state["scan"]["new_count"] == 3 and state["scan"]["eligible_count"] == 0
            assert state["coverage"]["complete"] is False and "2026-12-22" in state["coverage"]["missing_source_dates"]
            blocked = next(x for x in state["registries"]["review"] if x["source_id"] == "record-abc-001")
            assert blocked["kind"] == "blocked" and blocked["details_read"] is False and blocked["reasons"]
            assert state["test_stats"]["save_requests"] == 0
            page.locator("#coverageBanner").wait_for(state="visible", timeout=10000)
            assert page.locator("#coverageBanner").is_visible()
            screenshot(page, "08-card-read-degradation", "READY")
            PanelHandler.hard_failure = False
            for journal in [p for c in browser.contexts for p in c.pages if "/journal" in p.url]:
                journal.reload(wait_until="domcontentloaded")
            state = refresh_ready(page, api)
            assert state["scan"]["details_read"] == 5 and state["scan"]["new_count"] == 4 and state["scan"]["eligible_count"] == 3, (state["scan"], state["coverage"], state["operation"])
            assert state["coverage"]["complete"] is True and process.poll() is None and not page.is_closed()
            assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_V73_CARD_AND_COVERAGE_RECOVERY_PASS: unreadable card blocks saves, missing coverage explicit, refresh recovers")
    finally:
        stop_panel(process, api)


def unknown_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "normal"
    process, runtime, api, data, output = start_panel(server, chrome, root, "unknown", unknown=True, now=NORMAL_NOW)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            open_coverage_pages(browser, server, [f"2026-12-{day:02d}" for day in range(22, 30)])
            refresh_ready(page, api); select_and_prepare(page, api, "record-abc-001"); confirm_ui(page, api)
            state = api.idle("SUCCESS", 150)
            assert state["last_sync"]["added"][0]["result"] == "ADDED_AFTER_UNKNOWN"
            assert state["test_stats"]["save_requests"] == 1 and state["test_stats"]["created_records"] == 1
            saved = report(state)
            assert saved["production_import"]["recovered_after_unknown"] is True
            assert saved["production_import"]["initial_result"]["retry_sent"] is False
            assert saved["production_import"]["duplicate_check"]["second_save_sent"] is False
            screenshot(page, "09-unknown-recovered", "SUCCESS")
            assert process.poll() is None and not page.is_closed(); assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_V73_UNKNOWN_RECOVERY_PASS: one save, read-back recovery, no retry, panel alive")
    finally:
        stop_panel(process, api)


def save_error_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "normal"
    process, runtime, api, data, output = start_panel(server, chrome, root, "save-error", now=NORMAL_NOW)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            open_coverage_pages(browser, server, [f"2026-12-{day:02d}" for day in range(22, 30)])
            refresh_ready(page, api); select_and_prepare(page, api, "record-abc-001")
            myclio = next(p for c in browser.contexts for p in c.pages if "/app/manage.html" in p.url)
            myclio.evaluate("document.getElementById('mcSave').disabled=true")
            confirm_ui(page, api); state = api.idle("ERROR", 120)
            assert "Повторное нажатие" in state["operation"]["message"] or "повторное" in state["operation"]["message"].lower()
            assert state["test_stats"]["save_requests"] == 0 and state["test_stats"]["created_records"] == 0
            assert state["selection"]["needs_refresh"] is True and process.poll() is None and not page.is_closed()
            screenshot(page, "10-save-error-panel-alive", "ERROR")
            state = refresh_ready(page, api); assert state["test_stats"]["save_requests"] == 0
            assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_V73_SAVE_ERROR_RECOVERY_PASS: no blind retry, panel alive, rolling refresh works")
    finally:
        stop_panel(process, api)


def time_block_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "normal"
    process, runtime, api, data, output = start_panel(server, chrome, root, "time-block", now=NORMAL_NOW)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            open_coverage_pages(browser, server, [f"2026-12-{day:02d}" for day in range(22, 30)])
            state = refresh_ready(page, api)
            block = next(x for x in state["registries"]["new"] if x["source_id"] == "record-abc-004")
            assert block["eligible"] is False and block["staff_phone_missing"] is True
            assert page.locator('tr[data-source-id="record-abc-004"] input[type="radio"]').is_disabled()
            assert state["test_stats"]["save_requests"] == 0
            refresh_stamp = state["scan"]["last_refresh_at_utc"]
            status, invalid = api.call("/api/staff-phone", {"staff": "Дарья", "phone": "123"})
            assert status == 422 and invalid["state"]["staff_phones"]["configured_count"] == 0

            phone_input = page.locator('tr[data-source-id="record-abc-004"] .staff-phone-input')
            page.set_viewport_size({"width": 390, "height": 844})
            assert phone_input.is_visible() and page.locator('tr[data-source-id="record-abc-004"] .staff-phone-save').is_visible()
            screenshot(page, "17a-time-block-phone-mobile-editor", "READY")
            phone_input.fill("+7 (999) 123-45-67")
            page.locator('tr[data-source-id="record-abc-004"] .staff-phone-save').click()
            state = wait_state(api, lambda s: s["scan"]["eligible_count"] == 4 and s["staff_phones"]["configured_count"] == 1,
                               "staff phone enables time block without another DIKIDI scan")
            page.set_viewport_size({"width": 1440, "height": 1000})
            assert state["scan"]["last_refresh_at_utc"] == refresh_stamp and state["selection"]["source_id"] == ""
            block = next(x for x in state["registries"]["new"] if x["source_id"] == "record-abc-004")
            assert block["eligible"] is True and block["target_phone"] == "+7 (999) 123-45-67"
            saved_phones = json.loads((data / "panel-staff-phones.json").read_text(encoding="utf-8"))
            assert saved_phones["local_only"] is True and saved_phones["items"]["Дарья"] == "+7 (999) 123-45-67"
            assert state["test_stats"]["save_requests"] == 0
            screenshot(page, "17-time-block-phone-ready", "READY")

            state = select_and_prepare(page, api, "record-abc-004")
            payload = state["selection"]["plan"]["payload"]
            assert payload["client"] == payload["spec"] == "Дарья" and payload["phone"] == "+7 (999) 123-45-67"
            assert payload["service"] == "Уточнить услугу" and payload["custom_service"] is True
            assert payload["dir"] == "Ногтевой сервис" and payload["amount"] is None and payload["pay"] is None and payload["reward"] is None
            assert report(state)["production_import"]["ui_completed_prefill"]["custom_service_visible_flow"] is True
            assert state["test_stats"]["save_requests"] == 0
            screenshot(page, "18-time-block-awaiting-confirmation")
            confirm_ui(page, api); state = api.idle("SUCCESS", 150)
            assert state["last_sync"]["added"][0]["result"] == "ADDED" and state["last_sync"]["added"][0]["internal_id"] == "b1"
            assert state["test_stats"]["save_requests"] == 1 and state["test_stats"]["created_records"] == 1
            saved_report = report(state)["production_import"]
            assert saved_report["initial_result"]["retry_sent"] is False and saved_report["duplicate_check"]["second_save_sent"] is False
            item = json.loads((data / "myclio-staging" / "bookings.json").read_text(encoding="utf-8"))["items"][0]
            assert item["client"] == item["spec"] == "Дарья" and item["phone"] == "+7 (999) 123-45-67"
            assert item["service"] == "Уточнить услугу" and item["services"] == ["Уточнить услугу"]
            assert item["amount"] is None and item["pay"] is None and item["reward"] is None
            screenshot(page, "19-time-block-saved", "SUCCESS")
            state = refresh_ready(page, api)
            linked = next(x for x in state["registries"]["linked"] if x["source_id"] == "record-abc-004")
            assert linked["kind"] == "linked" and linked["existing_internal_id"] == "b1"
            page.set_viewport_size({"width": 390, "height": 844})
            screenshot(page, "20-time-block-mobile", "READY")
            assert_chrome_clean(page, errors, bad_http)
            assert not any(x == "name=save" for x in PanelHandler.events), PanelHandler.events
            close_test_browser(browser)
        print("PANEL_V73_TIME_BLOCK_PASS: local staff phone, no rescan, neutral direction, visible custom service, self-booking, one Save, read-back")
    finally:
        stop_panel(process, api)


def direction_guard_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "normal"
    process, runtime, api, data, output = start_panel(server, chrome, root, "direction-guard", now=NORMAL_NOW)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            open_coverage_pages(browser, server, [f"2026-12-{day:02d}" for day in range(22, 30)])
            refresh_ready(page, api)
            for direction in ("", "Парикмахерский зал"):
                radio = page.locator('tr[data-source-id="record-abc-001"] input[type="radio"]')
                radio.wait_for(state="visible"); wait_until(radio.is_enabled, 20, "direction guard radio enabled")
                radio.evaluate("el => el.click()")
                api.idle("SELECTED"); page.locator("#syncButton").click(); api.idle("AWAITING_DIRECTION")
                myclio = next(p for p in page.context.pages if "/app/manage.html" in p.url)
                assert myclio.locator("#mcDir").input_value() == ""
                if direction: myclio.locator("#mcDir").select_option(label=direction)
                page.locator("#syncButton").click(); state = api.idle("ERROR", 90)
                assert state["test_stats"]["save_requests"] == 0 and state["test_stats"]["created_records"] == 0
                assert state["selection"]["needs_refresh"] is True and process.poll() is None and not page.is_closed()
                if not direction: assert "Выберите направление" in state["operation"]["message"]
                else: assert "требуется" in state["operation"]["message"] and "Ногтевой сервис" in state["operation"]["message"]
                screenshot(page, "21-direction-empty-blocked" if not direction else "22-direction-wrong-blocked", "ERROR")
                refresh_ready(page, api)
            state = select_and_prepare(page, api, "record-abc-001")
            assert state["test_stats"]["save_requests"] == 0
            page.locator("#dialogCancelButton").click(); state = api.idle("CANCELED")
            assert state["test_stats"]["save_requests"] == 0 and process.poll() is None
            assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_V73_DIRECTION_GUARD_PASS: empty and wrong directions block Save, panel recovers, correct direction reaches confirmation")
    finally:
        stop_panel(process, api)


def refresh_duplicate_window(page, browser, server, api):
    open_coverage_pages(browser, server, [f"2026-12-{day:02d}" for day in range(24, 32)])
    page.locator("#windowStart").fill("2026-12-24T10:15"); page.locator("#windowEnd").fill("2026-12-31T10:15")
    state = refresh_ready(page, api)
    assert state["coverage"]["complete"] is True and state["scan"]["review_count"] == 3
    return state


def prepare_conflict_update(page, api):
    page.locator('[data-registry="review"]').click(); page.locator('tr[data-source-id="conflict-1"] .row-action').click()
    page.locator('#matchOptions input[value="b105"]').check(); page.locator("#keepDikidiButton").click()
    state = api.idle("AWAITING_CONFIRMATION")
    assert state["selection"]["prepared_mode"] == "update" and state["selection"]["prepared_internal_id"] == "b105"
    page.locator("#confirmDialog").wait_for(state="visible")
    return state


def update_unknown_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "duplicates"
    process, runtime, api, data, output = start_panel(server, chrome, root, "update-unknown", unknown=True, now=DUPLICATE_NOW, seed=seed_duplicates)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            refresh_duplicate_window(page, browser, server, api); prepare_conflict_update(page, api)
            confirm_ui(page, api); state = api.idle("SUCCESS", 150)
            assert state["last_sync"]["added"][0]["result"] == "UPDATED_AFTER_UNKNOWN"
            assert state["last_sync"]["added"][0]["internal_id"] == "b105"
            assert state["test_stats"]["save_requests"] == 1 and state["test_stats"]["created_records"] == 0
            assert state["test_stats"]["updated_records"] == 1
            saved = report(state)["production_import"]
            assert saved["recovered_after_unknown"] is True and saved["initial_result"]["retry_sent"] is False
            assert saved["initial_result"]["save_button_click_calls"] == 1 and saved["same_internal_id"] is True
            item = next(x for x in json.loads((data / "myclio-staging" / "bookings.json").read_text(encoding="utf-8"))["items"] if x["id"] == "b105")
            assert item["phone"] == "+79990000005" and item["amount"] == 2500 and item["pay"] == "cash" and item["reward"] == 500
            screenshot(page, "23-update-unknown-recovered", "SUCCESS")
            assert process.poll() is None and not page.is_closed(); assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_V73_UPDATE_UNKNOWN_PASS: one update Save, same ID, financial preservation, read-back recovery, no retry")
    finally:
        stop_panel(process, api)


def update_mutation_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "duplicates"
    process, runtime, api, data, output = start_panel(server, chrome, root, "update-mutation", now=DUPLICATE_NOW, seed=seed_duplicates)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            refresh_duplicate_window(page, browser, server, api); prepare_conflict_update(page, api)
            myclio = next(p for p in page.context.pages if "/app/manage.html" in p.url)
            myclio.evaluate("(() => {const el=document.getElementById('mcClient');el.value+=' · ИЗМЕНЕНО';el.dispatchEvent(new Event('input',{bubbles:true}));})()")
            confirm_ui(page, api); state = api.idle("ERROR", 90)
            assert "ручное изменение" in state["operation"]["message"] and state["selection"]["needs_refresh"] is True
            assert state["test_stats"]["save_requests"] == 0 and state["test_stats"]["created_records"] == 0 and state["test_stats"]["updated_records"] == 0
            item = next(x for x in json.loads((data / "myclio-staging" / "bookings.json").read_text(encoding="utf-8"))["items"] if x["id"] == "b105")
            assert item["phone"] == "+79991111111" and item["amount"] == 2500 and item["pay"] == "cash" and item["reward"] == 500
            screenshot(page, "24-update-mutation-blocked", "ERROR")
            state = refresh_ready(page, api); assert state["test_stats"]["save_requests"] == 0
            for _ in range(40):
                state = api.state()
                assert state["version"] == "7.3" and state["test_stats"]["save_requests"] == 0
            assert process.poll() is None and not page.is_closed(); assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_V73_UPDATE_MUTATION_PASS: changed update form blocks Save, original record intact, refresh recovers, repeated large JSON state valid")
    finally:
        stop_panel(process, api)


def seed_update_date(data: Path):
    seed_duplicates(data)
    path = data / "myclio-staging" / "bookings.json"
    bookings = json.loads(path.read_text(encoding="utf-8"))
    item = next(x for x in bookings["items"] if x["id"] == "b105")
    item["date"] = "2026-12-27"
    path.write_text(json.dumps(bookings, ensure_ascii=False), encoding="utf-8")


def update_date_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "duplicates"
    process, runtime, api, data, output = start_panel(server, chrome, root, "update-date", now=DUPLICATE_NOW, seed=seed_update_date)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            state = refresh_duplicate_window(page, browser, server, api)
            conflict = next(x for x in state["registries"]["review"] if x["source_id"] == "conflict-1")
            match = next(x for x in conflict["myclio_matches"] if x["internal_id"] == "b105")
            assert match["date"] == "2026-12-27" and any(x["field"] == "date" for x in match["differences"])
            state = prepare_conflict_update(page, api)
            payload = state["selection"]["plan"]["payload"]
            assert payload["original_date"] == "2026-12-27" and payload["date"] == "2026-12-28" and payload["id"] == "b105"
            confirm_ui(page, api); state = api.idle("SUCCESS", 150)
            assert state["last_sync"]["added"][0]["result"] == "UPDATED" and state["last_sync"]["added"][0]["internal_id"] == "b105"
            assert state["test_stats"]["save_requests"] == 1 and state["test_stats"]["created_records"] == 0 and state["test_stats"]["updated_records"] == 1
            saved = report(state)["production_import"]
            assert saved["same_internal_id"] is True and saved["target_day_existing_before"] == 0 and saved["target_day_existing_after"] == 1
            bookings = json.loads((data / "myclio-staging" / "bookings.json").read_text(encoding="utf-8"))["items"]
            assert len(bookings) == 6 and next(x for x in bookings if x["id"] == "b105")["date"] == "2026-12-28"
            assert next(x for x in bookings if x["id"] == "b104")["date"] == "2026-12-27"
            screenshot(page, "25-update-date-moved-same-id", "SUCCESS")
            state = refresh_ready(page, api)
            conflict = next(x for x in state["registries"]["linked"] if x["source_id"] == "conflict-1")
            assert conflict["kind"] == "manual_linked" and conflict["existing_internal_id"] == "b105"
            assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_V73_UPDATE_DATE_PASS: existing ID moves dates, old day loses ID, target day gains same ID, no create/delete")
    finally:
        stop_panel(process, api)


def duplicates_flow(server, chrome, root):
    PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "duplicates"
    process, runtime, api, data, output = start_panel(server, chrome, root, "duplicates", now=DUPLICATE_NOW, seed=seed_duplicates)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            assert page.locator("#windowStart").input_value() == "2026-12-24T10:15"
            assert page.locator("#windowEnd").input_value() == "2026-12-31T10:15"
            status, invalid = api.call("/api/refresh", {"window_start_local": "2026-12-25T10:15", "window_end_local": "2026-12-24T10:15"})
            assert status == 422 and invalid["ok"] is False
            status, too_long = api.call("/api/refresh", {"window_start_local": "2026-12-24T10:15", "window_end_local": "2027-01-25T10:15"})
            assert status == 422 and "31" in too_long["error"]
            page.locator("#windowStart").fill("2026-12-24T10:15"); page.locator("#windowEnd").fill("2026-12-31T10:15")
            dates = [f"2026-12-{day:02d}" for day in range(24, 32)]
            open_coverage_pages(browser, server, dates)
            state = refresh_ready(page, api)
            assert state["window"]["start_local_input"] == "2026-12-24T10:15" and state["window"]["end_local_input"] == "2026-12-31T10:15"
            assert state["window"]["interval"] == "[start; end)" and state["window"]["duration_hours"] == 168
            assert state["scan"]["new_count"] == 3 and state["scan"]["review_count"] == 3 and state["scan"]["linked_count"] == 1, state["registries"]
            assert state["scan"]["outside_window_count"] == 2 and state["coverage"]["complete"] is True
            assert state["test_stats"]["save_requests"] == 0 and state["test_stats"]["created_records"] == 0
            kinds = {x["source_id"]: x["kind"] for x in state["registries"]["review"]}
            assert kinds == {"tech-1": "technical_duplicate", "possible-1": "possible_match", "conflict-1": "conflict"}, kinds
            for source_id in ("time-a", "time-b"):
                row = next(x for x in state["registries"]["new"] if x["source_id"] == source_id)
                assert row["myclio_matches"] == [] and row["eligible"] is True
            outside = {x["source_id"] for x in state["scan"]["outside_records"]}
            assert outside == {"outside-before", "outside-end"}
            screenshot(page, "11-three-registries", "READY")

            page.locator('[data-registry="review"]').click(); assert page.locator("#recordsBody tr").count() == 3
            page.locator('tr[data-source-id="tech-1"] .row-action').click()
            assert page.locator("#matchOptions .match-option").count() == 2
            assert page.locator("#keepMyclioButton").is_disabled()
            screenshot(page, "12-technical-duplicate-side-by-side")
            page.locator('#matchOptions input[value="b103"]').check()
            page.locator("#keepMyclioButton").click()
            state = wait_state(api, lambda s: s["scan"]["linked_count"] == 2 and s["scan"]["review_count"] == 2,
                               "first manual MYCLIO link applied")
            assert state["test_stats"]["save_requests"] == 0 and state["test_stats"]["created_records"] == 0

            page.locator('[data-registry="review"]').click(); page.locator('tr[data-source-id="possible-1"] .row-action').click()
            assert page.locator("#matchOptions .match-option").count() == 1
            page.locator('#matchOptions input[value="b104"]').check(); page.locator("#keepMyclioButton").click()
            state = wait_state(api, lambda s: s["scan"]["linked_count"] == 3 and s["scan"]["review_count"] == 1,
                               "second manual MYCLIO link applied")
            assert state["test_stats"]["save_requests"] == 0

            page.locator('[data-registry="review"]').click(); page.locator('tr[data-source-id="conflict-1"] .row-action').click()
            page.locator('#matchOptions input[value="b105"]').check()
            assert page.locator('.difference-row[data-field="phone"]').count() == 1
            screenshot(page, "13-field-conflict-differences")
            page.locator("#postponeButton").click()
            state = wait_state(api, lambda s: s["registries"]["review"][0]["kind"] == "postponed", "postpone decision applied")
            decisions = json.loads((data / "panel-duplicate-decisions.json").read_text(encoding="utf-8"))
            assert decisions["automatic_delete_or_replace"] is False and len(decisions["items"]) == 3
            assert all(x["writes_to_myclio"] is False and x["writes_to_dikidi"] is False for x in decisions["items"].values())

            page.locator('tr[data-source-id="conflict-1"] .row-action').click()
            page.locator('#matchOptions input[value="b105"]').check(); page.locator("#keepDikidiButton").click()
            state = api.idle("AWAITING_CONFIRMATION")
            assert state["selection"]["prepared_mode"] == "update" and state["selection"]["prepared_internal_id"] == "b105"
            update_payload = state["selection"]["plan"]["payload"]
            assert update_payload["id"] == "b105" and update_payload["original_date"] == "2026-12-28"
            assert update_payload["preserve_financial"] is True and update_payload["amount"] == 2500
            assert update_payload["pay"] == "cash" and update_payload["reward"] == 500
            assert state["test_stats"]["save_requests"] == 0 and state["test_stats"]["created_records"] == 0
            page.locator("#confirmDialog").wait_for(state="visible")
            assert "b105" in page.locator("#confirmRecord").inner_text()
            confirm_ui(page, api); state = api.idle("SUCCESS", 150)
            assert state["last_sync"]["added"][0]["result"] == "UPDATED" and state["last_sync"]["added"][0]["internal_id"] == "b105"
            assert state["test_stats"]["save_requests"] == 1 and state["test_stats"]["created_records"] == 0
            assert state["test_stats"]["updated_records"] == 1
            updated_report = report(state)["production_import"]
            assert updated_report["same_internal_id"] is True and updated_report["financial_fields_preserved_on_update"] is True
            assert updated_report["initial_result"]["retry_sent"] is False and updated_report["initial_result"]["save_button_click_calls"] == 1
            bookings = json.loads((data / "myclio-staging" / "bookings.json").read_text(encoding="utf-8"))
            assert len(bookings["items"]) == 6
            updated = next(x for x in bookings["items"] if x["id"] == "b105")
            assert updated["phone"] == "+79990000005" and updated["comment"].startswith("DIKIDI ID: conflict-1 ·")
            assert updated["amount"] == 2500 and updated["pay"] == "cash" and updated["reward"] == 500
            decisions = json.loads((data / "panel-duplicate-decisions.json").read_text(encoding="utf-8"))
            assert decisions["items"]["conflict-1"]["writes_to_myclio"] is True
            assert decisions["items"]["conflict-1"]["confirmed_single_update"] is True
            assert decisions["items"]["conflict-1"]["same_internal_id"] is True
            assert all(x["writes_to_dikidi"] is False for x in decisions["items"].values())
            screenshot(page, "13b-existing-record-updated", "SUCCESS")

            state = refresh_ready(page, api)
            assert state["scan"]["new_count"] == 3 and state["scan"]["linked_count"] == 4 and state["scan"]["review_count"] == 0, state["registries"]
            conflict = next(x for x in state["registries"]["linked"] if x["source_id"] == "conflict-1")
            assert conflict["kind"] == "manual_linked" and conflict["existing_internal_id"] == "b105"
            status, rejected = api.call("/api/select", {"source_id": "tech-1"})
            assert status == 404 and rejected["state"]["test_stats"]["save_requests"] == 1

            select_and_prepare(page, api, "time-a"); confirm_ui(page, api)
            state = api.idle("SUCCESS", 150)
            assert state["last_sync"]["added"][0]["internal_id"] == "b107"
            assert state["test_stats"]["save_requests"] == 2 and state["test_stats"]["created_records"] == 1
            saved_report = report(state)
            assert saved_report["production_import"]["target_day_existing_before"] == 1
            assert saved_report["production_import"]["target_day_existing_after"] == 2
            screenshot(page, "14-only-new-record-saved", "SUCCESS")

            state = refresh_ready(page, api)
            assert state["scan"]["new_count"] == 2 and state["scan"]["linked_count"] == 5 and state["scan"]["review_count"] == 0
            tech = next(x for x in state["registries"]["linked"] if x["source_id"] == "tech-1")
            assert tech["kind"] == "manual_linked" and tech["existing_internal_id"] == "b103"
            assert len(tech["myclio_matches"]) == 2, "physical technical duplicates remain visible; no deletion"
            page.locator('[data-registry="linked"]').click(); page.locator('tr[data-source-id="tech-1"] .row-action').click()
            screenshot(page, "15-manual-link-no-delete")
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator('tr[data-source-id="conflict-1"] .row-action').click()
            screenshot(page, "16-narrow-duplicate-review", "READY")
            assert_chrome_clean(page, errors, bad_http)
            assert not any(x == "name=save" for x in PanelHandler.events), PanelHandler.events
            close_test_browser(browser)
        print("PANEL_V73_DUPLICATE_REVIEW_PASS: side-by-side, field differences, keep MYCLIO/DIKIDI, postpone, persistence, only new Save")
    finally:
        stop_panel(process, api)


def refresh_transfer_window(page, browser, server, api):
    open_coverage_pages(browser, server, ["2026-12-22"])
    page.locator("#windowStart").fill("2026-12-22T00:00")
    page.locator("#windowEnd").fill("2026-12-23T00:00")
    return refresh_ready(page, api)


def single_two_way_flow(server, chrome, root):
    configure_transfer_fixture("single"); PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False
    process, runtime, api, data, output = start_panel(server, chrome, root, "single-two-way", now=NORMAL_NOW, seed=seed_single_two_way)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            state = refresh_transfer_window(page, browser, server, api)
            assert state["coverage"]["complete"] is True
            assert state["scan"]["new_count"] == 1 and state["scan"]["myclio_new_count"] == 1

            page.locator('[data-registry="myclio_new"]').click()
            page.locator('tr[data-source-id="m-single-1"] .transfer-one').click()
            state = api.idle("AWAITING_CONFIRMATION", 120)
            assert state["selection"]["prepared_mode"] == "dikidi_create"
            assert state["test_stats"]["save_requests"] == 0 and PanelHandler.create_attempts == 0
            dikidi = next(p for p in page.context.pages if "/journal" in p.url)
            assert dikidi.locator("#dc-client").input_value() == "ТЕСТ ОДИНОЧНЫЙ MYCLIO"
            assert dikidi.locator("#dc-service").input_value() == base.SERVICE
            assert dikidi.locator("#journal-create-form").is_visible() and not dikidi.locator("#journal-add").is_visible()
            page.locator("#confirmDialog").wait_for(state="visible")
            wait_until(lambda: "DIKIDI" in page.locator("#confirmTitle").inner_text(), 20, "outbound confirmation title")
            screenshot(page, "26-single-outbound-prepared-no-save")
            confirm_ui(page, api); state = api.idle("SUCCESS", 180)
            assert PanelHandler.create_attempts == 1 and state["test_stats"]["save_requests"] == 0
            assert state["last_sync"]["added_count"] == 1
            created = state["last_sync"]["added"][0]
            assert created["direction"] == "myclio_to_dikidi" and created["myclio_id"] == "m-single-1"
            dikidi_id = created["dikidi_id"]; assert dikidi_id == "dikidi-created-001"
            saved = report(state)
            assert saved["writes_to_dikidi_staging"] is True and saved["writes_to_myclio_staging"] is False
            initial = saved["production_import"]["initial_result"]
            assert initial["recovered_after_unknown"] is False and initial["ui_save"]["card_closed"] is True
            assert initial["read_back_verified"] is False and saved["production_import"]["read_back"]["read_back_verified"] is True
            assert any(row["source_id"] == dikidi_id for row in PanelHandler.transfer_records["2026-12-22"])
            screenshot(page, "27-single-outbound-read-back", "SUCCESS")

            state = refresh_ready(page, api)
            assert state["scan"]["myclio_new_count"] == 0 and state["scan"]["new_count"] == 1
            assert state["scan"]["linked_count"] == 1
            links = json.loads((data / "panel-record-links.json").read_text(encoding="utf-8"))["items"]
            assert links["m-single-1"]["dikidi_id"] == dikidi_id and links["m-single-1"]["confirmed_by_read_back"] is True

            page.locator('[data-registry="new"]').click()
            page.locator('tr[data-source-id="d-single-1"] .transfer-one').click()
            state = api.idle("AWAITING_DIRECTION", 120)
            myclio = next(p for p in page.context.pages if "/app/manage.html" in p.url)
            assert myclio.locator("#mcDir").input_value() == "" and state["test_stats"]["save_requests"] == 0
            myclio.locator("#mcDir").select_option(label="Ногтевой сервис")
            page.locator("#syncButton").click(); api.idle("AWAITING_CONFIRMATION", 120)
            confirm_ui(page, api); state = api.idle("SUCCESS", 180)
            assert state["test_stats"]["save_requests"] == 1 and state["test_stats"]["created_records"] == 1
            assert state["last_sync"]["added"][0]["dikidi_id"] == "d-single-1"
            state = refresh_ready(page, api)
            assert state["scan"]["new_count"] == 0 and state["scan"]["myclio_new_count"] == 0 and state["scan"]["linked_count"] == 2
            screenshot(page, "28-single-both-directions-no-echo", "READY")
            assert process.poll() is None and not page.is_closed(); assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_TWO_WAY_SINGLE_PASS: real row actions, visible DIKIDI form, separate confirmation, one Save each way, IDs, read-back, no echo")
    finally:
        stop_panel(process, api)


def outbound_unknown_flow(server, chrome, root):
    configure_transfer_fixture("unknown"); PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False
    process, runtime, api, data, output = start_panel(server, chrome, root, "outbound-unknown", now=NORMAL_NOW, seed=seed_outbound_unknown)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            refresh_transfer_window(page, browser, server, api)
            page.locator('[data-registry="myclio_new"]').click()
            page.locator('tr[data-source-id="m-unknown-1"] .transfer-one').click(); api.idle("AWAITING_CONFIRMATION", 120)
            confirm_ui(page, api); state = api.idle("SUCCESS", 180)
            assert PanelHandler.create_attempts == 1 and len(PanelHandler.transfer_records["2026-12-22"]) == 1, {
                "create_attempts": PanelHandler.create_attempts,
                "create_save_events": [x for x in PanelHandler.events if "create-save" in x],
                "events": PanelHandler.events,
                "transfer_records": PanelHandler.transfer_records,
                "operation": state["operation"],
                "last_sync": state["last_sync"],
            }
            assert state["last_sync"]["added"][0]["result"] == "ADDED_AFTER_UNKNOWN"
            saved = report(state)["production_import"]
            assert saved["initial_result"]["recovered_after_unknown"] is True
            assert saved["initial_result"]["retry_sent"] is False and saved["initial_result"]["save_button_click_calls"] == 1
            assert saved["initial_result"]["read_back_verified"] is False and saved["read_back"]["read_back_verified"] is True
            state = refresh_ready(page, api)
            assert state["scan"]["new_count"] == 0 and state["scan"]["myclio_new_count"] == 0 and state["scan"]["linked_count"] == 1
            assert PanelHandler.create_attempts == 1 and process.poll() is None and not page.is_closed()
            screenshot(page, "29-outbound-unknown-one-save-read-back", "READY")
            close_test_browser(browser)
        print("PANEL_DIKIDI_UNKNOWN_PASS: response lost after one Save, visible journal recovery, separate read-back, no blind retry")
    finally:
        stop_panel(process, api)


def outbound_transport_retry_flow(server, chrome, root):
    configure_transfer_fixture("unknown-retry"); PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False
    process, runtime, api, data, output = start_panel(server, chrome, root, "outbound-transport-retry", now=NORMAL_NOW, seed=seed_outbound_unknown)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            refresh_transfer_window(page, browser, server, api)
            page.locator('[data-registry="myclio_new"]').click()
            page.locator('tr[data-source-id="m-unknown-1"] .transfer-one').click(); api.idle("AWAITING_CONFIRMATION", 120)
            confirm_ui(page, api); state = api.idle("ERROR", 180)
            assert PanelHandler.create_attempts == 2
            assert len([x for x in PanelHandler.events if "create-save" in x]) == 1
            assert len(PanelHandler.transfer_records["2026-12-22"]) == 2
            assert "несколько" in state["operation"]["message"].lower()
            assert state["last_sync"]["added_count"] == 0
            assert not (data / "panel-record-links.json").exists()
            screenshot(page, "29b-outbound-transport-duplicate-blocked", "ERROR")
            state = refresh_ready(page, api)
            assert PanelHandler.create_attempts == 2 and not (data / "panel-record-links.json").exists()
            assert process.poll() is None and not page.is_closed(); assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_DIKIDI_TRANSPORT_DUPLICATE_GUARD_PASS: one click, browser transport retry, two IDs detected, ERROR, no mapping, no retry from bridge, no delete")
    finally:
        stop_panel(process, api)


def two_way_batch_flow(server, chrome, root):
    configure_transfer_fixture("batch"); PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False
    process, runtime, api, data, output = start_panel(server, chrome, root, "two-way-batch", now=NORMAL_NOW, seed=seed_two_way)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            state = refresh_transfer_window(page, browser, server, api)
            assert state["scan"]["new_count"] == 3 and state["scan"]["myclio_new_count"] == 3
            assert state["test_stats"]["save_requests"] == 0 and PanelHandler.create_attempts == 0

            page.locator('[data-registry="myclio_new"]').click()
            page.locator('tr[data-source-id="m-skip"] .transfer-decision').click()
            wait_state(api, lambda s: next(x for x in s["registries"]["myclio_new"] if x["source_id"] == "m-skip")["skipped"], "outbound skip")
            status, rejected = api.call("/api/transfer-one", {"direction": "myclio_to_dikidi", "source_id": "m-skip"})
            assert status == 409 and PanelHandler.create_attempts == 0
            page.locator('tr[data-source-id="m-skip"] .transfer-decision').click()
            wait_state(api, lambda s: not next(x for x in s["registries"]["myclio_new"] if x["source_id"] == "m-skip")["skipped"], "outbound include")
            page.locator('tr[data-source-id="m-skip"] .transfer-decision').click()
            wait_state(api, lambda s: next(x for x in s["registries"]["myclio_new"] if x["source_id"] == "m-skip")["skipped"], "outbound skip restored")

            page.locator('[data-registry="new"]').click()
            page.locator('tr[data-source-id="d-skip"] .transfer-decision').click()
            wait_state(api, lambda s: next(x for x in s["registries"]["new"] if x["source_id"] == "d-skip")["skipped"], "inbound skip")
            status, rejected = api.call("/api/transfer-one", {"direction": "dikidi_to_myclio", "source_id": "d-skip"})
            assert status == 409 and api.state()["test_stats"]["save_requests"] == 0
            assert page.locator("#addAllButton").is_disabled()
            status, rejected = api.call("/api/transfer-all", {"direction": "dikidi_to_myclio", "confirmation": "ДОБАВИТЬ ВСЁ"})
            assert status == 422 and "направление" in rejected["error"].lower()
            for source_id in ("d-new-1", "d-new-2"):
                page.locator(f'tr[data-source-id="{source_id}"] .transfer-direction-select').select_option(label="Ногтевой сервис")
                wait_state(api, lambda s, sid=source_id: next(x for x in s["registries"]["new"] if x["source_id"] == sid)["batch_ready"], f"batch direction {source_id}")
            wait_until(lambda: page.locator("#addAllButton").is_enabled(), 20, "inbound Add all enabled")
            screenshot(page, "30-inbound-batch-directions-and-skip")
            page.locator("#addAllButton").click(); page.locator("#batchDialog").wait_for(state="visible")
            assert "2 новых запис" in page.locator("#batchRecord").inner_text()
            page.locator("#batchConfirmInput").fill("НЕВЕРНО")
            assert page.locator("#batchConfirmButton").is_disabled()
            page.locator("#batchDialog").press("Escape"); page.locator("#batchDialog").wait_for(state="hidden")
            assert api.state()["test_stats"]["save_requests"] == 0
            page.locator("#addAllButton").click(); page.locator("#batchDialog").wait_for(state="visible")
            page.locator("#batchCancelButton").click(); page.locator("#batchDialog").wait_for(state="hidden")
            status, rejected = api.call("/api/transfer-all", {"direction": "dikidi_to_myclio", "confirmation": "НЕВЕРНО"})
            assert status == 422 and api.state()["test_stats"]["save_requests"] == 0
            page.locator("#addAllButton").click(); page.locator("#batchDialog").wait_for(state="visible")
            page.locator("#batchConfirmInput").fill("ДОБАВИТЬ ВСЁ"); page.locator("#batchConfirmButton").click()
            status, repeated = api.call("/api/transfer-all", {"direction": "dikidi_to_myclio", "confirmation": "ДОБАВИТЬ ВСЁ"})
            assert status == 409
            state = api.idle("SUCCESS", 240)
            assert state["last_sync"]["added_count"] == 2 and state["test_stats"]["created_records"] == 2
            assert PanelHandler.create_attempts == 0
            assert {x["dikidi_id"] for x in state["last_sync"]["added"]} == {"d-new-1", "d-new-2"}
            assert all(x["status"] == "SUCCESS" and x["read_back_verified"] for x in state["last_sync"]["transfer_results"])
            assert not any(x["source_id"] == "d-skip" for x in state["last_sync"]["added"])
            screenshot(page, "31-inbound-add-all-read-back", "SUCCESS")

            state = refresh_ready(page, api)
            assert state["scan"]["new_count"] == 1 and state["registries"]["new"][0]["source_id"] == "d-skip"
            assert state["scan"]["myclio_new_count"] == 3 and state["scan"]["linked_count"] == 2
            assert not ({"b901", "b902"} & {x["source_id"] for x in state["registries"]["myclio_new"]})
            page.locator('[data-registry="myclio_new"]').click()
            wait_until(lambda: page.locator("#addAllButton").is_enabled(), 20, "outbound Add all enabled")
            page.locator("#addAllButton").click(); page.locator("#batchConfirmInput").fill("ДОБАВИТЬ ВСЁ")
            page.locator("#batchConfirmButton").click(); state = api.idle("SUCCESS", 240)
            assert PanelHandler.create_attempts == 2 and state["test_stats"]["save_requests"] == 2
            assert {x["myclio_id"] for x in state["last_sync"]["added"]} == {"m-out-1", "m-out-2"}
            assert {x["dikidi_id"] for x in state["last_sync"]["added"]} == {"dikidi-created-001", "dikidi-created-002"}
            created_rows = [x for x in PanelHandler.transfer_records["2026-12-22"] if x["source_id"].startswith("dikidi-created-")]
            assert len(created_rows) == 2 and all("amount" not in x and "pay" not in x and "reward" not in x for x in created_rows)
            screenshot(page, "32-outbound-add-all-read-back", "SUCCESS")

            state = refresh_ready(page, api)
            assert state["scan"]["linked_count"] == 4
            assert [x["source_id"] for x in state["registries"]["new"]] == ["d-skip"]
            assert [x["source_id"] for x in state["registries"]["myclio_new"]] == ["m-skip"]
            assert state["registries"]["new"][0]["skipped"] is True and state["registries"]["myclio_new"][0]["skipped"] is True
            decisions = json.loads((data / "panel-transfer-decisions.json").read_text(encoding="utf-8"))["items"]
            assert decisions["dikidi_to_myclio:d-skip"]["action"] == "skip"
            assert decisions["myclio_to_dikidi:m-skip"]["action"] == "skip"
            bookings = json.loads((data / "myclio-staging" / "bookings.json").read_text(encoding="utf-8"))["items"]
            original = next(x for x in bookings if x["id"] == "m-out-1")
            assert original["amount"] == 3300 and original["pay"] == "card" and original["reward"] == 700
            assert len(bookings) == 5 and len({x["id"] for x in bookings}) == 5
            screenshot(page, "33-both-batches-skip-persist-no-echo", "READY")
            assert process.poll() is None and not page.is_closed(); assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_TWO_WAY_ADD_ALL_PASS: independent batches, explicit directions, include/skip persistence, sequential read-back, no echo, financial fields unchanged")
    finally:
        stop_panel(process, api)


def automatic_period_flow(server, chrome, root):
    configure_transfer_fixture("auto-period"); PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False
    process, runtime, api, data, output = start_panel(server, chrome, root, "automatic-period", now=NORMAL_NOW, seed=seed_auto_period)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            journals = [item for c in browser.contexts for item in c.pages if "/journal" in item.url]
            assert len(journals) == 1 and "date=2026-12-22" in journals[0].url, [item.url for item in journals]
            page.locator("#windowStart").fill("2026-12-22T00:00")
            page.locator("#windowEnd").fill("2026-12-25T00:00")
            state = refresh_ready(page, api)

            assert state["coverage"]["complete"] is True and state["coverage"]["source_complete"] is True
            assert state["coverage"]["required_dates"] == ["2026-12-22", "2026-12-23", "2026-12-24"]
            assert all(day["source_pages"] == 1 and day["source_complete"] for day in state["coverage"]["days"])
            assert state["coverage"]["days"][0]["source_records"] == 0, "empty first day must be confirmed automatically"
            assert {x["source_id"] for x in state["registries"]["new"]} == {"d-auto-23", "d-auto-24"}
            assert {x["source_id"] for x in state["registries"]["myclio_new"]} == {"m-auto-24"}
            assert {"journal:2026-12-22", "journal:2026-12-23", "journal:2026-12-24"}.issubset(set(PanelHandler.events)), PanelHandler.events
            assert len([item for c in browser.contexts for item in c.pages if "/journal" in item.url]) == 1, "automatic reading must not need manual date tabs"
            saved = report(state)["production_import"]
            assert saved["dikidi_read_mode"] == "AUTOMATIC_SEQUENTIAL_VISIBLE_JOURNAL_UI"
            assert saved["dikidi_dates_requested"] == saved["dikidi_dates_read"] == 3 and saved["manual_date_tabs_required"] is False
            screenshot(page, "40-automatic-three-days-one-journal-tab", "READY")

            for source_id in ("d-auto-23", "d-auto-24"):
                page.locator(f'tr[data-source-id="{source_id}"] .transfer-direction-select').select_option(label="Ногтевой сервис")
                wait_state(api, lambda s, sid=source_id: next(x for x in s["registries"]["new"] if x["source_id"] == sid)["batch_ready"], f"automatic queue direction {source_id}")
            wait_until(lambda: page.locator("#addAllButton").is_enabled(), 20, "automatically discovered inbound records transferable")

            page.locator('[data-registry="myclio_new"]').click()
            page.locator('tr[data-source-id="m-auto-24"] .transfer-one').click()
            state = api.idle("AWAITING_CONFIRMATION", 120)
            assert state["selection"]["plan"]["payload"]["date"] == "2026-12-24"
            dikidi = next(item for item in page.context.pages if "/journal" in item.url)
            assert "date=2026-12-24" in dikidi.url and dikidi.locator("#dc-date").input_value() == "2026-12-24"
            assert PanelHandler.create_attempts == 0
            confirm_ui(page, api); state = api.idle("SUCCESS", 180)
            created = state["last_sync"]["added"][0]
            assert created["myclio_id"] == "m-auto-24" and created["dikidi_id"] == "dikidi-created-001"
            assert created["read_back_verified"] is True and PanelHandler.create_attempts == 1
            assert any(row["source_id"] == "dikidi-created-001" and row["date"] == "2026-12-24" for row in PanelHandler.transfer_records["2026-12-24"])
            screenshot(page, "41-automatic-later-date-outbound-read-back", "SUCCESS")

            state = refresh_ready(page, api)
            assert state["coverage"]["complete"] is True and state["scan"]["myclio_new_count"] == 0
            assert state["scan"]["new_count"] == 2 and state["scan"]["linked_count"] == 1
            assert state["registries"]["linked"][0]["source_id"] == "dikidi-created-001"
            screenshot(page, "42-automatic-refresh-no-reverse-echo", "READY")
            assert process.poll() is None and not page.is_closed(); assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_AUTOMATIC_PERIOD_PASS: one initial DIKIDI tab, all three dates including empty, both queues, later-date Save, new ID, read-back, no echo")
    finally:
        stop_panel(process, api)


def coverage_source_flow(server, chrome, root):
    configure_transfer_fixture("batch"); PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = True
    process, runtime, api, data, output = start_panel(server, chrome, root, "coverage-source", now=NORMAL_NOW, seed=seed_two_way)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            state = refresh_transfer_window(page, browser, server, api)
            assert state["coverage"]["complete"] is False and state["coverage"]["source_complete"] is False
            assert state["coverage"]["target_complete"] is True and "2026-12-22" in state["coverage"]["missing_source_dates"]
            assert {x["source_id"] for x in state["registries"]["new"]} == {"d-new-2", "d-skip"}
            assert {x["source_id"] for x in state["registries"]["myclio_new"]} == {"m-out-1", "m-out-2", "m-skip"}
            assert all(x["coverage_blocked"] for x in state["registries"]["new"] + state["registries"]["myclio_new"])
            page.locator('[data-registry="new"]').click()
            assert page.locator("#addAllButton").is_disabled()
            assert page.locator('tr[data-source-id="d-new-2"] .transfer-one').is_disabled()
            status, rejected = api.call("/api/transfer-one", {"direction": "dikidi_to_myclio", "source_id": "d-new-2"})
            assert status == 409 and "покрытие" in rejected["error"].lower()
            status, rejected = api.call("/api/transfer-all", {"direction": "dikidi_to_myclio", "confirmation": "ДОБАВИТЬ ВСЁ"})
            assert status == 409 and "покрытие" in rejected["error"].lower()
            page.locator('[data-registry="myclio_new"]').click()
            assert page.locator("#addAllButton").is_disabled()
            assert page.locator('tr[data-source-id="m-out-1"] .transfer-one').is_disabled()
            status, rejected = api.call("/api/transfer-one", {"direction": "myclio_to_dikidi", "source_id": "m-out-1"})
            assert status in (404, 409) and PanelHandler.create_attempts == 0
            status, rejected = api.call("/api/transfer-all", {"direction": "myclio_to_dikidi", "confirmation": "ДОБАВИТЬ ВСЁ"})
            assert status == 409 and "покрытие" in rejected["error"].lower()
            assert state["test_stats"]["save_requests"] == 0 and PanelHandler.create_attempts == 0
            screenshot(page, "34-source-coverage-blocks-both-directions", "READY")
            PanelHandler.hard_failure = False
            for journal in [p for c in browser.contexts for p in c.pages if "/journal" in p.url]:
                journal.reload(wait_until="domcontentloaded")
            state = refresh_ready(page, api)
            assert state["coverage"]["complete"] is True and state["scan"]["new_count"] == 3
            assert state["test_stats"]["save_requests"] == 0 and PanelHandler.create_attempts == 0
            assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_COVERAGE_SOURCE_TWO_WAY_PASS: incomplete DIKIDI disables both queues, direct APIs and Add all without Save")
    finally:
        PanelHandler.hard_failure = False
        stop_panel(process, api)


def coverage_target_flow(server, chrome, root):
    configure_transfer_fixture("target-coverage"); PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False
    process, runtime, api, data, output = start_panel(server, chrome, root, "coverage-target", now=NORMAL_NOW, seed=seed_target_coverage)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            open_coverage_pages(browser, server, ["2026-12-22", "2026-12-23"])
            page.locator("#windowStart").fill("2026-12-22T00:00"); page.locator("#windowEnd").fill("2026-12-24T00:00")
            state = refresh_ready(page, api)
            assert state["coverage"]["complete"] is True
            myclio = next(p for p in page.context.pages if "/app/manage.html" in p.url)
            myclio.locator('.mng-dc[data-d="2026-12-22"]').click()
            myclio.locator('.mng-ev[data-bid="m-existing-22"]').wait_for(state="visible")
            myclio.evaluate("""() => {
              const duplicate = () => {
                const rows = Array.from(document.querySelectorAll('.mng-ev[data-bid="m-existing-22"]'));
                if (rows.length === 1) rows[0].parentNode.appendChild(rows[0].cloneNode(true));
              };
              if (window.__targetCoverageObserver) window.__targetCoverageObserver.disconnect();
              window.__targetCoverageObserver = new MutationObserver(duplicate);
              window.__targetCoverageObserver.observe(document.documentElement, {childList:true,subtree:true});
              duplicate();
              if (document.querySelectorAll('.mng-ev[data-bid="m-existing-22"]').length !== 2)
                throw Error('Target coverage fixture row is absent');
            }""")
            page.locator("#windowStart").fill("2026-12-22T00:00"); page.locator("#windowEnd").fill("2026-12-24T00:00")
            state = refresh_ready(page, api)
            assert state["coverage"]["complete"] is False and state["coverage"]["source_complete"] is True
            assert state["coverage"]["target_complete"] is False and state["coverage"]["missing_target_dates"] == ["2026-12-22"]
            assert {x["source_id"] for x in state["registries"]["new"]} == {"d-target-23"}
            assert {x["source_id"] for x in state["registries"]["myclio_new"]} == {"m-new-23"}
            page.locator('[data-registry="new"]').click()
            assert page.locator("#addAllButton").is_disabled() and page.locator('tr[data-source-id="d-target-23"] .transfer-one').is_disabled()
            status, rejected = api.call("/api/transfer-one", {"direction": "dikidi_to_myclio", "source_id": "d-target-23"})
            assert status == 409 and "покрытие" in rejected["error"].lower()
            status, rejected = api.call("/api/transfer-all", {"direction": "dikidi_to_myclio", "confirmation": "ДОБАВИТЬ ВСЁ"})
            assert status == 409 and "покрытие" in rejected["error"].lower()
            page.locator('[data-registry="myclio_new"]').click()
            assert page.locator("#addAllButton").is_disabled() and page.locator('tr[data-source-id="m-new-23"] .transfer-one').is_disabled()
            status, rejected = api.call("/api/transfer-one", {"direction": "myclio_to_dikidi", "source_id": "m-new-23"})
            assert status in (404, 409) and PanelHandler.create_attempts == 0
            status, rejected = api.call("/api/transfer-all", {"direction": "myclio_to_dikidi", "confirmation": "ДОБАВИТЬ ВСЁ"})
            assert status == 409 and "покрытие" in rejected["error"].lower()
            assert state["test_stats"]["save_requests"] == 0 and PanelHandler.create_attempts == 0
            try:
                screenshot(page, "35-target-coverage-blocks-both-directions", "READY")
            except Exception:
                (EVIDENCE / "coverage-target-ui-debug.json").write_text(json.dumps({
                    "body_operation": page.locator("body").get_attribute("data-operation"),
                    "body_ready": page.locator("body").get_attribute("data-ready"),
                    "errors": errors, "bad_http": bad_http, "state": api.state()
                }, ensure_ascii=False, indent=2), encoding="utf-8")
                page.screenshot(path=str(EVIDENCE / "coverage-target-ui-debug.png"), full_page=True)
                raise
            myclio.reload(wait_until="networkidle")
            state = refresh_ready(page, api)
            assert state["coverage"]["complete"] is True and state["scan"]["new_count"] == 1 and state["scan"]["myclio_new_count"] == 2
            assert state["test_stats"]["save_requests"] == 0 and PanelHandler.create_attempts == 0
            assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_COVERAGE_TARGET_TWO_WAY_PASS: incomplete MYCLIO disables both queues, direct APIs and Add all without Save")
    finally:
        stop_panel(process, api)


def batch_failure_progress_flow(server, chrome, root):
    configure_transfer_fixture("batch-failure"); PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False
    process, runtime, api, data, output = start_panel(server, chrome, root, "batch-failure", now=NORMAL_NOW, seed=seed_empty_myclio)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            state = refresh_transfer_window(page, browser, server, api)
            assert [x["source_id"] for x in state["registries"]["new"]] == ["d-fail-1", "d-fail-2", "d-fail-3"]
            assert state["scan"]["myclio_new_count"] == 0
            for source_id in ("d-fail-1", "d-fail-2", "d-fail-3"):
                page.locator(f'tr[data-source-id="{source_id}"] .transfer-direction-select').select_option(label="Ногтевой сервис")
                wait_state(api, lambda s, sid=source_id: next(x for x in s["registries"]["new"] if x["source_id"] == sid)["batch_ready"], f"failure batch direction {source_id}")

            myclio = next(p for p in page.context.pages if "/app/manage.html" in p.url)
            save_payloads = []
            def control_save(route):
                request = route.request
                payload = request.post_data_json if request.method == "POST" else None
                if not isinstance(payload, dict) or payload.get("action") != "save":
                    route.continue_(); return
                save_payloads.append(payload)
                time.sleep(2.4)
                if payload.get("client") == "ТЕСТ ПАКЕТ ВТОРОЙ ОШИБКА":
                    route.fulfill(status=422, content_type="application/json; charset=utf-8",
                                  body=json.dumps({"ok": False, "err": "Контролируемый отказ второго Save"}, ensure_ascii=False))
                    return
                route.continue_()
            myclio.route("**/api/manage.php", control_save)
            wait_until(lambda: page.locator("#addAllButton").is_enabled(), 20, "failure batch Add all enabled")
            page.locator("#addAllButton").click(); page.locator("#batchDialog").wait_for(state="visible")
            assert "3 новых запис" in page.locator("#batchRecord").inner_text()
            page.locator("#batchConfirmInput").fill("ДОБАВИТЬ ВСЁ"); page.locator("#batchConfirmButton").click()
            wait_until(lambda: page.locator("body").get_attribute("data-operation") == "BATCH_RUNNING", 30, "batch running UI")
            wait_until(lambda: page.locator('#addedList [data-result-status="QUEUED"]').count() == 3, 30, "all rows initially queued")
            assert "Сохранение не запускалось" not in page.locator("#addedList").inner_text()
            screenshot(page, "36-batch-progress-all-queued", "BATCH_RUNNING")
            wait_until(lambda: page.locator('#addedList [data-result-status="SUCCESS"]').count() == 1 and
                       page.locator('#addedList [data-result-status="QUEUED"]').count() == 2, 45, "first success and remaining queue visible")
            assert "d-fail-1" in page.locator('#addedList [data-result-status="SUCCESS"]').inner_text()
            assert page.locator("#addedCount").inner_text() == "1"
            assert "подтверждено read-back 1 из 3" in page.locator("#lastSyncMessage").inner_text()
            screenshot(page, "37-batch-progress-success-and-queued", "BATCH_RUNNING")

            state = api.idle("ERROR", 240)
            wait_until(lambda: page.locator("body").get_attribute("data-operation") == "ERROR", 30, "batch error UI")
            results = {x["source_id"]: x for x in state["last_sync"]["transfer_results"]}
            assert [results[x]["status"] for x in ("d-fail-1", "d-fail-2", "d-fail-3")] == ["SUCCESS", "ERROR", "NOT_RUN"]
            assert results["d-fail-1"]["read_back_verified"] is True and results["d-fail-1"]["target_id"]
            assert not results["d-fail-2"]["read_back_verified"] and not results["d-fail-3"]["read_back_verified"]
            assert state["last_sync"]["status"] == "PARTIAL" and state["last_sync"]["added_count"] == 1
            assert [x["client"] for x in save_payloads] == ["ТЕСТ ПАКЕТ ПЕРВЫЙ", "ТЕСТ ПАКЕТ ВТОРОЙ ОШИБКА"], save_payloads
            assert state["test_stats"]["save_requests"] == 1 and state["test_stats"]["created_records"] == 1
            assert PanelHandler.create_attempts == 0
            assert page.locator('#addedList [data-result-status="ERROR"]').count() == 1
            assert page.locator('#addedList [data-result-status="NOT_RUN"]').count() == 1
            screenshot(page, "38-batch-error-not-run", "ERROR")

            links = json.loads((data / "panel-record-links.json").read_text(encoding="utf-8"))["items"]
            assert len(links) == 1
            link = next(iter(links.values()))
            assert link["dikidi_id"] == "d-fail-1" and link["confirmed_by_read_back"] is True
            assert link["created_by_direction"] == "dikidi_to_myclio"
            bookings = json.loads((data / "myclio-staging" / "bookings.json").read_text(encoding="utf-8"))["items"]
            assert len(bookings) == 1 and "DIKIDI ID: d-fail-1" in bookings[0]["comment"]
            state = refresh_ready(page, api)
            assert state["scan"]["linked_count"] == 1
            assert [x["source_id"] for x in state["registries"]["new"]] == ["d-fail-2", "d-fail-3"]
            assert state["scan"]["myclio_new_count"] == 0
            assert len(save_payloads) == 2 and state["test_stats"]["save_requests"] == 1
            assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_BATCH_ERROR_PROGRESS_PASS: visible QUEUED progress, first mapping kept, second ERROR once, third NOT_RUN, no retry")
    finally:
        stop_panel(process, api)


def myclio_review_visible_flow(server, chrome, root):
    configure_transfer_fixture("single"); PanelHandler.events.clear(); PanelHandler.detail_stress = False; PanelHandler.hard_failure = False
    process, runtime, api, data, output = start_panel(server, chrome, root, "myclio-review", now=NORMAL_NOW, seed=seed_myclio_review)
    try:
        with sync_playwright() as p:
            browser, page, errors, bad_http = attach_panel(p, runtime); api.idle("READY_EMPTY")
            state = refresh_transfer_window(page, browser, server, api)
            assert state["scan"]["review_count"] == 0 and state["scan"]["myclio_review_count"] == 2
            review = {x["source_id"]: x for x in state["registries"]["myclio_review"]}
            assert review["m-canceled"]["kind"] == "blocked"
            assert review["m-unconfirmed"]["kind"] == "linked_source_unconfirmed"
            assert review["m-unconfirmed"]["linked_dikidi_id"] == "absent-source"
            page.locator('[data-registry="review"]').click()
            try:
                wait_until(lambda: page.locator("#recordsBody tr").count() == 2, 20, "both MYCLIO review rows visible")
            except Exception:
                (EVIDENCE / "myclio-review-ui-debug.json").write_text(json.dumps({
                    "errors": errors, "bad_http": bad_http, "rows": page.locator("#recordsBody tr").count(),
                    "review_count_text": page.locator("#reviewCount").inner_text(),
                    "active_tab": page.locator('[data-registry="review"]').get_attribute("aria-selected"),
                    "table_hidden": page.locator("#tableWrap").get_attribute("class"),
                    "filter_empty": page.locator("#filterEmpty").get_attribute("class"),
                    "state": api.state()
                }, ensure_ascii=False, indent=2), encoding="utf-8")
                page.screenshot(path=str(EVIDENCE / "myclio-review-ui-debug.png"), full_page=True)
                raise
            assert page.locator("#reviewCount").inner_text() == "2"
            assert page.locator('tr[data-source-id="m-canceled"]').is_visible()
            assert page.locator('tr[data-source-id="m-unconfirmed"]').is_visible()
            assert page.locator('#recordsBody .row-action').count() == 0
            assert "отмена" in page.locator('tr[data-source-id="m-canceled"]').inner_text().lower()
            assert "источник" in page.locator('tr[data-source-id="m-unconfirmed"]').inner_text().lower()
            for source_id in ("m-canceled", "m-unconfirmed"):
                status, rejected = api.call("/api/transfer-one", {"direction": "myclio_to_dikidi", "source_id": source_id})
                assert status == 404 and PanelHandler.create_attempts == 0
            assert state["test_stats"]["save_requests"] == 0 and PanelHandler.create_attempts == 0
            screenshot(page, "39-myclio-review-visible-read-only", "READY")
            assert_chrome_clean(page, errors, bad_http); close_test_browser(browser)
        print("PANEL_MYCLIO_REVIEW_VISIBLE_PASS: canceled and unconfirmed MYCLIO rows visible read-only, no transfer or Save")
    finally:
        stop_panel(process, api)


def main():
    production_source = (ROOT / "src" / "ProductionBridge.cs").read_text(encoding="utf-8")
    rolling_source = (ROOT / "src" / "ProductionBridgeRollingAccess.cs").read_text(encoding="utf-8")
    panel_source = (ROOT / "src" / "PanelBridge.cs").read_text(encoding="utf-8")
    server_source = (ROOT / "src" / "PanelServer.cs").read_text(encoding="utf-8")
    assert production_source.count("save.click();") == 1
    assert rolling_source.count("await ClickSaveOnceAsync") == 2
    assert "PanelImportRollingOnceWithRecoveryAsync" in panel_source and "PanelPrefillRollingMyclioFormAsync" in panel_source
    assert "PanelUpdateRollingOnceWithRecoveryAsync" in panel_source and "PanelPrefillRollingUpdateMyclioFormAsync" in panel_source
    assert "TryResolveDuplicate" in panel_source and "automatic_delete_or_replace" in panel_source
    assert "options.Listen(IPAddress.Loopback" in server_source and "Access-Control-Allow-Origin" not in server_source
    assert "document.cookie" not in panel_source and "localStorage" not in panel_source and "sessionStorage" not in panel_source
    assert "PanelReadTargetDayStateViaUiAsync" not in panel_source
    chrome = os.environ["MYCLIO_TEST_WINDOWS_CHROME"] if WINDOWS_EXE else sorted(glob.glob("/opt/ms-playwright/chromium-*/chrome-linux64/chrome"))[-1]
    server = ThreadingHTTPServer(("127.0.0.1", 0), PanelHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            available = {"normal": normal_flow, "degraded": degraded_read_flow, "unknown": unknown_flow,
                         "save-error": save_error_flow, "time-block": time_block_flow,
                         "direction-guard": direction_guard_flow, "update-unknown": update_unknown_flow,
                         "update-mutation": update_mutation_flow, "update-date": update_date_flow,
                         "duplicates": duplicates_flow, "single-two-way": single_two_way_flow,
                         "outbound-unknown": outbound_unknown_flow, "outbound-transport-retry": outbound_transport_retry_flow,
                         "two-way-batch": two_way_batch_flow, "automatic-period": automatic_period_flow,
                         "coverage-source": coverage_source_flow, "coverage-target": coverage_target_flow,
                         "batch-failure-progress": batch_failure_progress_flow, "myclio-review-visible": myclio_review_visible_flow}
            selected = os.environ.get("MYCLIO_TEST_FLOWS", ",".join(available)).split(",")
            for name in selected: available[name.strip()](server, chrome, root)
            if WINDOWS_EXE: print("PANEL_V73_WINDOWS_EXECUTABLE_SUITE_PASS: " + ", ".join(selected))
    finally:
        PanelHandler.detail_stress = False; PanelHandler.hard_failure = False; PanelHandler.fixture_mode = "normal"
        PanelHandler.transfer_records = {}; PanelHandler.drop_create_response_once = False; PanelHandler.transport_retry = False
        server.shutdown(); server.server_close(); thread.join(timeout=5)


if __name__ == "__main__": main()
