/* Partner dashboard: incoming orders, driver assignment, dispatch, delivery. UI built with TX.h only. */
(function () {
  'use strict';
  const { h, $, $$, clear, api, money, fmtDate, toast, modal, badge } = TX;
  const body = $('#pBody');
  let tab = 'open', me = null, drivers = [];

  function stats() {
    const s = me.stats, box = clear($('#pStats'));
    [['New', s.placed], ['Confirmed', s.confirmed], ['Out for delivery', s.dispatched], ['Delivered', s.delivered]].forEach(([k, v]) =>
      box.append(h('div', { class: 'stat' }, h('b', null, String(v)), h('span', null, k))));
  }
  function banner() {
    const b = clear($('#pBanner'));
    if (me.provider.status === 'approved') return;
    const msgs = { pending: 'Your application is being reviewed by TankerX. You will start receiving orders once it is approved.',
      rejected: 'Your application was not approved. Contact TankerX support for details.',
      suspended: 'Your account is suspended. Contact TankerX support.' };
    b.append(h('div', { class: 'alert error' }, msgs[me.provider.status] || 'Account not active.'));
  }

  async function act(o, patch, okMsg) {
    try { await api('/partner/orders/' + encodeURIComponent(o.code), { method: 'PATCH', body: patch }); toast(okMsg, 'success'); await refresh(); }
    catch (e) { toast(e.message, 'error'); }
  }

  function driverPicker(o) {
    const sel = h('select', { class: 'select', 'aria-label': 'Driver for ' + o.code },
      h('option', { value: '' }, 'Assign driver…'),
      drivers.filter((d) => d.active).map((d) => h('option', { value: d.id, selected: o.driver_id === d.id },
        d.name + ' · ' + d.vehicle_no)));
    sel.addEventListener('change', () => act(o, { driver_id: sel.value ? +sel.value : null }, 'Driver updated.'));
    return sel;
  }

  function orderCard(o) {
    const actions = [];
    if (o.status === 'placed') actions.push(h('button', { class: 'btn btn-primary btn-sm', type: 'button', onclick: () => act(o, { status: 'confirmed' }, 'Order accepted.') }, 'Accept'));
    if (o.status === 'confirmed') actions.push(h('button', { class: 'btn btn-accent btn-sm', type: 'button', onclick: () => act(o, { status: 'dispatched' }, 'Dispatched.') }, 'Dispatch'));
    if (o.status === 'dispatched') actions.push(h('button', { class: 'btn btn-primary btn-sm', type: 'button', onclick: () => act(o, { status: 'delivered' }, 'Marked delivered.') }, 'Mark delivered'));
    if (['placed', 'confirmed', 'dispatched'].includes(o.status)) actions.push(h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => reject(o) }, o.status === 'placed' ? 'Reject' : 'Cancel'));
    return h('article', { class: 'card order-card' },
      h('header', null, h('span', { class: 'code' }, o.code), badge(o.status, o.status_label)),
      h('div', { class: 'meta' },
        h('span', null, h('b', null, o.quantity + ' × ' + o.size_label), ' · ' + o.litres.toLocaleString('en-IN') + ' L ' + o.water_name),
        h('span', null, fmtDate(o.delivery_date) + ', ' + o.slot_label + (o.is_express ? ' (Express)' : '')),
        h('span', null, o.area_name + ' · ' + o.pincode),
        h('span', null, o.customer_name + ' · ', h('a', { href: 'tel:' + o.phone }, o.phone)),
        h('span', null, o.address_line + (o.landmark ? ' (' + o.landmark + ')' : '')),
        h('span', null, h('b', null, money(o.total)), ' · ' + TX.payMethod(o.payment_method) + ' · ' + TX.payStatus(o.payment_status)),
        o.notes ? h('span', { class: 'muted' }, 'Note: ' + o.notes) : null),
      ['placed', 'confirmed'].includes(o.status) ? h('div', { style: 'margin-top:10px' }, driverPicker(o)) : null,
      o.driver && o.status === 'dispatched' ? h('p', { class: 'muted tiny' }, 'Driver: ' + o.driver.name + ' · ' + o.driver.vehicle_no) : null,
      h('footer', null, actions));
  }

  function reject(o) {
    const note = h('input', { class: 'input', maxlength: '200', placeholder: 'Reason (shown on the order timeline)' });
    modal((o.status === 'placed' ? 'Reject' : 'Cancel') + ' order ' + o.code + '?', [h('p', { class: 'muted' }, 'The customer will see this order as cancelled.'), note], [
      { label: 'Keep order' },
      { label: 'Cancel order', class: 'btn-danger', onClick: async (close) => { close(); await act(o, { status: 'cancelled', note: note.value }, 'Order cancelled.'); } },
    ]);
  }

  function driversView() {
    const wrap = h('div', { class: 'grid' });
    const f = {};
    const field = (k, label, ph, type) => h('div', { class: 'field', 'data-field': k }, h('label', null, label),
      (f[k] = h('input', { class: 'input', placeholder: ph, type: type || 'text' })), h('span', { class: 'field-error', role: 'alert' }));
    const form = h('form', { class: 'panel', novalidate: true },
      h('h3', null, 'Add a driver'),
      h('div', { class: 'form-grid' }, field('name', 'Name', 'Driver name'), field('phone', 'Mobile', '10-digit number', 'tel'),
        field('vehicle_no', 'Vehicle number', 'KA 01 AB 1234'), field('capacity_litres', 'Capacity (litres)', '10000', 'number')),
      h('button', { class: 'btn btn-primary', type: 'submit' }, 'Add driver'));
    form.addEventListener('submit', async (e) => {
      e.preventDefault(); TX.clearErrors(form);
      try {
        await api('/partner/drivers', { method: 'POST', body: { name: f.name.value, phone: f.phone.value, vehicle_no: f.vehicle_no.value, capacity_litres: f.capacity_litres.value } });
        toast('Driver added.', 'success'); await loadDrivers(); render();
      } catch (err) { if (!TX.showErrors(form, err.errors)) toast(err.message, 'error'); }
    });
    wrap.append(form);
    drivers.forEach((d) => wrap.append(h('article', { class: 'card order-card' },
      h('header', null, h('b', null, d.name), badge(d.active ? 'delivered' : 'cancelled', d.active ? 'Active' : 'Inactive')),
      h('div', { class: 'meta' }, h('span', null, d.vehicle_no + ' · ' + d.capacity_litres.toLocaleString('en-IN') + ' L'), h('span', null, d.phone)),
      h('footer', null, h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: async () => {
        try { await api('/partner/drivers/' + d.id, { method: 'PATCH', body: { active: !d.active } }); await loadDrivers(); render(); } catch (e) { toast(e.message, 'error'); }
      } }, d.active ? 'Deactivate' : 'Activate')))));
    return wrap;
  }

  async function loadDrivers() { drivers = (await api('/partner/drivers')).drivers; }

  let orders = [];
  async function refresh() {
    me = await api('/partner/me'); stats(); banner();
    await loadDrivers();
    if (tab !== 'drivers' && me.provider.status === 'approved') orders = (await api('/partner/orders?scope=' + (tab === 'open' ? 'open' : 'done'))).orders;
    else orders = [];
    render();
  }
  function render() {
    clear(body);
    if (tab === 'drivers') { body.append(driversView()); return; }
    if (me.provider.status !== 'approved') return;
    if (!orders.length) { body.append(h('div', { class: 'card empty-state' }, h('h3', null, tab === 'open' ? 'No open orders' : 'Nothing completed yet'),
      h('p', null, tab === 'open' ? 'New orders for your service areas will appear here.' : 'Delivered and cancelled orders show up here.'))); return; }
    orders.forEach((o) => body.append(orderCard(o)));
  }

  $$('.tab').forEach((b) => b.addEventListener('click', () => {
    tab = b.dataset.tab; $$('.tab').forEach((x) => x.classList.toggle('active', x === b)); refresh().catch((e) => toast(e.message, 'error'));
  }));
  $('#pLogout').addEventListener('click', async () => {
    try { const r = await api('/partner/logout', { method: 'POST' }); TX.setCsrf(r.csrf); } catch (e) { /* ignore */ }
    window.location.href = '/partner/login';
  });
  refresh().catch((e) => { if (e.status === 401) window.location.href = '/partner/login'; else clear(body).append(h('div', { class: 'alert error' }, e.message)); });
})();
