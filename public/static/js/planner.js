/* Water planner (client-side maths) + monthly spend for logged-in customers. */
(function () {
  'use strict';
  const { h, $, clear, api, money } = TX;
  const PER_PERSON = 135;
  const out = $('#plannerOut');
  let cfg = null;

  const num = (id, lo, hi) => Math.min(hi, Math.max(lo, parseFloat($('#' + id).value) || 0));

  function render() {
    if (!cfg) return;
    const people = num('pp', 1, 5000), storage = num('pst', 0, 500000), level = num('plv', 0, 100);
    const water = $('#pwt').value;
    const daily = people * PER_PERSON, monthly = daily * 30;
    const have = storage * level / 100;
    const days = daily ? have / daily : 0;
    const w = cfg.water_types.find((x) => x.code === water);
    clear(out).append(
      h('h2', null, 'Your estimate'),
      h('dl', { class: 'kv' },
        h('div', null, h('dt', null, 'Daily use'), h('dd', null, daily.toLocaleString('en-IN') + ' L')),
        h('div', null, h('dt', null, 'Monthly use'), h('dd', null, monthly.toLocaleString('en-IN') + ' L')),
        h('div', null, h('dt', null, 'Lasts'), h('dd', null, storage ? (days < 1 ? 'less than a day' : days.toFixed(1) + ' days') + ' from current level' : 'No storage entered')),
        h('div', null, h('dt', null, days < 2 ? 'Advice' : 'Next top-up'), h('dd', null, days < 2 ? 'Order soon: you may run dry within 2 days.' : 'Order in about ' + Math.max(0, Math.floor(days - 1)) + ' day(s).'))),
      h('h3', { class: 'group' }, 'Tankers needed per month (' + w.name.toLowerCase() + ')'),
      h('div', { class: 'table-wrap' }, h('table', { class: 'price-table' },
        h('thead', null, h('tr', null, ['Size', 'Per tanker', 'Tankers / month', 'Approx. cost'].map((t) => h('th', null, t)))),
        h('tbody', null, cfg.sizes.map((s) => {
          const unit = cfg.price_matrix[s.id][w.id];
          if (unit == null) return h('tr', null, h('td', null, s.label + ' · ' + TX.litres(s.litres)), h('td', { class: 'na', colspan: '3' }, 'Not available for this water type'));
          const n = Math.ceil(monthly / s.litres);
          return h('tr', null, h('td', null, s.label + ' · ' + TX.litres(s.litres)), h('td', null, money(unit)), h('td', null, String(n)), h('td', { class: 'price' }, money(n * unit)));
        })))),
      h('p', { class: 'muted tiny', style: 'margin-top:10px' }, 'Estimate only: excludes area charges (₹0–₹300 per tanker) and express slots. Your exact price is shown when you order.'),
      h('a', { class: 'btn btn-accent', href: '/order' }, 'Order a tanker'));
  }

  async function budget() {
    const box = $('#budgetBox');
    clear(box).append(h('h2', null, 'This month\'s tanker spend'));
    try {
      const r = await api('/me/summary');
      box.append(h('dl', { class: 'kv' },
        h('div', null, h('dt', null, 'Orders this month'), h('dd', null, String(r.orders))),
        h('div', null, h('dt', null, 'Water ordered'), h('dd', null, r.litres.toLocaleString('en-IN') + ' L')),
        h('div', null, h('dt', null, 'Spent'), h('dd', null, money(r.spent)))));
      const field = h('input', { class: 'input', type: 'number', min: '0', max: '1000000', placeholder: 'Set a monthly budget (₹)' });
      const msg = h('p', { class: 'muted' });
      const upd = () => {
        const b = parseFloat(field.value) || 0;
        msg.textContent = b ? (r.spent <= b ? 'Within budget: ' + money(b - r.spent) + ' left.' : 'Over budget by ' + money(r.spent - b) + '.') : '';
        try { localStorage.setItem('tx_budget', field.value); } catch (e) { /* ignore */ }
      };
      try { field.value = localStorage.getItem('tx_budget') || ''; } catch (e) { /* ignore */ }
      field.addEventListener('input', upd);
      box.append(h('div', { class: 'field', style: 'max-width:320px' }, field), msg); upd();
    } catch (e) {
      box.append(h('p', { class: 'muted' }, e.status === 401 ? 'Log in to see what you have spent on tankers this month.' : e.message),
        e.status === 401 ? h('a', { class: 'btn btn-ghost btn-sm', href: '/login?next=/planner' }, 'Log in') : null);
    }
  }

  ['pp', 'pst', 'plv', 'pwt'].forEach((id) => $('#' + id).addEventListener('input', render));
  api('/config').then((c) => { cfg = c; render(); }).catch((e) => clear(out).append(h('div', { class: 'alert error' }, e.message)));
  budget();
})();
