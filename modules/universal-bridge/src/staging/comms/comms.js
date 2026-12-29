(() => {
  'use strict';
  document.addEventListener('click', event => {
    if (!event.target.closest('[data-klio-comms]')) return;
    event.preventDefault();
    let dialog = document.getElementById('klioCommsDisabled');
    if (dialog) { dialog.showModal(); return; }
    dialog = document.createElement('dialog');
    dialog.id = 'klioCommsDisabled';
    dialog.style.cssText = 'max-width:420px;padding:24px;border:0;border-radius:14px;font:16px/1.5 Arial,sans-serif;color:#30252a';
    dialog.innerHTML = '<h2 style="margin-top:0">Сообщения отключены</h2><p>В изолированном тесте моста сообщения, звонки и их сетевой API не используются.</p><button type="button" style="min-height:44px;padding:8px 18px;cursor:pointer">Понятно</button>';
    dialog.querySelector('button').onclick = () => dialog.close();
    dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
    document.body.append(dialog);
    dialog.showModal();
  });
})();
