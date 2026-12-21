(function () {
  'use strict';
  const { $, api, busy, showErrors, clearErrors, alertBox, h, clear } = TX;
  const form = $('#contactForm');
  if (!form) return;
  const topic = form.dataset.topic;
  if (['general', 'bulk', 'complaint', 'partner'].includes(topic)) $('#topic').value = topic;

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    clearErrors(form);
    const alertEl = $('#formAlert', form);
    alertBox(alertEl, '');
    const body = {};
    ['name', 'topic', 'email', 'phone', 'message'].forEach((f) => { body[f] = $('#' + f, form).value.trim(); });
    const btn = $('#submitBtn');
    busy(btn, true);
    try {
      const r = await api('/contact', { method: 'POST', body });
      clear(form).append(h('div', { class: 'success-box' },
        h('div', { class: 'tick' }, h('span', { text: '✓', style: 'font-size:2rem;font-weight:800' })),
        h('h2', null, 'Message sent'), h('p', { class: 'muted' }, r.message)));
    } catch (err) {
      busy(btn, false);
      if (!showErrors(form, err.errors) || err.status !== 422) alertBox(alertEl, err.message);
    }
  });
})();
