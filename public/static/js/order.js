/* TankerX order wizard: 4 steps + confirmation. State lives in S; the server
   is the source of truth for every price (client never computes totals). */
(function () {
  'use strict';
  const { h, $, clear, api, money, toast, busy, showErrors, clearErrors, fmtDate } = TX;
  const root = $('#wizard');
  if (!root) return;
  const panels = $('#panels'), progress = $('#progress'), summary = $('#summary');
  const STEPS = ['Tanker', 'Delivery', 'Details', 'Review'];
  const FIELD_STEP = {
    size_id: 1, water_type_id: 1, quantity: 1,
    area_id: 2, provider_id: 2, pincode: 2, address_line: 2, landmark: 2, delivery_date: 2, slot_id: 2,
    customer_name: 3, phone: 3, email: 3, notes: 3, payment_method: 3, accept_terms: 3,
  };

  let cfg = null;
  const S = {
    step: 1, water: null, size: null, qty: 1,
    area: null, pincode: '', address: '', landmark: '', date: null, dateTouched: false, slot: null,
    slots: [], slotsLoading: false,
    name: root.dataset.userName || '', phone: root.dataset.userPhone || '', email: root.dataset.userEmail || '',
    provider: null, providers: [], saved: [],
    notes: '', payment: 'cod', terms: false,
    quote: null, quoteError: null, done: null,
  };

  const byId = (list, id) => list.find((x) => x.id === id);
  const isoDate = (d) => d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  const parseIso = (s) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
  const addDays = (iso, n) => { const d = parseIso(iso); d.setDate(d.getDate() + n); return isoDate(d); };
  const slotName = (s) => { const t = s.label.replace('Express · ', ''); return t.charAt(0).toUpperCase() + t.slice(1); };
  const pinOk = (p) => /^\d{6}$/.test(p) && +p >= cfg.pincode_range[0] && +p <= cfg.pincode_range[1];

  /* ---------- small UI builders ---------- */
  function choice({ type = 'radio', name, value, checked, disabled, onChange, title, sub, price, wide, label }) {
    return h('label', { class: 'choice' + (wide ? ' wide' : '') },
      h('input', { type, name, value: String(value), checked: !!checked, disabled: !!disabled, onchange: onChange }),
      h('span', { class: 'box' }, h('span', null,
        h('strong', null, title), sub ? h('small', null, sub) : null, price ? h('span', { class: 'price' }, price) : null)));
  }
  function fieldWrap(name, label, control, opts = {}) {
    return h('div', { class: 'field' + (opts.full ? ' full' : ''), 'data-field': name },
      label ? h('label', { for: opts.for || name }, label, opts.optional ? h('span', { class: 'opt' }, ' (optional)') : null) : null,
      control, opts.hint ? h('span', { class: 'hint' }, opts.hint) : null, h('span', { class: 'field-error', role: 'alert' }));
  }
  const navRow = (back, next) => h('div', { class: 'wizard-nav' },
    back ? h('button', { class: 'btn btn-ghost', type: 'button', onclick: back.fn }, back.label) : h('span'),
    next ? h('button', { class: 'btn btn-primary', type: 'button', id: 'nextBtn', onclick: next.fn }, next.label) : null);

  /* ---------- step 1: tanker ---------- */
  function sizeAllowed(sizeId, waterId) { return cfg.price_matrix[sizeId][waterId] != null; }

  function stepTanker() {
    const maxQ = cfg.max_quantity;
    const qtyOut = h('output', { 'aria-live': 'polite' }, String(S.qty));
    const minus = h('button', { type: 'button', 'aria-label': 'Fewer tankers', disabled: S.qty <= 1, onclick: () => { S.qty--; render(); refreshQuote(); } }, '–');
    const plus = h('button', { type: 'button', 'aria-label': 'More tankers', disabled: S.qty >= maxQ, onclick: () => { S.qty++; render(); refreshQuote(); } }, '+');
    return h('div', null,
      h('h2', null, 'What do you need?'),
      h('p', { class: 'sub' }, 'Choose the water type and tanker size.'),
      h('h3', { class: 'group' }, 'Water type'),
      fieldWrap('water_type_id', null, h('div', { class: 'choice-grid' }, cfg.water_types.map((w) => choice({
        name: 'water', value: w.id, checked: S.water === w.id, title: w.name, sub: w.description,
        onChange: () => {
          S.water = w.id;
          if (S.size && !sizeAllowed(S.size, w.id)) { S.size = null; toast('That size is not available for ' + w.name + '. Please pick another.'); }
          render(); refreshQuote();
        },
      })))),
      h('h3', { class: 'group' }, 'Tanker size'),
      fieldWrap('size_id', null, h('div', { class: 'choice-grid' }, cfg.sizes.map((s) => {
        const p = cfg.price_matrix[s.id][S.water];
        return choice({
          name: 'size', value: s.id, checked: S.size === s.id, disabled: p == null,
          title: s.label + ' · ' + s.litres.toLocaleString('en-IN') + ' L', sub: p == null ? 'Not available for this water type' : s.blurb,
          price: p == null ? null : money(p) + ' per tanker',
          onChange: () => { S.size = s.id; render(); refreshQuote(); },
        });
      }))),
      h('h3', { class: 'group' }, 'Number of tankers'),
      fieldWrap('quantity', null, h('div', { class: 'stepper', role: 'group', 'aria-label': 'Number of tankers' }, minus, qtyOut, plus),
        { hint: 'Up to ' + maxQ + ' tankers per order.' }),
      navRow(null, { label: 'Continue to delivery', fn: () => go(2) }));
  }

  /* ---------- step 2: delivery ---------- */
  function areaSelect() {
    const zones = {};
    cfg.areas.forEach((a) => { (zones[a.zone] = zones[a.zone] || []).push(a); });
    const sel = h('select', { class: 'select', id: 'area_id', name: 'area_id', onchange: (e) => { S.area = +e.target.value || null; S.provider = null; renderSummary(); refreshQuote(); loadProviders(); } },
      h('option', { value: '' }, 'Select your area'),
      Object.entries(zones).map(([zone, list]) => h('optgroup', { label: zone },
        list.map((a) => h('option', { value: a.id, selected: S.area === a.id }, a.name + (a.surcharge ? '  (+₹' + a.surcharge + '/tanker)' : ''))))));
    return sel;
  }

  /* marketplace: choose a partner that delivers to the selected area (or let TankerX pick) */
  function providerSelect() {
    const sel = h('select', { class: 'select', id: 'provider_id', name: 'provider_id',
      onchange: (e) => { S.provider = +e.target.value || null; } },
      h('option', { value: '' }, S.providers.length ? 'Best available partner (recommended)' : 'TankerX will assign a partner'),
      S.providers.map((p) => h('option', { value: p.id, selected: S.provider === p.id }, p.name)));
    return sel;
  }
  async function loadProviders() {
    S.providers = [];
    if (S.area) { try { S.providers = (await api('/providers/for-area?area_id=' + S.area)).providers; } catch (e) { /* ignore */ } }
    if (!S.provider && S.wantProvider && S.providers.some((p) => p.id === S.wantProvider)) S.provider = S.wantProvider;
    if (S.provider && !S.providers.some((p) => p.id === S.provider)) S.provider = null;
    const holder = $('#providerHolder');
    if (holder) clear(holder).append(providerSelect());
  }
  function savedPicker() {
    if (!S.saved.length) return null;
    const sel = h('select', { class: 'select', id: 'saved_addr', onchange: (e) => {
      const a = S.saved.find((x) => x.id === +e.target.value);
      if (!a) return;
      S.area = a.area_id; S.pincode = a.pincode; S.address = a.address_line; S.landmark = a.landmark || ''; S.provider = null;
      render(); refreshQuote(); loadProviders();
    } }, h('option', { value: '' }, 'Choose a saved address…'),
      S.saved.map((a) => h('option', { value: a.id }, a.label + ' · ' + a.area_name)));
    return fieldWrap('saved_addr', 'Saved addresses', sel, { full: true, optional: true });
  }

  function dateChips() {
    const chips = [];
    for (let i = 0; i <= cfg.advance_days; i++) {
      const iso = addDays(cfg.today, i), d = parseIso(iso);
      const top = i === 0 ? 'Today' : i === 1 ? 'Tomorrow' : d.toLocaleDateString('en-IN', { weekday: 'short' });
      chips.push(choice({
        name: 'date', value: iso, checked: S.date === iso, title: String(d.getDate()),
        sub: top + ' · ' + d.toLocaleDateString('en-IN', { month: 'short' }),
        onChange: () => { S.date = iso; S.dateTouched = true; S.slot = null; loadSlots(); },
      }));
    }
    return h('div', { class: 'date-chips', role: 'radiogroup', 'aria-label': 'Delivery date' }, chips);
  }

  function slotGrid() {
    if (S.slotsLoading) return h('div', { class: 'loading-row' }, h('div', { class: 'spinner dark' }), 'Checking availability…');
    return h('div', { class: 'slot-grid' }, S.slots.map((s) => {
      const status = !s.available ? s.reason : (s.remaining <= 3 ? 'Only ' + s.remaining + ' left' : 'Available');
      const title = h('span', null, slotName(s), s.is_express ? h('span', { class: 'express-tag' }, 'Express') : null);
      return h('label', { class: 'choice' },
        h('input', { type: 'radio', name: 'slot', value: String(s.id), checked: S.slot === s.id, disabled: !s.available,
          onchange: () => { S.slot = s.id; renderSummary(); refreshQuote(); } }),
        h('span', { class: 'box' }, h('span', null,
          h('strong', null, title),
          h('small', { class: s.available ? 'ok' : 'bad' }, status),
          s.surcharge ? h('span', { class: 'price' }, '+' + money(s.surcharge)) : null)));
    }));
  }

  function stepDelivery() {
    const slotHolder = h('div', { id: 'slotHolder' }, slotGrid());
    return h('div', null,
      h('h2', null, 'Where and when?'),
      h('p', { class: 'sub' }, 'Delivery is available within Bengaluru only.'),
      h('div', { class: 'form-grid' },
        savedPicker(),
        fieldWrap('area_id', 'Area', areaSelect()),

        fieldWrap('pincode', 'Pincode', h('input', { class: 'input', id: 'pincode', name: 'pincode', inputmode: 'numeric', maxlength: '6', autocomplete: 'postal-code', placeholder: 'e.g. 560034', value: S.pincode,
          oninput: (e) => { S.pincode = e.target.value.replace(/\D/g, '').slice(0, 6); e.target.value = S.pincode; } }),
          { hint: 'Bengaluru pincodes ' + cfg.pincode_range[0] + '–' + cfg.pincode_range[1] }),
        fieldWrap('provider_id', 'Tanker partner', h('div', { id: 'providerHolder' }, providerSelect()),
          { for: 'provider_id', optional: true, full: true, hint: 'TankerX partners fulfil your order. Not sure? We pick the least busy partner for your area.' }),
        fieldWrap('address_line', 'Delivery address', h('textarea', { class: 'textarea', id: 'address_line', name: 'address_line', maxlength: '200', autocomplete: 'street-address', placeholder: 'House / flat no., building, street',
          oninput: (e) => { S.address = e.target.value; } }, S.address), { full: true }),
        fieldWrap('landmark', 'Landmark', h('input', { class: 'input', id: 'landmark', name: 'landmark', maxlength: '120', placeholder: 'Helps the driver find you', value: S.landmark,
          oninput: (e) => { S.landmark = e.target.value; } }), { optional: true, full: true })),
      h('h3', { class: 'group' }, 'Delivery date'),
      fieldWrap('delivery_date', null, dateChips()),
      h('h3', { class: 'group' }, 'Time slot'),
      fieldWrap('slot_id', null, slotHolder, { hint: 'Express delivery is available for today only and aims for 2–3 hours.' }),
      navRow({ label: 'Back', fn: () => go(1) }, { label: 'Continue to details', fn: () => go(3) }));
  }

  async function loadSlots(initial) {
    if (!S.date) S.date = cfg.today;
    S.slotsLoading = true; refreshSlotArea();
    try {
      let r = await api('/slots?date=' + S.date);
      if (initial && !S.dateTouched && !r.slots.some((s) => s.available) && cfg.advance_days > 0) {
        S.date = addDays(cfg.today, 1);
        r = await api('/slots?date=' + S.date);
      }
      S.slots = r.slots;
      const cur = S.slots.find((s) => s.id === S.slot);
      if (cur && !cur.available) S.slot = null;
    } catch (e) { toast(e.message, 'error'); S.slots = []; }
    S.slotsLoading = false;
    if (S.step === 2) render(); else renderSummary();
    refreshQuote();
  }
  function refreshSlotArea() { const holder = $('#slotHolder'); if (holder) clear(holder).append(slotGrid()); }

  /* ---------- step 3: details & payment ---------- */
  function stepDetails() {
    return h('div', null,
      h('h2', null, 'Your details'),
      h('p', { class: 'sub' }, 'We will call this number before the tanker arrives.'),
      h('div', { class: 'form-grid' },
        fieldWrap('customer_name', 'Full name', h('input', { class: 'input', id: 'customer_name', name: 'customer_name', autocomplete: 'name', maxlength: '80', value: S.name, oninput: (e) => { S.name = e.target.value; } })),
        fieldWrap('phone', 'Mobile number', h('input', { class: 'input', id: 'phone', name: 'phone', type: 'tel', autocomplete: 'tel', inputmode: 'tel', maxlength: '16', placeholder: '10-digit mobile', value: S.phone, oninput: (e) => { S.phone = e.target.value; } })),
        fieldWrap('email', 'Email', h('input', { class: 'input', id: 'email', name: 'email', type: 'email', autocomplete: 'email', maxlength: '120', value: S.email, oninput: (e) => { S.email = e.target.value; } }), { optional: true }),
        fieldWrap('notes', 'Notes for the driver', h('input', { class: 'input', id: 'notes', name: 'notes', maxlength: '300', placeholder: 'Gate code, sump location, etc.', value: S.notes, oninput: (e) => { S.notes = e.target.value; } }), { optional: true })),
      h('h3', { class: 'group' }, 'Payment'),
      fieldWrap('payment_method', null, h('div', { class: 'choice-grid' }, cfg.payment_methods.map((p) => choice({
        name: 'pay', value: p.code, checked: S.payment === p.code, title: p.label, sub: p.hint, wide: true,
        onChange: () => { S.payment = p.code; },
      })))),
      fieldWrap('accept_terms', null, h('label', { class: 'check' },
        h('input', { type: 'checkbox', id: 'accept_terms', checked: S.terms, onchange: (e) => { S.terms = e.target.checked; } }),
        h('span', null, 'I agree to the ', h('a', { href: '/terms', target: '_blank', rel: 'noopener' }, 'Terms'), ' and ', h('a', { href: '/privacy', target: '_blank', rel: 'noopener' }, 'Privacy policy'), '.'))),
      navRow({ label: 'Back', fn: () => go(2) }, { label: 'Review order', fn: () => go(4) }));
  }

  /* ---------- step 4: review ---------- */
  function stepReview() {
    const size = byId(cfg.sizes, S.size), water = byId(cfg.water_types, S.water), area = byId(cfg.areas, S.area);
    const slot = byId(S.slots, S.slot), pay = cfg.payment_methods.find((p) => p.code === S.payment);
    const row = (k, v, step) => h('div', null, h('dt', null, k), h('dd', null, v),
      h('button', { class: 'link-btn', type: 'button', onclick: () => go(step) }, 'Edit'));
    return h('div', null,
      h('h2', null, 'Review & confirm'),
      h('p', { class: 'sub' }, 'Check everything below, then place your order.'),
      h('dl', { class: 'review-list' },
        row('Order', S.qty + ' × ' + size.label + ' (' + size.litres.toLocaleString('en-IN') + ' L) · ' + water.name, 1),
        row('Deliver to', S.address.trim() + (S.landmark.trim() ? ', near ' + S.landmark.trim() : '') + ', ' + area.name + ', Bengaluru ' + S.pincode, 2),
        row('When', fmtDate(S.date) + ' · ' + (slot ? slot.label : ''), 2),
        row('Contact', S.name.trim() + ' · ' + S.phone.trim() + (S.email.trim() ? ' · ' + S.email.trim() : ''), 3),
        row('Payment', pay ? pay.label : '', 3)),
      h('div', { id: 'placeAlert' }),
      navRow({ label: 'Back', fn: () => go(3) }, { label: S.quote ? 'Place order · ' + money(S.quote.total) : 'Place order', fn: placeOrder }));
  }

  /* ---------- validation & navigation ---------- */
  function validate(step) {
    const e = {};
    if (step >= 1) {
      if (!S.water) e.water_type_id = 'Select a water type.';
      if (!S.size) e.size_id = 'Select a tanker size.';
    }
    if (step >= 2) {
      if (!S.area) e.area_id = 'Select your area.';
      if (!pinOk(S.pincode)) e.pincode = 'We deliver within Bengaluru only (pincodes ' + cfg.pincode_range[0] + '–' + cfg.pincode_range[1] + ').';
      if (S.address.trim().length < 8) e.address_line = 'Enter your full address (house/flat, street).';
      if (!S.date) e.delivery_date = 'Choose a delivery date.';
      const slot = byId(S.slots, S.slot);
      if (!slot) e.slot_id = 'Choose a delivery slot.';
      else if (!slot.available) e.slot_id = 'That slot is not available.';
    }
    if (step >= 3) {
      if (S.name.trim().length < 2) e.customer_name = 'Enter your full name.';
      if (!/^(?:\+?91|0)?[\s-]?[6-9](?:[\s-]?\d){9}$/.test(S.phone.trim())) e.phone = 'Enter a valid 10-digit mobile number.';
      if (S.email.trim() && !/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/.test(S.email.trim())) e.email = 'Enter a valid email or leave it blank.';
      if (!S.terms) e.accept_terms = 'Please accept the terms to continue.';
    }
    return e;
  }

  function go(target) {
    if (target > S.step) {
      for (let s = S.step; s < target; s++) {
        const errs = validate(s);
        if (Object.keys(errs).length) {
          if (s !== S.step) { S.step = s; render(); }
          showErrors(panels, errs);
          return;
        }
      }
    }
    S.step = target;
    render();
    window.scrollTo({ top: root.offsetTop - 80, behavior: 'smooth' });
    if (target === 2) { if (!S.slots.length) loadSlots(true); }
  }

  async function placeOrder() {
    const btn = $('#nextBtn'), alertEl = $('#placeAlert');
    clear(alertEl);
    busy(btn, true, 'Placing order…');
    const body = {
      size_id: S.size, water_type_id: S.water, quantity: S.qty, area_id: S.area, pincode: S.pincode,
      address_line: S.address.trim(), landmark: S.landmark.trim(), delivery_date: S.date, slot_id: S.slot,
      customer_name: S.name.trim(), phone: S.phone.trim(), email: S.email.trim(), notes: S.notes.trim(),
      payment_method: S.payment, accept_terms: S.terms, provider_id: S.provider,
    };
    try {
      const r = await api('/orders', { method: 'POST', body });
      S.done = r.order;
      try { sessionStorage.setItem('tx_last', JSON.stringify({ code: r.order.code, phone: r.order.phone })); } catch (e) { /* private mode */ }
      render();
      window.scrollTo({ top: root.offsetTop - 80, behavior: 'smooth' });
    } catch (err) {
      busy(btn, false);
      if (err.status === 409) { S.slot = null; await loadSlotsQuiet(); }
      const steps = Object.keys(err.errors || {}).map((k) => FIELD_STEP[k]).filter(Boolean);
      if (steps.length) {
        S.step = Math.min.apply(null, steps); render(); showErrors(panels, err.errors);
        toast(err.message, 'error');
      } else if (err.status === 409) {
        S.step = 2; render(); toast(err.message, 'error');
      } else {
        alertEl.append(h('div', { class: 'alert error', role: 'alert' }, err.message));
      }
    }
  }
  async function loadSlotsQuiet() { try { const r = await api('/slots?date=' + S.date); S.slots = r.slots; } catch (e) { /* ignore */ } }

  /* ---------- confirmation ---------- */
  function confirmation(o) {
    const tick = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M5 13l4 4L19 7"/></svg>';
    const tickEl = h('div', { class: 'tick' }); tickEl.innerHTML = tick; // constant markup, no user data
    return h('div', { class: 'panel' }, h('div', { class: 'success-box' },
      tickEl, h('h2', null, 'Order placed!'),
      h('p', { class: 'muted' }, 'Keep your order number to track delivery.'),
      h('div', { class: 'code-pill' }, o.code),
      h('dl', { class: 'kv', style: 'max-width:420px;margin:8px auto 22px;text-align:left' },
        h('div', null, h('dt', null, 'Delivery'), h('dd', null, fmtDate(o.delivery_date) + ', ' + o.slot_label)),
        h('div', null, h('dt', null, 'Area'), h('dd', null, o.area_name)),
        o.provider_name ? h('div', null, h('dt', null, 'Fulfilled by'), h('dd', null, o.provider_name)) : null,
        h('div', null, h('dt', null, 'Total'), h('dd', null, money(o.total))),
        h('div', null, h('dt', null, 'Payment'), h('dd', null, TX.payMethod(o.payment_method) + ' · ' + TX.payStatus(o.payment_status)))),
      h('p', { class: 'muted' }, 'Our team will confirm your order shortly. You can track it any time using your order number and mobile number.'),
      h('div', { style: 'display:flex;gap:12px;justify-content:center;flex-wrap:wrap' },
        h('a', { class: 'btn btn-primary', href: '/track?code=' + encodeURIComponent(o.code) }, 'Track this order'),
        h('a', { class: 'btn btn-ghost', href: '/order' }, 'Place another order'))));
  }

  /* ---------- render ---------- */
  function renderProgress() {
    clear(progress);
    if (S.done) { progress.classList.add('hide'); return; }
    progress.classList.remove('hide');
    STEPS.forEach((label, i) => {
      const n = i + 1;
      progress.append(h('button', {
        type: 'button', class: 'p-step' + (n === S.step ? ' active' : '') + (n < S.step ? ' done' : ''),
        'aria-current': n === S.step ? 'step' : null, disabled: n > S.step,
        onclick: () => { if (n < S.step) go(n); },
      }, h('b', null, n < S.step ? '✓' : String(n)), h('span', null, label)));
    });
  }

  function renderSummary() {
    clear(summary);
    if (S.done) { summary.classList.add('hide'); return; }
    summary.classList.remove('hide');
    summary.append(h('h3', null, 'Your order'));
    const size = byId(cfg.sizes, S.size), water = byId(cfg.water_types, S.water), area = byId(cfg.areas, S.area);
    const q = S.quote;
    if (!size || !q) {
      summary.append(h('p', { class: 'empty' }, S.quoteError || 'Choose a tanker size to see your price.'));
    } else {
      const row = (k, v, cls) => h('div', { class: 'summary-row ' + (cls || '') }, h('span', null, k), h('span', null, v));
      summary.append(
        row(q.quantity + ' × ' + size.label + ' ' + size.litres.toLocaleString('en-IN') + ' L', money(q.subtotal)),
        h('div', { class: 'hint', style: 'margin:-4px 0 6px' }, water.name + ' · ' + money(q.unit_price) + ' each'));
      if (area) summary.append(row('Area surcharge · ' + area.name, q.zone_surcharge ? money(q.zone_surcharge) : 'Free'));
      const slot = byId(S.slots, S.slot);
      if (slot) summary.append(row(slot.is_express ? 'Express delivery' : 'Delivery slot', q.slot_surcharge ? money(q.slot_surcharge) : 'Free'));
      summary.append(row('Total', money(q.total), 'total'));
      if (!q.complete) summary.append(h('p', { class: 'hint' }, 'Select area and time slot for your final price.'));
    }
    if (S.date && byId(S.slots, S.slot)) {
      summary.append(h('div', { class: 'summary-row' }, h('span', null, 'Delivery'), h('span', null, fmtDate(S.date).replace(/, \d{4}$/, '') + ', ' + slotName(byId(S.slots, S.slot)))));
    }
    const pv = byId(S.providers, S.provider);
    if (pv) summary.append(h('div', { class: 'summary-row' }, h('span', null, 'Partner'), h('span', null, pv.name)));
    summary.append(h('div', { class: 'trust' }, h('span', null, '✓ No advance payment needed for cash or UPI'), h('span', null, '✓ Free cancellation before dispatch'), h('span', null, '✓ Final price is what you pay')));
  }

  function render() {
    renderProgress();
    clear(panels);
    if (S.done) { root.style.gridTemplateColumns = '1fr'; panels.append(confirmation(S.done)); renderSummary(); return; }
    const body = [null, stepTanker, stepDelivery, stepDetails, stepReview][S.step]();
    panels.append(h('div', { class: 'panel' }, body));
    renderSummary();
  }

  let qToken = 0, qTimer;
  function refreshQuote() {
    clearTimeout(qTimer);
    qTimer = setTimeout(async () => {
      const my = ++qToken;
      if (!S.size || !S.water) { S.quote = null; S.quoteError = null; return renderSummary(); }
      try {
        const r = await api('/quote', { method: 'POST', body: { size_id: S.size, water_type_id: S.water, quantity: S.qty, area_id: S.area, slot_id: S.slot } });
        if (my !== qToken) return;
        S.quote = r.quote; S.quoteError = null;
      } catch (e) { if (my !== qToken) return; S.quote = null; S.quoteError = e.message; }
      renderSummary();
      const nb = $('#nextBtn');
      if (S.step === 4 && nb && S.quote && !nb.disabled) nb.textContent = 'Place order · ' + money(S.quote.total);
    }, 120);
  }

  /* ---------- boot ---------- */
  (async function init() {
    try { cfg = await api('/config'); }
    catch (e) { clear(panels).append(h('div', { class: 'panel' }, h('div', { class: 'alert error' }, e.message))); return; }
    S.water = cfg.water_types[0].id;
    const std = cfg.sizes.find((s) => s.litres === 6000) || cfg.sizes[0];
    S.size = sizeAllowed(std.id, S.water) ? std.id : null;
    const qs = new URLSearchParams(location.search);
    const pw = +qs.get('water'), ps = +qs.get('size'), pa = +qs.get('area'), pq = +qs.get('qty');
    if (byId(cfg.water_types, pw)) S.water = pw;
    if (byId(cfg.sizes, ps) && sizeAllowed(ps, S.water)) S.size = ps;
    if (byId(cfg.areas, pa)) S.area = pa;
    if (pq >= 1 && pq <= cfg.max_quantity) S.qty = pq;
    if (S.size && !sizeAllowed(S.size, S.water)) S.size = null;
    if (root.dataset.userName) { try { S.saved = (await api('/me/addresses')).addresses; } catch (e) { /* not logged in */ } }
    render();
    refreshQuote();
    S.wantProvider = +qs.get('provider') || null;
    await loadProviders();
  })();
})();
