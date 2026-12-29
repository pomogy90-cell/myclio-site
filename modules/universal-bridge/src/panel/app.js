(() => {
  'use strict';
  const panelKey = document.querySelector('meta[name="myclio-panel-key"]').content;
  const $ = id => document.getElementById(id);
  let state = null;
  let activeRegistry = 'new';
  let activeReviewId = '';
  let activeTargetId = '';
  let reviewRenderKey = '';
  let actionInFlight = false;
  let pollInFlight = false;
  let disconnectShown = false;
  let confirmSource = '';
  let timeframeInitialized = false;
  let batchDirection = '';
  const staffPhoneDrafts = Object.create(null);

  const labels = {
    STARTING: 'ЗАПУСК', READY_EMPTY: 'ГОТОВО', READY: 'ГОТОВО', SELECTED: 'ВЫБРАНО',
    REFRESHING: 'ЧТЕНИЕ', PREPARING: 'ПОДГОТОВКА', AWAITING_DIRECTION: 'ВЫБОР НАПРАВЛЕНИЯ', AWAITING_CONFIRMATION: 'ПОДТВЕРЖДЕНИЕ',
    SAVING: 'СОХРАНЕНИЕ', BATCH_RUNNING: 'ПАКЕТНЫЙ ПЕРЕНОС', SUCCESS: 'ДОБАВЛЕНО', NO_CHANGES: 'БЕЗ ИЗМЕНЕНИЙ',
    CANCELED: 'ОТМЕНЕНО', ERROR: 'ОШИБКА'
  };
  const kindLabels = {
    new: 'Новая', linked: 'Уже связаны', manual_linked: 'Связь выбрана вами',
    technical_duplicate: 'Технический дубль', possible_match: 'Возможное совпадение',
    conflict: 'Конфликт полей', blocked: 'Требует проверки', source_conflict: 'Разные данные DIKIDI',
    postponed: 'Решение отложено', resolution_stale: 'Решение устарело',
    linked_source_unconfirmed: 'Источник связи не подтверждён'
  };
  const fieldLabels = {
    date: 'Дата', start: 'Начало', end: 'Окончание', client: 'Клиент', phone: 'Телефон',
    service: 'Услуга', staff: 'Специалист', status: 'Статус'
  };

  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  async function request(path, options = {}) {
    const response = await fetch(path, {
      method: options.method || 'GET',
      headers: { 'X-Panel-Key': panelKey, 'Content-Type': 'application/json' },
      body: options.body ? JSON.stringify(options.body) : undefined,
      cache: 'no-store'
    });
    let payload;
    try { payload = await response.json(); }
    catch { throw new Error(`Локальный мост вернул нечитаемый ответ (${response.status}).`); }
    if (payload.state) applyState(payload.state);
    else if (path === '/api/state') applyState(payload);
    if (!response.ok || payload.ok === false) throw new Error(payload.error || `Операция отклонена (${response.status}).`);
    disconnectShown = false;
    return payload;
  }

  function toast(message, kind = 'error') {
    const item = node('div', `toast ${kind}`, message);
    $('toastRegion').appendChild(item);
    setTimeout(() => item.remove(), 6000);
  }

  function localDisconnect(error) {
    $('topStatusText').textContent = 'СВЯЗЬ ПОТЕРЯНА';
    $('operationMessage').textContent = 'Панель открыта, но локальный мост не отвечает. Не повторяйте сохранение вручную: проверьте окно программы.';
    if (!disconnectShown) {
      toast(error.message || 'Локальный мост не отвечает.');
      disconnectShown = true;
    }
  }

  function applyState(next) {
    state = next;
    initializeTimeframe(next.suggested_window);
    document.body.dataset.operation = next.operation.code;
    document.body.dataset.ready = 'true';
    render();
  }

  function setDot(element, kind) { element.className = 'status-dot' + (kind ? ' ' + kind : ''); }
  function statusKind(code) {
    if (['REFRESHING', 'PREPARING', 'SAVING', 'BATCH_RUNNING', 'STARTING'].includes(code)) return 'busy';
    if (['SUCCESS', 'READY', 'SELECTED'].includes(code)) return 'ok';
    if (code === 'ERROR') return 'error';
    if (['AWAITING_DIRECTION', 'AWAITING_CONFIRMATION', 'NO_CHANGES', 'CANCELED', 'READY_EMPTY'].includes(code)) return 'warn';
    return '';
  }

  function formatDateTime(value) {
    if (!value) return '';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }
  function formatDate(value) {
    if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return value || '—';
    return `${value.slice(8, 10)}.${value.slice(5, 7)}.${value.slice(0, 4)}`;
  }
  function duration(record) {
    if (!record.start || !record.end) return record.duration_minutes ? `${record.duration_minutes} мин` : '—';
    const [sh, sm] = record.start.split(':').map(Number);
    const [eh, em] = record.end.split(':').map(Number);
    const minutes = eh * 60 + em - sh * 60 - sm;
    return minutes > 0 ? `${minutes} мин` : '—';
  }
  function interval(record) { return `${record.start || '—'}–${record.end || '—'}`; }
  function moscowInputValue(date) {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Europe/Moscow', year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
    }).formatToParts(date);
    const value = {};
    parts.forEach(part => { if (part.type !== 'literal') value[part.type] = part.value; });
    return `${value.year}-${value.month}-${value.day}T${value.hour}:${value.minute}`;
  }
  function initializeTimeframe(suggested) {
    if (timeframeInitialized) return;
    const serverStart = suggested && suggested.start_local_input;
    const serverEnd = suggested && suggested.end_local_input;
    if (serverStart && serverEnd) {
      $('windowStart').value = serverStart;
      $('windowEnd').value = serverEnd;
    } else {
      const now = new Date();
      $('windowStart').value = moscowInputValue(now);
      $('windowEnd').value = moscowInputValue(new Date(now.getTime() + 7 * 86400000));
    }
    timeframeInitialized = true;
  }
  function entries(registry) { return state.registries[registry] || []; }
  function allInWindow() {
    return [...entries('new'), ...entries('myclio_new'), ...entries('review'), ...entries('myclio_review'), ...entries('linked')];
  }
  function directionForRegistry(registry = activeRegistry) {
    return registry === 'new' ? 'dikidi_to_myclio' : registry === 'myclio_new' ? 'myclio_to_dikidi' : '';
  }
  function directionTitle(direction) { return direction === 'dikidi_to_myclio' ? 'DIKIDI → MYCLIO' : 'MYCLIO → DIKIDI'; }
  function transferableRecords(direction) {
    const registry = direction === 'dikidi_to_myclio' ? 'new' : 'myclio_new';
    return entries(registry).filter(record => record.eligible && !record.skipped);
  }
  function batchBlockReason(direction) {
    if (!state.scan.has_data) return 'Сначала обновите обе очереди.';
    if (state.scan.stale) return 'Перед пакетным переносом обновите реестр.';
    if (!state.coverage.complete) return 'Сначала устраните пробелы покрытия окна.';
    if (state.operation.busy || state.selection.awaiting_confirmation || state.selection.awaiting_direction || actionInFlight) return 'Дождитесь завершения текущей операции.';
    const candidates = transferableRecords(direction);
    if (!candidates.length) return 'Нет доступных записей: всё перенесено или отмечено «Не переносить».';
    if (direction === 'dikidi_to_myclio' && candidates.some(record => !record.batch_ready))
      return 'Выберите направление MYCLIO у каждой непропущенной записи.';
    return '';
  }

  function render() {
    if (!state) return;
    const { operation, browser, scan, selection, last_sync: lastSync, coverage } = state;
    const busy = operation.busy;
    const awaiting = selection.awaiting_confirmation;
    const awaitingDirection = selection.awaiting_direction;
    $('versionLabel').textContent = state.version;
    $('windowRange').textContent = scan.has_data ? `${state.window.start_local_display} → ${state.window.end_local_display}` : 'Задайте начало и конец';
    $('windowTimezone').textContent = `${state.window.timezone || 'Europe/Moscow'} · [начало; конец)`;
    $('topStatusText').textContent = labels[operation.code] || operation.code;
    setDot($('topStatus').querySelector('.status-dot'), statusKind(operation.code));
    $('operationCode').textContent = labels[operation.code] || operation.code;
    $('operationMessage').textContent = operation.message;
    setDot($('operationDot'), statusKind(operation.code));
    $('operationProgress').classList.toggle('hidden', !busy);
    $('modeLabel').textContent = state.self_test ? 'ИЗОЛИРОВАННЫЙ АВТОТЕСТ · ВЫБРАННЫЙ ПЕРИОД' : 'РАБОЧИЕ MYCLIO И DIKIDI · ТОЛЬКО ПОДТВЕРЖДЁННЫЕ SAVE';

    $('myclioLed').className = 'connection-led ' + (browser.myclio_tab_open ? 'on' : 'off');
    $('dikidiLed').className = 'connection-led ' + (browser.dikidi_tab_open ? 'on' : 'off');
    $('myclioState').textContent = browser.myclio_tab_open ? (state.self_test ? 'стенд' : 'открыта') : 'не найдена';
    $('dikidiState').textContent = browser.dikidi_tab_open ? 'чтение + новые' : 'не найдена';

    $('refreshButton').disabled = busy || awaiting || awaitingDirection || actionInFlight;
    $('refreshButton').querySelector('span').textContent = operation.code === 'REFRESHING' ? 'Читаем период…' : 'Обновить';
    $('syncButton').disabled = !selection.can_sync || actionInFlight;
    $('syncButton').querySelector('span').textContent = operation.code === 'PREPARING' ? 'Заполняем…' : awaitingDirection ? 'Заполнить услугу' : 'Синхронизировать';
    $('cancelPendingButton').classList.toggle('hidden', !(awaiting || awaitingDirection));
    $('cancelPendingButton').disabled = busy || actionInFlight;
    $('windowStart').disabled = busy || awaiting || awaitingDirection || actionInFlight;
    $('windowEnd').disabled = busy || awaiting || awaitingDirection || actionInFlight;
    $('timeframeNote').textContent = awaitingDirection
      ? 'Сначала выберите направление в MYCLIO и завершите подготовку.'
      : 'При обновлении панель сама прочитает все даты DIKIDI и MYCLIO. Максимум 31 день.';
    const selected = selectedRecord();
    const awaitingTarget = selection.prepared_mode === 'dikidi_create' ? 'DIKIDI' : 'MYCLIO';
    $('actionHint').textContent = awaitingDirection
      ? 'В MYCLIO выберите направление, затем нажмите «Заполнить услугу». Сохранения ещё не было.'
      : awaiting
      ? `Проверьте форму ${awaitingTarget} и подтвердите или отмените сохранение.`
      : selection.needs_refresh
        ? 'Перед новым переносом обновите реестр.'
        : selection.write_blocked_reason
          ? selection.write_blocked_reason
          : !coverage.complete && scan.has_data
            ? 'Сначала устраните пробелы покрытия окна.'
            : selected
              ? selected.direction === 'myclio_to_dikidi'
                ? 'Подготовлена видимая форма DIKIDI. Сохранение только после отдельного подтверждения.'
                : 'Первый шаг только заполнит форму MYCLIO, без сохранения.'
              : 'Нажмите «Перенести» у нужной записи или решите «Не переносить».';

    $('metricTotal').textContent = scan.has_data ? scan.records_discovered : '—';
    $('metricRead').textContent = scan.has_data ? `${scan.details_read}/${scan.records_discovered}` : '—';
    $('metricEligible').textContent = scan.has_data ? scan.eligible_count : '—';
    $('newCount').textContent = scan.new_count;
    $('myclioNewCount').textContent = scan.myclio_new_count;
    $('reviewCount').textContent = scan.review_count + scan.myclio_review_count;
    $('linkedCount').textContent = scan.linked_count;
    $('lastRefresh').textContent = scan.last_refresh_at_utc ? `Окно зафиксировано ${formatDateTime(scan.last_refresh_at_utc)}` : 'Ещё не обновлялось';
    $('staleBanner').classList.toggle('hidden', !scan.stale || !scan.has_data);
    $('loadingState').classList.toggle('hidden', !(busy && !scan.has_data));
    $('emptyState').classList.toggle('hidden', scan.has_data || busy);
    renderCoverage();
    renderBatchToolbar();
    renderRecords();
    renderReviewDetail();
    renderSelection();
    renderLastSync(lastSync);
    renderConfirmation();
  }

  function renderCoverage() {
    const { coverage, scan, write_policy: policy } = state;
    const incomplete = scan.has_data && !coverage.complete;
    $('coverageBanner').classList.toggle('hidden', !incomplete);
    if (incomplete) {
      const source = coverage.missing_source_dates || [];
      const target = coverage.missing_target_dates || [];
      $('coverageText').textContent = 'Панель автоматически прошла доступные даты, но часть интерфейса не подтвердила чтение. Повторите «Обновить» после восстановления страницы; открывать каждую дату вручную не требуется. Пустой день засчитывается, если его дата видна.';
      $('coverageDates').textContent = `DIKIDI: ${source.length ? source.map(formatDate).join(', ') : 'все даты прочитаны'} · MYCLIO: ${target.length ? target.map(formatDate).join(', ') : 'все даты прочитаны'}`;
    }
    $('writePolicyBanner').classList.toggle('hidden', state.self_test);
    $('writePolicyBanner').textContent = state.self_test ? '' : policy.message;
  }

  function renderBatchToolbar() {
    const direction = directionForRegistry();
    $('directionToolbar').classList.toggle('hidden', !direction);
    if (!direction) return;
    const records = entries(activeRegistry);
    const candidates = transferableRecords(direction);
    const skipped = records.filter(record => record.skipped).length;
    const blockedReason = batchBlockReason(direction);
    $('activeDirectionTitle').textContent = directionTitle(direction);
    $('addAllButton').textContent = direction === 'dikidi_to_myclio' ? 'Добавить всё в MYCLIO' : 'Добавить всё в DIKIDI';
    $('addAllButton').disabled = !!blockedReason;
    $('addAllButton').title = blockedReason || `Последовательно перенести ${candidates.length} новых записей с read-back`;
    $('batchHint').textContent = blockedReason
      ? blockedReason
      : direction === 'dikidi_to_myclio'
        ? `К переносу ${candidates.length}; пропущено вами ${skipped}. Направление выбрано у каждой записи.`
        : `К переносу ${candidates.length}; пропущено вами ${skipped}. Каждая запись получит отдельный Save и read-back.`;
  }

  function appendTransferControls(container, record, direction) {
    const locked = state.operation.busy || state.selection.awaiting_confirmation || state.selection.awaiting_direction || state.selection.needs_refresh || actionInFlight;
    const transfer = node('button', 'row-action transfer-one', 'Перенести');
    transfer.type = 'button';
    transfer.disabled = locked || !record.transfer_allowed;
    transfer.title = record.skipped ? 'Сначала нажмите «Вернуть».' : record.transfer_allowed ? `Подготовить перенос ${directionTitle(direction)}` : 'Запись сейчас недоступна для переноса.';
    transfer.addEventListener('click', () => startSingleTransfer(direction, record.source_id));
    container.appendChild(transfer);
    const decision = node('button', 'row-action transfer-decision', record.skipped ? 'Вернуть' : 'Не переносить');
    decision.type = 'button';
    decision.disabled = locked;
    decision.addEventListener('click', () => setTransferDecision(direction, record.source_id, record.skipped ? 'include' : 'skip'));
    container.appendChild(decision);
  }

  function renderRecords() {
    const visibleRecords = activeRegistry === 'review' ? [...entries('review'), ...entries('myclio_review')] : entries(activeRegistry);
    const records = visibleRecords.slice().sort((a, b) => `${a.date} ${a.start} ${a.source_id}`.localeCompare(`${b.date} ${b.start} ${b.source_id}`, 'ru'));
    $('tableWrap').classList.toggle('hidden', !state.scan.has_data || records.length === 0);
    $('filterEmpty').classList.toggle('hidden', !state.scan.has_data || records.length > 0);
    const body = $('recordsBody');
    const activePhoneInput = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.staffPhoneFor : '';
    const phoneCaret = activePhoneInput ? document.activeElement.selectionStart : 0;
    body.replaceChildren();
    for (const record of records) {
      const isReview = activeRegistry === 'review';
      const isLinked = activeRegistry === 'linked';
      const row = node('tr', 'record-row' + (record.selected || activeReviewId === record.source_id ? ' selected' : '') + (!record.eligible && !isLinked ? ' blocked' : ''));
      row.dataset.sourceId = record.source_id;
      row.dataset.kind = record.kind;
      const actionCell = node('td');
      if (activeRegistry === 'new' || activeRegistry === 'myclio_new') {
        const tools = node('div', 'row-transfer-tools');
        if (activeRegistry === 'new') {
          const radio = node('input', 'record-radio');
          radio.type = 'radio'; radio.name = 'record-selection'; radio.checked = record.selected;
          radio.disabled = !record.eligible || record.skipped || state.operation.busy || state.selection.awaiting_confirmation || state.selection.awaiting_direction || state.selection.needs_refresh || actionInFlight;
          radio.setAttribute('aria-label', `Выбрать ${formatDate(record.date)} ${interval(record)}, ${record.client || 'запись без клиента'}`);
          radio.addEventListener('change', () => selectRecord(record.source_id));
          tools.appendChild(radio);
        }
        appendTransferControls(tools, record, directionForRegistry());
        actionCell.appendChild(tools);
      } else if (isReview && record.direction === 'myclio_to_dikidi') {
        actionCell.appendChild(node('span', 'sub-line', 'Только чтение'));
      } else {
        const open = node('button', 'row-action', isReview ? 'Проверить' : 'Открыть');
        open.type = 'button';
        open.dataset.sourceId = record.source_id;
        open.addEventListener('click', () => openReview(record.source_id, isLinked ? record.existing_internal_id : ''));
        actionCell.appendChild(open);
      }
      row.appendChild(actionCell);

      const main = node('td');
      main.appendChild(node('div', 'date-line', formatDate(record.date)));
      main.appendChild(node('div', 'time-line', interval(record)));
      main.appendChild(node('div', 'client-line', record.record_type === 'time_block' ? (record.target_client || record.staff || 'Мастер не распознан') : (record.client || 'Клиент не распознан')));
      if (record.record_type === 'time_block') main.appendChild(node('span', 'type-tag', 'ЗАНЯТОЕ ВРЕМЯ → МАСТЕР НА СЕБЯ'));
      row.appendChild(main);

      const contact = node('td');
      const shownPhone = record.record_type === 'time_block' ? record.target_phone : record.phone;
      contact.appendChild(node('div', 'phone-text', shownPhone || (record.record_type === 'time_block' ? 'Нужен телефон мастера' : 'Телефон не указан')));
      contact.appendChild(node('div', 'sub-line', record.details_read ? 'Карточка прочитана' : 'Карточка не прочитана'));
      if (record.record_type === 'time_block') {
        const editor = node('div', 'staff-phone-editor');
        const input = node('input', 'staff-phone-input');
        input.type = 'tel'; input.maxLength = 30; input.placeholder = '+7 …';
        input.dataset.staffPhoneFor = record.staff;
        input.value = Object.prototype.hasOwnProperty.call(staffPhoneDrafts, record.staff) ? staffPhoneDrafts[record.staff] : (record.target_phone || '');
        input.disabled = state.operation.busy || state.selection.awaiting_confirmation || state.selection.awaiting_direction;
        input.addEventListener('input', () => { staffPhoneDrafts[record.staff] = input.value; });
        const save = node('button', 'staff-phone-save', 'Сохранить телефон');
        save.type = 'button'; save.disabled = input.disabled || actionInFlight;
        save.addEventListener('click', () => saveStaffPhone(record.staff, input.value));
        editor.appendChild(input); editor.appendChild(save); contact.appendChild(editor);
      }
      row.appendChild(contact);

      const service = node('td');
      service.appendChild(node('div', 'service-line', record.target_service ? `${record.target_dir || 'Направление выберите в MYCLIO'} / ${record.target_service}` : record.service || 'Услуга не распознана'));
      service.appendChild(node('div', 'staff-line', record.staff || 'Специалист не распознан'));
      if (record.target_service && record.service && record.service !== record.target_service) service.appendChild(node('div', 'sub-line', `DIKIDI: ${record.service}`));
      if (activeRegistry === 'new') {
        const select = node('select', 'transfer-direction-select');
        select.dataset.directionFor = record.source_id;
        select.setAttribute('aria-label', `Направление MYCLIO для пакетного переноса: ${record.client || record.source_id}`);
        const empty = node('option', '', 'Направление MYCLIO для «Добавить всё»'); empty.value = ''; select.appendChild(empty);
        for (const optionText of record.direction_options || []) {
          const option = node('option', '', optionText); option.value = optionText; select.appendChild(option);
        }
        select.value = record.batch_direction || '';
        select.disabled = !(record.direction_options || []).length || record.skipped || state.operation.busy || state.selection.awaiting_confirmation || state.selection.awaiting_direction || state.selection.needs_refresh || actionInFlight;
        select.addEventListener('change', () => { if (select.value) setTransferDirection(record.source_id, select.value); });
        service.appendChild(select);
      }
      row.appendChild(service);

      const check = node('td');
      const badgeKind = isLinked ? 'exists' : record.skipped ? 'blocked' : record.eligible ? 'ready' : record.kind === 'conflict' || record.kind === 'technical_duplicate' ? 'conflict' : 'blocked';
      const badgeText = record.skipped ? 'Не переносить' : (activeRegistry === 'new' || activeRegistry === 'myclio_new') && record.coverage_blocked ? 'Ждёт полного окна' : kindLabels[record.kind] || record.kind;
      check.appendChild(node('span', 'status-badge ' + badgeKind, badgeText));
      if (record.reasons && record.reasons.length) {
        const reasons = node('ul', 'reason-list');
        record.reasons.forEach(reason => reasons.appendChild(node('li', '', reason)));
        check.appendChild(reasons);
      }
      if (isLinked && record.existing_internal_id) check.appendChild(node('div', 'linked-id', `MYCLIO ${record.existing_internal_id}`));
      if (isReview && record.direction === 'myclio_to_dikidi') {
        check.appendChild(node('div', 'linked-id', `MYCLIO ${record.myclio_id || record.source_id}`));
        if (record.linked_dikidi_id) check.appendChild(node('div', 'linked-id', `Ожидаемый DIKIDI ${record.linked_dikidi_id}`));
      }
      row.appendChild(check);
      body.appendChild(row);
    }
    if (activePhoneInput) {
      const input = Array.from(body.querySelectorAll('.staff-phone-input')).find(x => x.dataset.staffPhoneFor === activePhoneInput && !x.disabled);
      if (input) {
        input.focus({ preventScroll: true });
        const caret = Math.min(phoneCaret || input.value.length, input.value.length);
        input.setSelectionRange(caret, caret);
      }
    }
  }

  function openReview(sourceId, linkedTarget = '') {
    activeReviewId = sourceId;
    activeTargetId = linkedTarget || '';
    reviewRenderKey = '';
    renderRecords();
    renderReviewDetail();
    $('reviewPanel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function reviewEntry() {
    return [...entries('review'), ...entries('linked')].find(x => x.source_id === activeReviewId) || null;
  }

  function comparisonFields(record, target = false) {
    const list = node('dl', 'comparison-fields');
    if (!record) {
      list.appendChild(node('div', 'comparison-empty', '',));
      return list;
    }
    if (target) {
      const wrap = node('div'); wrap.appendChild(node('dt', '', 'MYCLIO ID')); wrap.appendChild(node('dd', 'mono', record.internal_id || '—')); list.appendChild(wrap);
    }
    for (const field of ['date', 'start', 'end', 'client', 'phone', 'service', 'staff', 'status']) {
      const wrap = node('div');
      wrap.dataset.field = field;
      wrap.appendChild(node('dt', '', fieldLabels[field]));
      const value = field === 'date' ? formatDate(record[field]) : record[field] || '—';
      wrap.appendChild(node('dd', field === 'start' || field === 'end' ? 'mono' : '', value));
      list.appendChild(wrap);
    }
    return list;
  }

  function renderReviewDetail() {
    const entry = reviewEntry();
    $('reviewPanel').classList.toggle('hidden', !entry);
    if (!entry) { reviewRenderKey = ''; return; }
    const isLinked = entries('linked').some(x => x.source_id === entry.source_id);
    const matches = entry.myclio_matches || [];
    if (activeTargetId && !matches.some(x => x.internal_id === activeTargetId)) activeTargetId = '';
    if (isLinked && !activeTargetId) activeTargetId = entry.existing_internal_id || '';
    const key = JSON.stringify([entry.source_id, entry.kind, activeTargetId, entry.decision || null, state.operation.busy, actionInFlight, isLinked]);
    if (key === reviewRenderKey) return;
    reviewRenderKey = key;

    $('reviewTitle').textContent = `${kindLabels[entry.kind] || entry.kind}: ${entry.client || entry.source_id}`;
    $('reviewSourceId').textContent = `DIKIDI ${entry.source_id}`;
    $('reviewExplanation').textContent = (entry.reasons || []).join(' · ') || 'Сравните обе записи перед выбором действия.';
    $('comparisonSource').replaceChildren(...comparisonFields(entry.planned_source || entry.source || entry).childNodes);
    $('comparisonTarget').replaceChildren();
    const selected = matches.find(x => x.internal_id === activeTargetId) || null;
    $('comparisonTarget').replaceChildren(...comparisonFields(selected, true).childNodes);

    $('matchSelectorWrap').classList.toggle('hidden', matches.length === 0);
    const options = $('matchOptions'); options.replaceChildren();
    for (const match of matches) {
      const label = node('label', 'match-option' + (activeTargetId === match.internal_id ? ' selected' : ''));
      const radio = node('input'); radio.type = 'radio'; radio.name = 'myclio-match'; radio.value = match.internal_id;
      radio.checked = activeTargetId === match.internal_id; radio.disabled = isLinked || state.operation.busy || actionInFlight;
      radio.addEventListener('change', () => { activeTargetId = match.internal_id; reviewRenderKey = ''; renderReviewDetail(); });
      label.appendChild(radio);
      const text = node('span');
      text.appendChild(node('strong', '', `${match.internal_id} · ${formatDate(match.date)} ${interval(match)}`));
      text.appendChild(node('small', '', `${match.client || 'Без клиента'} · ${match.phone || 'без телефона'} · ${(match.differences || []).length} различий`));
      label.appendChild(text); options.appendChild(label);
    }

    const differences = $('differencesList'); differences.replaceChildren();
    if (!selected) differences.appendChild(node('p', 'muted-copy', matches.length ? 'Выберите запись MYCLIO выше — автоматически ничего не выбрано.' : 'Совпадений в MYCLIO не найдено. Исправьте исходные данные и обновите реестр.'));
    else if (!(selected.differences || []).length) differences.appendChild(node('p', 'match-ok', 'Поля совпадают. Техническая связь всё равно подтверждается только вручную.'));
    else for (const diff of selected.differences) {
      const row = node('div', 'difference-row'); row.dataset.field = diff.field;
      row.appendChild(node('span', 'difference-label', diff.label || fieldLabels[diff.field] || diff.field));
      row.appendChild(node('span', 'difference-source', diff.dikidi || '—'));
      row.appendChild(node('span', 'difference-target', diff.myclio || '—'));
      differences.appendChild(row);
    }

    const note = entry.resolution_note || (entry.decision ? `Решение: ${entry.decision.action}. ${entry.decision.writes_to_myclio ? 'Подтверждённое исправление MYCLIO сохранено.' : 'Записи в системах этим действием не изменялись.'}` : '');
    $('resolutionNote').classList.toggle('hidden', !note);
    $('resolutionNote').textContent = note;
    $('reviewActions').classList.toggle('hidden', isLinked);
    $('keepMyclioButton').disabled = isLinked || !selected || state.operation.busy || actionInFlight;
    $('keepDikidiButton').disabled = isLinked || !selected || state.operation.busy || actionInFlight;
    $('postponeButton').disabled = isLinked || state.operation.busy || actionInFlight;
  }

  function selectedRecord() {
    return [...entries('new'), ...entries('myclio_new')].find(x => x.source_id === state.selection.source_id) || null;
  }
  function renderSelection() {
    const record = selectedRecord();
    $('selectionEmpty').classList.toggle('hidden', !!record);
    $('selectionDetail').classList.toggle('hidden', !record);
    if (!record) return;
    $('selectedDate').textContent = formatDate(record.date);
    $('selectedTime').textContent = interval(record);
    const selectedClient = record.record_type === 'time_block' ? record.target_client : record.client;
    const selectedPhone = record.record_type === 'time_block' ? record.target_phone : record.phone;
    $('selectedClient').textContent = selectedClient || 'Клиент не указан';
    $('selectedPhone').textContent = selectedPhone || 'Телефон не указан';
    if (selectedPhone) $('selectedPhone').href = `tel:${selectedPhone}`;
    else $('selectedPhone').removeAttribute('href');
    const outbound = record.direction === 'myclio_to_dikidi';
    $('selectedService').textContent = outbound
      ? `${record.dir ? record.dir + ' / ' : ''}${record.service || 'Услуга не распознана'}`
      : `${record.target_dir || 'Направление выберите в MYCLIO'} / ${record.target_service}`;
    $('selectedStaff').textContent = record.staff || '—';
    $('selectedSourceLabel').textContent = outbound ? 'MYCLIO ID' : 'DIKIDI ID';
    $('selectedSourceId').textContent = record.source_id;
    $('selectedDuration').textContent = duration(record);
    $('mappingNote').textContent = outbound
      ? 'Источник MYCLIO. Создаётся только новая запись DIKIDI; суммы и оплата не переносятся.'
      : record.record_type === 'time_block'
        ? 'Занятое время: клиент и специалист — этот мастер; услуга уточняется у мастера'
        : record.mapping_kind === 'explicit_alias' ? 'Явное соответствие названий DIKIDI и MYCLIO' : 'Точное соответствие каталога MYCLIO';
  }

  function renderLastSync(lastSync) {
    const batchRunning = state.operation.code === 'BATCH_RUNNING';
    const transferResults = batchRunning
      ? (state.transfer.results || [])
      : (lastSync.transfer_results || []);
    const confirmedCount = transferResults.filter(result => result.status === 'SUCCESS').length;
    $('addedCount').textContent = batchRunning ? confirmedCount : lastSync.added_count;
    $('lastSyncMessage').textContent = batchRunning
      ? `Пакет выполняется: подтверждено read-back ${confirmedCount} из ${transferResults.length}. Следующие записи остаются в очереди.`
      : lastSync.message;
    const list = $('addedList'); list.replaceChildren();
    if (transferResults.length) {
      $('lastSyncEmpty').classList.add('hidden');
      const statusLabels = {
        QUEUED: 'В ОЧЕРЕДИ · SAVE НЕ БЫЛО', SUCCESS: 'ПЕРЕНЕСЕНО · READ-BACK',
        ERROR: 'ОШИБКА · БЕЗ ПОВТОРНОГО SAVE', NOT_RUN: 'НЕ ЗАПУЩЕНО',
        ALREADY_EXISTS: 'УЖЕ СУЩЕСТВУЕТ', UPDATED: 'ИСПРАВЛЕНО · ТОТ ЖЕ ID'
      };
      const knownRows = [...lastSync.added, ...lastSync.duplicates];
      for (const result of transferResults) {
        const record = knownRows.find(row => row.source_id === result.source_id && row.direction === result.direction) ||
          allInWindow().find(row => row.source_id === result.source_id && row.direction === result.direction) || result;
        const failed = result.status === 'ERROR';
        const pending = result.status === 'QUEUED' || result.status === 'NOT_RUN';
        const duplicate = result.status === 'ALREADY_EXISTS';
        const item = node('article', 'added-item' + (failed ? ' error' : '') + (pending ? ' pending' : '') + (duplicate ? ' duplicate' : ''));
        item.dataset.resultSourceId = result.source_id;
        item.dataset.resultStatus = result.status;
        const heading = node('div', 'added-result');
        heading.appendChild(node('span', '', statusLabels[result.status] || result.status));
        heading.appendChild(node('span', '', directionTitle(result.direction)));
        item.appendChild(heading);
        item.appendChild(node('div', 'added-time', `${formatDate(record.date)} · ${record.start || '—'}–${record.end || '—'}`));
        item.appendChild(node('div', 'added-client', record.client || record.source_id));
        if (record.phone) item.appendChild(node('div', 'added-meta', record.phone));
        if (record.service || record.staff) item.appendChild(node('div', 'added-meta', `${record.service || '—'} · ${record.staff || '—'}`));
        const sourceSystem = result.direction === 'myclio_to_dikidi' ? 'MYCLIO' : 'DIKIDI';
        const targetSystem = result.direction === 'myclio_to_dikidi' ? 'DIKIDI' : 'MYCLIO';
        item.appendChild(node('div', 'added-id', `${sourceSystem} ${result.source_id} → ${targetSystem} ${result.target_id || 'ID ещё не подтверждён'}`));
        if (result.read_back_verified) item.appendChild(node('div', 'verified-line', '✓ Запись найдена в противоположной системе; ID и поля подтверждены read-back'));
        if (result.message) item.appendChild(node('div', 'added-meta result-message', result.message));
        list.appendChild(item);
      }
      return;
    }
    const rows = [...lastSync.added.map(record => ({ record, duplicate: false })), ...lastSync.duplicates.map(record => ({ record, duplicate: true }))];
    $('lastSyncEmpty').classList.toggle('hidden', rows.length > 0);
    for (const { record, duplicate } of rows) {
      const outbound = record.direction === 'myclio_to_dikidi';
      const item = node('article', 'added-item' + (duplicate ? ' duplicate' : ''));
      const result = node('div', 'added-result');
      const resultLabels = { ADDED: 'ДОБАВЛЕНО', ADDED_AFTER_UNKNOWN: 'ДОБАВЛЕНО ПОСЛЕ READ-BACK', UPDATED: 'ИСПРАВЛЕНО · ТОТ ЖЕ ID', UPDATED_AFTER_UNKNOWN: 'ИСПРАВЛЕНО ПОСЛЕ READ-BACK', ALREADY_EXISTS: 'УЖЕ СУЩЕСТВУЕТ' };
      result.appendChild(node('span', '', duplicate ? 'УЖЕ СУЩЕСТВУЕТ' : (resultLabels[record.result] || record.result)));
      result.appendChild(node('span', '', formatDateTime(lastSync.completed_at_utc)));
      item.appendChild(result);
      item.appendChild(node('div', 'added-time', `${formatDate(record.date)} · ${record.start}–${record.end}`));
      item.appendChild(node('div', 'added-client', record.client));
      item.appendChild(node('div', 'added-meta', record.phone || 'Телефон не указан'));
      item.appendChild(node('div', 'added-meta', `${record.service} · ${record.staff}`));
      item.appendChild(node('div', 'added-id', outbound
        ? `MYCLIO ${record.myclio_id || record.source_id} → DIKIDI ${record.dikidi_id || record.target_id}`
        : `DIKIDI ${record.dikidi_id || record.source_id} → MYCLIO ${record.myclio_id || record.internal_id}`));
      if (record.read_back_verified !== false) item.appendChild(node('div', 'verified-line', '✓ Поля подтверждены обратным чтением противоположной системы'));
      list.appendChild(item);
    }
  }

  function renderConfirmation() {
    const dialog = $('confirmDialog');
    if (!state.selection.awaiting_confirmation) {
      if (dialog.open) dialog.close();
      confirmSource = ''; $('confirmInput').value = ''; $('confirmError').classList.add('hidden');
      return;
    }
    const sourceId = state.selection.prepared_source_id;
    const record = allInWindow().find(x => x.source_id === sourceId);
    const plan = state.selection.plan && state.selection.plan.payload ? state.selection.plan.payload : null;
    if (!record || !plan) return;
    const isUpdate = state.selection.prepared_mode === 'update';
    const isDikidi = state.selection.prepared_mode === 'dikidi_create';
    const key = `${sourceId}:${state.selection.prepared_mode}:${state.selection.prepared_internal_id}`;
    if (confirmSource !== key) {
      confirmSource = key; $('confirmInput').value = ''; $('confirmError').classList.add('hidden');
      const lines = [
        `${formatDate(plan.date)} · ${plan.start}–${plan.end} · ${duration(plan)}`,
        plan.client,
        plan.phone || 'Телефон не указан',
        isDikidi ? plan.service : `${plan.dir} / ${plan.service}`,
        plan.spec,
        `${isDikidi ? 'MYCLIO' : 'DIKIDI'} ID: ${sourceId}`
      ];
      if (isUpdate) lines.push(`Исправляется существующий MYCLIO ID: ${state.selection.prepared_internal_id} (не создаётся новая запись)`);
      if (isDikidi) lines.push('Создаётся только новая запись DIKIDI; деньги, оплата и вознаграждение не переносятся.');
      $('confirmRecord').textContent = lines.join('\n');
    }
    $('confirmTitle').textContent = isUpdate ? 'Подтвердить исправление существующей записи' : `Подтвердить одну новую запись в ${isDikidi ? 'DIKIDI' : 'MYCLIO'}`;
    $('dialogConfirmButton').textContent = isUpdate ? 'Подтвердить и исправить' : 'Подтвердить и сохранить';
    $('confirmPhrase').textContent = state.confirm_phrase;
    $('confirmInput').placeholder = state.confirm_phrase;
    $('confirmWarning').textContent = state.self_test
      ? `Это изолированный автотест. Будет не более одного ${isUpdate ? 'исправления существующей записи с тем же ID' : 'создания записи'} в локальном стенде ${isDikidi ? 'DIKIDI' : 'MYCLIO'}.`
      : isDikidi
        ? 'Это НАСТОЯЩАЯ DIKIDI. После повторной проверки видимой формы будет не более одного нажатия «Сохранить»; создастся только показанная новая запись.'
        : `Это НАСТОЯЩАЯ MYCLIO. Будет не более одного нажатия «Сохранить»; ${isUpdate ? 'изменится только выбранная существующая запись с прежним ID' : 'создастся только показанная новая запись'}.`;
    if (!dialog.open && !state.operation.busy) { dialog.showModal(); setTimeout(() => $('confirmInput').focus(), 50); }
    $('dialogConfirmButton').disabled = actionInFlight || state.operation.busy || $('confirmInput').value.trim() !== state.confirm_phrase;
  }

  async function perform(path, body, options = {}) {
    if (actionInFlight) return false;
    actionInFlight = true; reviewRenderKey = '';
    if (state) render();
    try {
      await request(path, { method: 'POST', body });
      if (options.closeDialog) { $('confirmDialog').close(); $('confirmInput').value = ''; }
      if (options.closeBatchDialog) closeBatchDialog();
      return true;
    } catch (error) {
      if (options.confirm) { $('confirmError').textContent = error.message; $('confirmError').classList.remove('hidden'); }
      else if (options.batch) { $('batchConfirmError').textContent = error.message; $('batchConfirmError').classList.remove('hidden'); }
      else toast(error.message);
      return false;
    } finally {
      actionInFlight = false; reviewRenderKey = '';
      if (state) render();
    }
  }

  function selectRecord(sourceId) { perform('/api/select', { source_id: sourceId }); }
  function startSingleTransfer(direction, sourceId) {
    perform('/api/transfer-one', { direction, source_id: sourceId });
  }
  async function setTransferDecision(direction, sourceId, action) {
    const ok = await perform('/api/transfer-decision', { direction, source_id: sourceId, action });
    if (ok) toast(action === 'skip' ? 'Запись отмечена «Не переносить». Решение сохранено.' : 'Запись возвращена в очередь переноса.', 'ok');
  }
  function setTransferDirection(sourceId, targetDirection) {
    perform('/api/transfer-direction', { source_id: sourceId, target_direction: targetDirection });
  }
  function openBatchDialog(direction) {
    const reason = batchBlockReason(direction);
    if (reason) { toast(reason); return; }
    const candidates = transferableRecords(direction);
    batchDirection = direction;
    $('batchTitle').textContent = direction === 'dikidi_to_myclio' ? 'Добавить всё в MYCLIO' : 'Добавить всё в DIKIDI';
    const lines = [
      `${directionTitle(direction)} · ${candidates.length} новых записей`,
      'Будут обработаны последовательно:',
      ...candidates.map((record, index) => `${index + 1}. ${formatDate(record.date)} ${interval(record)} · ${record.client || record.source_id}`),
      'Пропущенные и уже связанные записи не входят в пакет.'
    ];
    $('batchRecord').textContent = lines.join('\n');
    $('batchConfirmInput').value = '';
    $('batchConfirmButton').disabled = true;
    $('batchConfirmError').classList.add('hidden');
    $('batchDialog').showModal();
    setTimeout(() => $('batchConfirmInput').focus(), 50);
  }
  function closeBatchDialog() {
    if ($('batchDialog').open) $('batchDialog').close();
    $('batchConfirmInput').value = '';
    $('batchConfirmError').classList.add('hidden');
    batchDirection = '';
  }
  async function saveStaffPhone(staff, phone) {
    const ok = await perform('/api/staff-phone', { staff, phone });
    if (ok) { delete staffPhoneDrafts[staff]; toast('Телефон мастера сохранён локально. Теперь выберите запись вручную.', 'ok'); }
  }
  async function cancelPending() { await perform('/api/cancel', {}, { closeDialog: true }); }
  async function resolve(action) {
    const entry = reviewEntry();
    if (!entry) return;
    const ok = await perform('/api/resolve', { source_id: entry.source_id, action, internal_id: activeTargetId });
    if (ok && action === 'keep_myclio') switchRegistry('linked');
    if (ok && action === 'postpone') { activeTargetId = ''; reviewRenderKey = ''; renderReviewDetail(); }
  }
  function switchRegistry(registry) {
    activeRegistry = registry;
    document.querySelectorAll('[data-registry]').forEach(button => {
      const active = button.dataset.registry === registry;
      button.classList.toggle('active', active); button.setAttribute('aria-selected', String(active));
    });
    if (state) { renderBatchToolbar(); renderRecords(); renderReviewDetail(); }
  }

  $('refreshButton').addEventListener('click', () => {
    const start = $('windowStart').value, end = $('windowEnd').value;
    if (!start || !end) { toast('Заполните начало и конец периода.'); return; }
    if (end <= start) { toast('Конец периода должен быть позже начала.'); return; }
    perform('/api/refresh', { window_start_local: start, window_end_local: end });
  });
  $('syncButton').addEventListener('click', () => perform('/api/sync', {}));
  $('cancelPendingButton').addEventListener('click', cancelPending);
  $('dialogCancelButton').addEventListener('click', cancelPending);
  $('dialogCloseButton').addEventListener('click', cancelPending);
  $('confirmDialog').addEventListener('cancel', event => { event.preventDefault(); cancelPending(); });
  $('keepMyclioButton').addEventListener('click', () => resolve('keep_myclio'));
  $('keepDikidiButton').addEventListener('click', () => resolve('keep_dikidi'));
  $('postponeButton').addEventListener('click', () => resolve('postpone'));
  $('confirmInput').addEventListener('input', () => {
    $('confirmError').classList.add('hidden');
    $('dialogConfirmButton').disabled = !state || $('confirmInput').value.trim() !== state.confirm_phrase;
  });
  $('confirmInput').addEventListener('keydown', event => {
    if (event.key === 'Enter' && !$('dialogConfirmButton').disabled) $('dialogConfirmButton').click();
  });
  $('dialogConfirmButton').addEventListener('click', () => {
    if (!state || !state.selection.prepared_source_id) return;
    perform('/api/confirm', { source_id: state.selection.prepared_source_id, confirmation: $('confirmInput').value }, { confirm: true, closeDialog: true });
  });
  $('addAllButton').addEventListener('click', () => {
    const direction = directionForRegistry();
    if (direction) openBatchDialog(direction);
  });
  $('batchCloseButton').addEventListener('click', closeBatchDialog);
  $('batchCancelButton').addEventListener('click', closeBatchDialog);
  $('batchDialog').addEventListener('cancel', event => { event.preventDefault(); closeBatchDialog(); });
  $('batchConfirmInput').addEventListener('input', () => {
    $('batchConfirmError').classList.add('hidden');
    $('batchConfirmButton').disabled = actionInFlight || $('batchConfirmInput').value.trim() !== 'ДОБАВИТЬ ВСЁ';
  });
  $('batchConfirmInput').addEventListener('keydown', event => {
    if (event.key === 'Enter' && !$('batchConfirmButton').disabled) $('batchConfirmButton').click();
  });
  $('batchConfirmButton').addEventListener('click', () => {
    if (!batchDirection) return;
    perform('/api/transfer-all', { direction: batchDirection, confirmation: $('batchConfirmInput').value }, { batch: true, closeBatchDialog: true });
  });
  document.querySelectorAll('[data-registry]').forEach(button => button.addEventListener('click', () => switchRegistry(button.dataset.registry)));

  async function poll() {
    if (pollInFlight) return;
    pollInFlight = true;
    try { await request('/api/state'); }
    catch (error) { localDisconnect(error); }
    finally { pollInFlight = false; }
  }
  poll();
  setInterval(poll, 850);
})();
