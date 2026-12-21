/* Order tracking: lookup by order number + phone, live refresh, cancel. */
(function () {
  'use strict';
  const { h, $, clear, api, money, busy, showErrors, clearErrors, alertBox, fmtDate, toast, modal } = TX;
  const form = $('#trackForm'), result = $('#result');
  let timer = null, current = null;

  function detailCard(o) {
    const rows = [
      ['Order', o.size_label + ' (' + o.litres.toLocaleString('en-IN') + ' L) × ' + o.quantity],
      ['Water', o.water_name],
      ['Delivery', fmtDate(o.delivery_date)],
      ['Slot', o.slot_label],
      ['Address', o.address_line + ', ' + o.area_name + ' ' + o.pincode],
      ['Payment', TX.payMethod(o.payment_method) + ' · ' + TX.payStatus(o.payment_status)],
    ];
    return h('div', { class: 'card' },
      h('h3', null, 'Order details'),
      h('dl', { class: 'kv', style: 'margin-top:14px' }, rows.map(([k, v]) => h('div', null, h('dt', null, k), h('dd', null, v))),
        o.zone_surcharge ? h('div', null, h('dt', null, 'Area surcharge'), h('dd', null, money(o.zone_surcharge))) : null,
        o.slot_surcharge ? h('div', null, h('dt', null, 'Express fee'), h('dd', null, money(o.slot_surcharge))) : null,
        h('div', null, h('dt', null, 'Total'), h('dd', null, money(o.total)))));
  }

  function render(o) {
    current = o;
    clear(result);
    const driver = o.driver ? h('div', { class: 'driver-card' },
      h('div', { class: 'avatar' }, o.driver.name.charAt(0)),
      h('div', null, h('strong', null, o.driver.name), h('div', { class: 'muted' }, o.driver.vehicle_no + ' · ' + o.driver.phone))) : null;
    const cancel = o.can_cancel ? h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: askCancel }, 'Cancel order') : null;
    result.append(
      h('div', { class: 'card', style: 'margin-bottom:24px;display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap' },
        h('div', null, h('div', { class: 'muted', style: 'font-size:.85rem' }, 'Order number'), h('div', { class: 'code-pill', style: 'margin:4px 0 0' }, o.code)),
        h('div', { style: 'display:flex;gap:12px;align-items:center' }, TX.badge(o.status, o.status_label), cancel)),
      h('div', { class: 'track-grid' },
        h('div', { class: 'card' }, h('h3', null, 'Status'), driver, TX.timeline(o),
          ['placed', 'confirmed', 'dispatched'].includes(o.status) ? h('p', { class: 'hint' }, 'This page refreshes automatically.') : null),
        detailCard(o)));
    clearInterval(timer);
    if (['placed', 'confirmed', 'dispatched'].includes(o.status)) timer = setInterval(() => lookup(true), 30000);
  }

  async function lookup(silent) {
    const code = $('#code').value.trim(), phone = $('#phone').value.trim();
    const body = { code, phone };
    try {
      const r = await api('/orders/lookup', { method: 'POST', body });
      render(r.order);
    } catch (err) {
      if (silent) return;
      clear(result);
      if (!showErrors(form, err.errors) || err.status !== 422) alertBox($('#trackAlert'), err.message);
    }
  }

  function askCancel() {
    const reason = h('input', { class: 'input', placeholder: 'Reason (optional)', maxlength: '200' });
    modal('Cancel this order?', [h('p', { class: 'muted' }, 'You can cancel until the tanker is dispatched. This cannot be undone.'), reason], [
      { label: 'Keep order' },
      { label: 'Cancel order', class: 'btn-danger', onClick: async (close) => {
        try {
          const r = await api('/orders/' + encodeURIComponent(current.code) + '/cancel', { method: 'POST', body: { phone: $('#phone').value.trim(), reason: reason.value } });
          close(); render(r.order); toast('Order cancelled.', 'success');
        } catch (e) { close(); toast(e.message, 'error'); }
      } },
    ]);
  }

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    clearErrors(form); alertBox($('#trackAlert'), '');
    const btn = $('#trackBtn');
    busy(btn, true, 'Searching…');
    await lookup(false);
    busy(btn, false);
  });

  // Prefill from ?code= and the last order placed in this browser.
  const qs = new URLSearchParams(location.search);
  let last = null;
  try { last = JSON.parse(sessionStorage.getItem('tx_last') || 'null'); } catch (e) { /* ignore */ }
  const code = (qs.get('code') || (last && last.code) || '').toUpperCase();
  if (code) $('#code').value = code;
  if (last && last.code === code && last.phone) {
    $('#phone').value = last.phone;
    lookup(false);
  } else if (code) {
    $('#phone').focus();
  }
})();
