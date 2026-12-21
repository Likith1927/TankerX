/* TankerX shared helpers. Everything user-supplied is inserted with textContent
   (via TX.h), never innerHTML, so order/customer data cannot inject markup. */
(function () {
  'use strict';
  const TX = (window.TX = {});

  /* ---------- DOM builder ---------- */
  TX.h = function (tag, attrs, ...children) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === false || v == null) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = v;
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (v === true) el.setAttribute(k, '');
        else el.setAttribute(k, v);
      }
    }
    for (const c of children.flat(Infinity)) {
      if (c == null || c === false) continue;
      el.append(c.nodeType ? c : document.createTextNode(String(c)));
    }
    return el;
  };
  const h = TX.h;
  TX.$ = (sel, root) => (root || document).querySelector(sel);
  TX.$$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  TX.clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };

  /* ---------- API ---------- */
  const meta = () => document.querySelector('meta[name="csrf-token"]');
  TX.setCsrf = (t) => { if (t && meta()) meta().content = t; };

  TX.api = async function (path, { method = 'GET', body } = {}) {
    const opts = { method, credentials: 'same-origin', headers: { Accept: 'application/json' } };
    if (method !== 'GET') {
      opts.headers['Content-Type'] = 'application/json';
      opts.headers['X-CSRF-Token'] = meta() ? meta().content : '';
      opts.body = JSON.stringify(body || {});
    }
    let res;
    try { res = await fetch('/api' + path, opts); }
    catch (e) { throw { message: 'Network problem. Check your connection and try again.', status: 0, errors: {} }; }
    let data = null;
    try { data = await res.json(); } catch (e) { /* non-JSON */ }
    if (!res.ok || !data || data.ok === false) {
      throw { message: (data && data.message) || 'Something went wrong. Please try again.', status: res.status, errors: (data && data.errors) || {} };
    }
    return data;
  };

  /* ---------- Formatting ---------- */
  TX.money = (n) => '₹' + Number(n || 0).toLocaleString('en-IN');
  TX.litres = (n) => Number(n).toLocaleString('en-IN') + ' L';
  const parts = (s) => s.split(/[-: T]/).map(Number);
  TX.fmtDate = (s) => {
    const [y, m, d] = parts(s);
    return new Date(y, m - 1, d).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
  };
  TX.fmtShortDate = (s) => {
    const [y, m, d] = parts(s);
    return new Date(y, m - 1, d).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
  };
  TX.fmtDateTime = (s) => {
    const [y, m, d, hh, mm] = parts(s);
    return new Date(y, m - 1, d, hh, mm).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
  };
  const PAY_METHOD = { cod: 'Cash on delivery', upi_on_delivery: 'UPI on delivery', online_demo: 'Online (demo)' };
  const PAY_STATUS = { unpaid: 'Unpaid', paid: 'Paid', refund_pending: 'Refund pending', refunded: 'Refunded' };
  TX.payMethod = (c) => PAY_METHOD[c] || c;
  TX.payStatus = (c) => PAY_STATUS[c] || c;
  TX.badge = (status, label) => h('span', { class: 'badge badge-' + status }, label || status);

  /* ---------- Toasts ---------- */
  TX.toast = function (msg, type) {
    const box = document.getElementById('toasts');
    if (!box) return;
    const t = h('div', { class: 'toast ' + (type || ''), role: 'status' }, msg);
    box.append(t);
    setTimeout(() => t.remove(), 4500);
  };

  /* ---------- Forms ---------- */
  TX.clearErrors = function (root) {
    TX.$$('.field.invalid', root).forEach((f) => f.classList.remove('invalid'));
    TX.$$('.field-error', root).forEach((e) => { e.textContent = ''; });
  };
  TX.showErrors = function (root, errors) {
    let first = null;
    for (const [name, msg] of Object.entries(errors || {})) {
      const f = TX.$('[data-field="' + name + '"]', root);
      if (!f) continue;
      f.classList.add('invalid');
      const e = TX.$('.field-error', f);
      if (e) e.textContent = msg;
      if (!first) first = f;
    }
    if (first) {
      const input = TX.$('input,select,textarea', first);
      if (input) input.focus({ preventScroll: true });
      first.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    return !!first;
  };
  TX.alertBox = function (container, msg, type) {
    TX.clear(container);
    if (msg) container.append(h('div', { class: 'alert ' + (type || 'error'), role: 'alert' }, msg));
  };
  TX.busy = function (btn, on, label) {
    if (!btn) return;
    if (on) {
      btn.dataset.label = btn.textContent;
      btn.disabled = true;
      TX.clear(btn).append(h('span', { class: 'spinner' }), label || 'Please wait…');
    } else {
      btn.disabled = false;
      btn.textContent = btn.dataset.label || btn.textContent;
    }
  };

  /* ---------- Modal ---------- */
  TX.modal = function (title, bodyNodes, actions) {
    const close = () => { backdrop.remove(); document.removeEventListener('keydown', onKey); };
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    const backdrop = h('div', { class: 'modal-backdrop', onclick: (e) => { if (e.target === backdrop) close(); } },
      h('div', { class: 'modal', role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
        h('h3', null, title), bodyNodes,
        h('div', { class: 'modal-actions' }, (actions || []).map((a) =>
          h('button', { class: 'btn ' + (a.class || 'btn-ghost'), type: 'button', onclick: () => a.onClick ? a.onClick(close) : close() }, a.label)))));
    document.body.append(backdrop);
    document.addEventListener('keydown', onKey);
    const f = backdrop.querySelector('input,select,textarea,button');
    if (f) f.focus();
    return close;
  };

  /* ---------- Order timeline (shared by tracking page and admin) ---------- */
  const FLOW = [['placed', 'Order placed'], ['confirmed', 'Confirmed'], ['dispatched', 'Out for delivery'], ['delivered', 'Delivered']];
  TX.timeline = function (order) {
    const done = new Map(order.events.map((e) => [e.status, e]));
    const ul = h('ul', { class: 'timeline' });
    const cancelled = order.status === 'cancelled';
    FLOW.forEach(([code, label]) => {
      const ev = done.get(code);
      if (!ev && cancelled) return;
      ul.append(h('li', { class: ev ? '' : 'pending' },
        h('span', { class: 'dot' }),
        h('strong', null, label),
        ev ? h('small', null, TX.fmtDateTime(ev.at) + (ev.note ? ' · ' + ev.note : '')) : h('small', null, 'Pending')));
    });
    if (cancelled) {
      const ev = done.get('cancelled');
      ul.append(h('li', { class: 'cancelled' }, h('span', { class: 'dot' }), h('strong', null, 'Cancelled'),
        ev ? h('small', null, TX.fmtDateTime(ev.at) + (ev.note ? ' · ' + ev.note : '')) : null));
    }
    return ul;
  };

  /* ---------- Page chrome ---------- */
  document.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-logout]');
    if (!btn) return;
    btn.disabled = true;
    try { const r = await TX.api('/auth/logout', { method: 'POST' }); TX.setCsrf(r.csrf); } catch (err) { /* ignore */ }
    window.location.href = '/';
  });
  const toggle = document.getElementById('navToggle');
  if (toggle) toggle.addEventListener('click', () => {
    const nav = document.getElementById('nav');
    const open = nav.classList.toggle('open');
    toggle.setAttribute('aria-expanded', String(open));
  });
})();
