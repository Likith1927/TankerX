/* TankerX admin console: single page, hash-routed tabs. */
(function () {
  'use strict';
  const { h, $, $$, clear, api, money, toast, busy, modal, fmtDate, fmtShortDate, fmtDateTime, showErrors, clearErrors } = TX;
  const tab = $('#tab');
  const TRANSITIONS = { placed: ['confirmed', 'cancelled'], confirmed: ['dispatched', 'cancelled'], dispatched: ['delivered', 'cancelled'], delivered: [], cancelled: [] };
  const ACTION_LABEL = { confirmed: 'Confirm order', dispatched: 'Dispatch', delivered: 'Mark delivered', cancelled: 'Cancel order' };

  const loading = () => clear(tab).append(h('div', { class: 'loading-row' }, h('div', { class: 'spinner dark' }), 'Loading…'));
  const fail = (e) => clear(tab).append(h('div', { class: 'alert error' }, e.message || 'Failed to load.'));
  const head = (title, ...actions) => h('div', { class: 'tab-head' }, h('h1', null, title), h('div', null, actions));
  const wrapTable = (headers, rows, cls) => h('div', { class: 'table-wrap' }, h('table', { class: 'data-table ' + (cls || '') },
    h('thead', null, h('tr', null, headers.map((x) => h('th', { scope: 'col', class: x.startsWith('#') ? 'num' : '' }, x.replace(/^#/, ''))))),
    h('tbody', null, rows)));
  const toggle = (checked, onChange, label) => h('label', { class: 'toggle' }, h('input', { type: 'checkbox', checked: !!checked, onchange: (e) => onChange(e.target.checked) }), label || '');
  const num = (v, w) => h('input', { class: 'input', type: 'number', value: String(v), min: '0', style: 'width:' + (w || 100) + 'px' });
  async function save(promise, ok) {
    try { await promise; toast(ok || 'Saved.', 'success'); return true; }
    catch (e) { toast(e.message, 'error'); return false; }
  }

  /* ---------- dashboard ---------- */
  async function dashboard() {
    loading();
    let s; try { s = await api('/admin/stats'); } catch (e) { return fail(e); }
    const kpi = (label, value, alert) => h('div', { class: 'kpi' + (alert ? ' alert-kpi' : '') }, h('small', null, label), h('strong', null, value));
    const max = Math.max(1, ...s.last_7_days.map((d) => d.orders));
    const statusOrder = ['placed', 'confirmed', 'dispatched', 'delivered', 'cancelled'];
    const counts = Object.fromEntries(s.by_status.map((x) => [x.status, x.count]));
    clear(tab).append(
      head('Dashboard', h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: dashboard }, 'Refresh')),
      h('div', { class: 'kpis' },
        kpi('Deliveries today', s.today_orders),
        kpi('Awaiting confirmation', s.awaiting_confirmation, s.awaiting_confirmation > 0),
        kpi('Out for delivery', s.out_for_delivery),
        kpi('Delivered today', s.delivered_today),
        kpi('Revenue this month', money(s.revenue_month)),
        kpi('Litres delivered (month)', s.litres_month.toLocaleString('en-IN')),
        kpi('Cancellation rate (month)', s.cancel_rate + '%')),
      h('div', { class: 'panel-grid' },
        h('div', { class: 'card' }, h('h3', null, 'Deliveries, last 7 days'),
          h('div', { class: 'bars' }, s.last_7_days.map((d) => h('div', { class: 'bar', title: money(d.revenue) },
            h('b', null, String(d.orders)), h('i', { style: 'height:' + Math.round((d.orders / max) * 150) + 'px' }), fmtShortDate(d.date))))),
        h('div', { class: 'card' }, h('h3', null, 'Orders by status'),
          statusOrder.map((st) => h('div', { class: 'list-row' }, TX.badge(st, st), h('strong', null, String(counts[st] || 0)))),
          h('h3', { style: 'margin-top:22px' }, 'Top areas'),
          s.top_areas.length ? s.top_areas.map((a) => h('div', { class: 'list-row' }, h('span', null, a.name), h('strong', null, String(a.count)))) : h('p', { class: 'muted' }, 'No orders yet.'))));
    setMsgCount(s.unread_messages);
  }
  function setMsgCount(n) { const c = $('#msgCount'); c.textContent = n; c.classList.toggle('hide', !n); }

  /* ---------- orders ---------- */
  const F = { status: '', date: '', q: '', page: 1 };
  async function orders() {
    const statusSel = h('select', { class: 'select', onchange: (e) => { F.status = e.target.value; F.page = 1; fetchOrders(); } },
      [['', 'All statuses'], ['placed', 'Awaiting confirmation'], ['confirmed', 'Confirmed'], ['dispatched', 'Out for delivery'], ['delivered', 'Delivered'], ['cancelled', 'Cancelled']]
        .map(([v, l]) => h('option', { value: v, selected: F.status === v }, l)));
    const dateIn = h('input', { class: 'input', type: 'date', value: F.date, onchange: (e) => { F.date = e.target.value; F.page = 1; fetchOrders(); } });
    let t; const search = h('input', { class: 'input', type: 'search', placeholder: 'Search code, name, phone, area', value: F.q, style: 'min-width:240px',
      oninput: (e) => { clearTimeout(t); t = setTimeout(() => { F.q = e.target.value; F.page = 1; fetchOrders(); }, 300); } });
    const list = h('div', { id: 'orderList' });
    clear(tab).append(head('Orders', h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: fetchOrders }, 'Refresh')),
      h('div', { class: 'filters' }, statusSel, dateIn, search,
        h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => { F.status = ''; F.date = ''; F.q = ''; F.page = 1; orders(); } }, 'Clear')), list);
    fetchOrders();
  }
  async function fetchOrders() {
    const list = $('#orderList'); if (!list) return;
    clear(list).append(h('div', { class: 'loading-row' }, h('div', { class: 'spinner dark' })));
    const qs = new URLSearchParams({ page: F.page }); if (F.status) qs.set('status', F.status); if (F.date) qs.set('date', F.date); if (F.q) qs.set('q', F.q);
    let r; try { r = await api('/admin/orders?' + qs); } catch (e) { return clear(list).append(h('div', { class: 'alert error' }, e.message)); }
    clear(list);
    if (!r.orders.length) return list.append(h('div', { class: 'card empty-state' }, 'No orders match these filters.'));
    list.append(wrapTable(['Order', 'Customer', 'Delivery', 'Items', '#Total', 'Status', 'Payment', ''], r.orders.map((o) => h('tr', null,
      h('td', null, h('strong', null, o.code), o.is_express ? h('span', { class: 'express-tag' }, 'Express') : null),
      h('td', null, o.customer_name, h('span', { class: 'sub' }, o.phone + ' · ' + o.area_name)),
      h('td', null, fmtShortDate(o.delivery_date), h('span', { class: 'sub' }, o.slot_label.replace('Express · ', ''))),
      h('td', null, o.quantity + ' × ' + o.size_label, h('span', { class: 'sub' }, o.water_name)),
      h('td', { class: 'num' }, money(o.total)),
      h('td', null, TX.badge(o.status, o.status_label), o.driver_name ? h('span', { class: 'sub' }, o.driver_name) : null),
      h('td', null, TX.badge(o.payment_status, TX.payStatus(o.payment_status)), h('span', { class: 'sub' }, TX.payMethod(o.payment_method))),
      h('td', null, h('button', { class: 'btn btn-primary btn-sm', type: 'button', onclick: () => manage(o.code) }, 'Manage'))))));
    const pages = Math.max(1, Math.ceil(r.total / r.per_page));
    list.append(h('div', { class: 'pager' }, h('span', null, r.total + ' order' + (r.total === 1 ? '' : 's') + ' · page ' + r.page + ' of ' + pages),
      h('div', { style: 'display:flex;gap:8px' },
        h('button', { class: 'btn btn-ghost btn-sm', type: 'button', disabled: r.page <= 1, onclick: () => { F.page--; fetchOrders(); } }, 'Previous'),
        h('button', { class: 'btn btn-ghost btn-sm', type: 'button', disabled: r.page >= pages, onclick: () => { F.page++; fetchOrders(); } }, 'Next'))));
  }

  async function manage(code) {
    let o, drivers;
    try { [o, drivers] = await Promise.all([api('/admin/orders/' + encodeURIComponent(code)).then((r) => r.order), api('/admin/drivers').then((r) => r.drivers)]); }
    catch (e) { return toast(e.message, 'error'); }
    const body = h('div', null);
    let closeFn;
    function draw() {
      const open = !['delivered', 'cancelled'].includes(o.status);
      const driverSel = h('select', { class: 'select', id: 'm_driver', disabled: !open },
        h('option', { value: '' }, 'Unassigned'),
        drivers.filter((d) => d.active || d.id === o.driver_id).map((d) => h('option', { value: d.id, selected: o.driver_id === d.id }, d.name + ' · ' + d.vehicle_no + ' (' + d.capacity_litres.toLocaleString('en-IN') + ' L)')));
      const note = h('input', { class: 'input', id: 'm_note', maxlength: '200', placeholder: 'Optional note shown in the timeline' });
      const payStatus = h('select', { class: 'select', id: 'm_pay' }, ['unpaid', 'paid', 'refund_pending', 'refunded'].map((p) => h('option', { value: p, selected: o.payment_status === p }, TX.payStatus(p))));
      const act = async (btn, patch, msg) => {
        busy(btn, true);
        try { const r = await api('/admin/orders/' + encodeURIComponent(o.code), { method: 'PATCH', body: patch }); o = r.order; toast(msg || 'Order updated.', 'success'); draw(); if ($('#orderList')) fetchOrders(); }
        catch (e) { busy(btn, false); toast(e.message, 'error'); }
      };
      const driverVal = () => ($('#m_driver').value ? +$('#m_driver').value : null);
      clear(body).append(
        h('div', { class: 'pill-row' }, TX.badge(o.status, o.status_label), TX.badge(o.payment_status, TX.payStatus(o.payment_status)), o.is_express ? h('span', { class: 'express-tag' }, 'Express') : null),
        h('dl', { class: 'kv' },
          [['Customer', o.customer_name + ' · ' + o.phone + (o.email ? ' · ' + o.email : '')],
            ['Address', o.address_line + (o.landmark ? ' (near ' + o.landmark + ')' : '') + ', ' + o.area_name + ' ' + o.pincode],
            ['Order', o.quantity + ' × ' + o.size_label + ' (' + o.litres.toLocaleString('en-IN') + ' L) · ' + o.water_name],
            ['Delivery', fmtDate(o.delivery_date) + ', ' + o.slot_label],
            ['Total', money(o.total) + ' (' + TX.payMethod(o.payment_method) + (o.payment_ref ? ' · ' + o.payment_ref : '') + ')'],
            ['Notes', o.notes || '—'], ['Placed', fmtDateTime(o.created_at)]]
            .map(([k, v]) => h('div', null, h('dt', null, k), h('dd', null, v)))),
        h('h3', { class: 'group', style: 'margin:20px 0 8px;font-size:.85rem;text-transform:uppercase;color:var(--muted)' }, 'Dispatch'),
        h('div', { class: 'field' }, h('label', { for: 'm_driver' }, 'Driver & vehicle'), driverSel),
        open ? h('div', { class: 'field' }, h('label', { for: 'm_note' }, 'Note'), note) : null,
        h('div', { style: 'display:flex;gap:10px;flex-wrap:wrap' },
          TRANSITIONS[o.status].map((st) => h('button', { class: 'btn btn-sm ' + (st === 'cancelled' ? 'btn-ghost' : 'btn-primary'), type: 'button',
            onclick: (e) => act(e.currentTarget, { status: st, driver_id: driverVal(), note: note.value }, ACTION_LABEL[st] + ' ✓') }, ACTION_LABEL[st])),
          open ? h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: (e) => act(e.currentTarget, { driver_id: driverVal(), note: note.value }, 'Driver saved.') }, 'Save driver') : null),
        h('div', { class: 'field', style: 'margin-top:18px' }, h('label', { for: 'm_pay' }, 'Payment status'),
          h('div', { style: 'display:flex;gap:10px' }, payStatus,
            h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: (e) => act(e.currentTarget, { payment_status: payStatus.value }, 'Payment updated.') }, 'Update'))),
        h('h3', { style: 'margin:18px 0 8px;font-size:1rem' }, 'Timeline'), TX.timeline(o));
    }
    draw();
    closeFn = modal('Order ' + o.code, body, [{ label: 'Close' }]);
    $('.modal').classList.add('wide');
  }

  /* ---------- drivers ---------- */
  async function drivers() {
    loading();
    let r; try { r = await api('/admin/drivers'); } catch (e) { return fail(e); }
    clear(tab).append(head('Drivers & vehicles', h('button', { class: 'btn btn-primary btn-sm', type: 'button', onclick: () => driverForm() }, 'Add driver')),
      wrapTable(['Driver', 'Phone', 'Vehicle', '#Capacity', 'Active trips', 'Status', ''], r.drivers.map((d) => h('tr', null,
        h('td', null, h('strong', null, d.name)), h('td', null, d.phone), h('td', null, d.vehicle_no),
        h('td', { class: 'num' }, d.capacity_litres.toLocaleString('en-IN') + ' L'), h('td', null, String(d.active_trips)),
        h('td', null, toggle(d.active, async (v) => { await save(api('/admin/drivers/' + d.id, { method: 'PATCH', body: { active: v } }), v ? 'Driver enabled.' : 'Driver disabled.'); }, 'Active')),
        h('td', null, h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => driverForm(d) }, 'Edit'))))));
  }
  function driverForm(d) {
    const f = h('form', { novalidate: true }, ...[['name', 'Name', d && d.name], ['phone', 'Mobile', d && d.phone], ['vehicle_no', 'Vehicle no.', d && d.vehicle_no], ['capacity_litres', 'Tank capacity (litres)', d && d.capacity_litres, 'number']]
      .map(([id, label, val, type]) => h('div', { class: 'field', 'data-field': id }, h('label', { for: 'd_' + id }, label),
        h('input', { class: 'input', id: 'd_' + id, type: type || 'text', value: val == null ? '' : String(val) }), h('span', { class: 'field-error' }))));
    modal(d ? 'Edit driver' : 'Add driver', f, [{ label: 'Cancel' }, { label: 'Save', class: 'btn-primary', onClick: async (close) => {
      clearErrors(f);
      const body = {}; ['name', 'phone', 'vehicle_no', 'capacity_litres'].forEach((k) => { body[k] = $('#d_' + k).value.trim(); });
      try { await api(d ? '/admin/drivers/' + d.id : '/admin/drivers', { method: d ? 'PATCH' : 'POST', body }); close(); toast('Driver saved.', 'success'); drivers(); }
      catch (e) { if (!showErrors(f, e.errors)) toast(e.message, 'error'); }
    } }]);
  }

  /* ---------- pricing & slots ---------- */
  async function pricing() {
    loading();
    let c; try { c = await api('/admin/catalogue'); } catch (e) { return fail(e); }
    const sizeRows = c.sizes.map((s) => {
      const price = num(s.base_price, 100); let active = s.active;
      return h('tr', null, h('td', null, h('strong', null, s.label), h('span', { class: 'sub' }, s.blurb)), h('td', { class: 'num' }, s.litres.toLocaleString('en-IN') + ' L'),
        h('td', null, price), h('td', null, toggle(active, (v) => { active = v; }, 'Offered')),
        h('td', null, h('button', { class: 'btn btn-primary btn-sm', type: 'button', onclick: async () => { await save(api('/admin/sizes/' + s.id, { method: 'PATCH', body: { base_price: +price.value, active } })); } }, 'Save')));
    });
    const waterRows = c.water_types.map((w) => {
      const mult = h('input', { class: 'input', type: 'number', step: '0.05', min: '0.1', value: String(w.multiplier) }); let active = w.active;
      return h('tr', null, h('td', null, h('strong', null, w.name), h('span', { class: 'sub' }, w.max_litres ? 'Max ' + w.max_litres.toLocaleString('en-IN') + ' L' : 'All sizes')),
        h('td', null, mult), h('td', null, toggle(active, (v) => { active = v; }, 'Offered')),
        h('td', null, h('button', { class: 'btn btn-primary btn-sm', type: 'button', onclick: async () => { await save(api('/admin/water-types/' + w.id, { method: 'PATCH', body: { multiplier: +mult.value, active } })); } }, 'Save')));
    });
    const slotRows = c.slots.map((s) => {
      const cap = num(s.capacity, 80), sur = num(s.surcharge, 80); let active = s.active;
      return h('tr', null, h('td', null, h('strong', null, s.label)), h('td', null, cap), h('td', null, sur), h('td', null, toggle(active, (v) => { active = v; }, 'Offered')),
        h('td', null, h('button', { class: 'btn btn-primary btn-sm', type: 'button', onclick: async () => { await save(api('/admin/slots/' + s.id, { method: 'PATCH', body: { capacity: +cap.value, surcharge: +sur.value, active } })); } }, 'Save')));
    });
    clear(tab).append(head('Pricing & slots'),
      h('p', { class: 'muted' }, 'Customer price = tanker base price × water-type multiplier (rounded to ₹10) + area surcharge + slot surcharge. Changes apply to new orders immediately; existing orders keep the price they were booked at.'),
      h('h2', { class: 'section-title' }, 'Tanker sizes (base price = borewell water)'),
      wrapTable(['Tanker', '#Capacity', 'Base price ₹', 'Availability', ''], sizeRows),
      addSizeForm(),
      h('h2', { class: 'section-title' }, 'Water types'), wrapTable(['Water type', 'Price multiplier', 'Availability', ''], waterRows),
      h('h2', { class: 'section-title' }, 'Delivery slots (capacity = tankers per slot per day)'), wrapTable(['Slot', 'Capacity', 'Surcharge ₹', 'Availability', ''], slotRows));
  }
  function addSizeForm() {
    const f = h('form', { class: 'inline-form', novalidate: true },
      ...[['label', 'Name', 'text', 140], ['litres', 'Litres', 'number', 110], ['base_price', 'Base price ₹', 'number', 120], ['blurb', 'Description', 'text', 240]].map(([id, label, type, w]) =>
        h('div', { class: 'field', 'data-field': id }, h('label', { for: 'ns_' + id }, label), h('input', { class: 'input', id: 'ns_' + id, type, style: 'width:' + w + 'px' }), h('span', { class: 'field-error' }))),
      h('button', { class: 'btn btn-ghost btn-sm', type: 'submit' }, 'Add tanker size'));
    f.addEventListener('submit', async (e) => {
      e.preventDefault(); clearErrors(f);
      const body = {}; ['label', 'litres', 'base_price', 'blurb'].forEach((k) => { body[k] = $('#ns_' + k).value.trim(); });
      try { await api('/admin/sizes', { method: 'POST', body }); toast('Tanker size added.', 'success'); pricing(); }
      catch (err) { if (!showErrors(f, err.errors)) toast(err.message, 'error'); }
    });
    return f;
  }

  /* ---------- areas ---------- */
  async function areas() {
    loading();
    let r; try { r = await api('/admin/areas'); } catch (e) { return fail(e); }
    const rows = r.areas.map((a) => {
      const sur = num(a.surcharge, 90); let active = a.active;
      return h('tr', null, h('td', null, h('strong', null, a.name)), h('td', null, a.zone), h('td', null, sur), h('td', null, toggle(active, (v) => { active = v; }, 'Serving')),
        h('td', null, h('button', { class: 'btn btn-primary btn-sm', type: 'button', onclick: async () => { await save(api('/admin/areas/' + a.id, { method: 'PATCH', body: { surcharge: +sur.value, active } })); } }, 'Save')));
    });
    const f = h('form', { class: 'inline-form', novalidate: true },
      ...[['name', 'Area name', 180], ['zone', 'Zone', 140], ['surcharge', 'Surcharge ₹/tanker', 130]].map(([id, label, w]) =>
        h('div', { class: 'field', 'data-field': id }, h('label', { for: 'na_' + id }, label), h('input', { class: 'input', id: 'na_' + id, style: 'width:' + w + 'px', value: id === 'surcharge' ? '0' : '' }), h('span', { class: 'field-error' }))),
      h('button', { class: 'btn btn-ghost btn-sm', type: 'submit' }, 'Add area'));
    f.addEventListener('submit', async (e) => {
      e.preventDefault(); clearErrors(f);
      const body = { name: $('#na_name').value.trim(), zone: $('#na_zone').value.trim(), surcharge: $('#na_surcharge').value.trim() };
      try { await api('/admin/areas', { method: 'POST', body }); toast('Area added.', 'success'); areas(); }
      catch (err) { if (!showErrors(f, err.errors)) toast(err.message, 'error'); }
    });
    clear(tab).append(head('Service areas'), h('p', { class: 'muted' }, 'Turn an area off to stop accepting orders there. Orders are Bengaluru only (pincodes 560001–560110).'),
      wrapTable(['Area', 'Zone', 'Surcharge ₹ / tanker', 'Status', ''], rows), h('h2', { class: 'section-title' }, 'Add a new area'), f);
  }

  /* ---------- messages & customers ---------- */
  async function messages() {
    loading();
    let r; try { r = await api('/admin/messages'); } catch (e) { return fail(e); }
    setMsgCount(r.messages.filter((m) => !m.handled).length);
    clear(tab).append(head('Messages'), r.messages.length ? r.messages.map((m) => h('article', { class: 'msg' + (m.handled ? ' done' : '') },
      h('header', null, h('strong', null, m.name + ' · ' + m.topic), h('span', { class: 'muted' }, fmtDateTime(m.created_at))),
      h('div', { class: 'muted' }, [m.email, m.phone].filter(Boolean).join(' · ')), h('p', null, m.message),
      toggle(m.handled, async (v) => { await save(api('/admin/messages/' + m.id, { method: 'PATCH', body: { handled: v } }), v ? 'Marked handled.' : 'Marked open.'); messages(); }, 'Handled')))
      : h('div', { class: 'card empty-state' }, 'No messages yet.'));
  }
  async function customers() {
    loading();
    let r; try { r = await api('/admin/customers'); } catch (e) { return fail(e); }
    clear(tab).append(head('Customers'), r.customers.length ? wrapTable(['Name', 'Email', 'Phone', '#Orders', '#Delivered spend', 'Joined'], r.customers.map((c) => h('tr', null,
      h('td', null, h('strong', null, c.name)), h('td', null, c.email), h('td', null, c.phone), h('td', { class: 'num' }, String(c.orders)), h('td', { class: 'num' }, money(c.spent)), h('td', null, fmtShortDate(c.created_at)))))
      : h('div', { class: 'card empty-state' }, 'No registered customers yet. Guests can order without an account.'));
  }

  /* ---------- router ---------- */
  const TABS = { dashboard, orders, drivers, pricing, areas, messages, customers };
  function route() {
    const name = (location.hash || '#dashboard').slice(1);
    const fn = TABS[name] || dashboard;
    $$('#adminNav a').forEach((a) => a.classList.toggle('active', a.dataset.tab === (TABS[name] ? name : 'dashboard')));
    fn();
  }
  window.addEventListener('hashchange', route);
  route();
  api('/admin/stats').then((s) => setMsgCount(s.unread_messages)).catch(() => {});
})();
