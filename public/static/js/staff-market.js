/* Staff page: approve / reject / suspend marketplace providers. */
(function () {
  'use strict';
  const { h, $, clear, api, toast, badge } = TX;
  const box = $('#staffBody');

  async function setStatus(p, status) {
    try { await api('/staff/providers/' + p.id, { method: 'PATCH', body: { status } }); toast(p.name + ': ' + status, 'success'); load(); }
    catch (e) { toast(e.message, 'error'); }
  }
  function card(p) {
    const real = p.kind !== 'partner';
    const btns = [];
    if (!real) {
      if (p.status !== 'approved') btns.push(h('button', { class: 'btn btn-primary btn-sm', type: 'button', onclick: () => setStatus(p, 'approved') }, 'Approve'));
      if (p.status === 'pending') btns.push(h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => setStatus(p, 'rejected') }, 'Reject'));
      if (p.status === 'approved') btns.push(h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => setStatus(p, 'suspended') }, 'Suspend'));
    } else {
      btns.push(h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => setStatus(p, p.status === 'approved' ? 'suspended' : 'approved') }, p.status === 'approved' ? 'Hide listing' : 'Show listing'));
    }
    return h('article', { class: 'card order-card' },
      h('header', null, h('b', null, p.name), badge(p.status === 'approved' ? 'delivered' : p.status === 'pending' ? 'placed' : 'cancelled', p.status)),
      h('div', { class: 'meta' },
        h('span', null, p.kind_label + (p.is_demo ? ' · demo' : '')),
        p.owner_name ? h('span', null, p.owner_name + ' · ' + (p.owner_email || '')) : null,
        p.phone ? h('span', null, p.phone) : null,
        real ? null : h('span', null, p.areas.length + ' areas · ' + p.total_orders + ' orders (' + p.open_orders + ' open)'),
        real ? h('span', { class: 'muted' }, 'Real listing (not a partner), source verified ' + (p.verified_on || '')) : h('span', { class: 'muted' }, p.sizes_text + ' · ' + p.services_text),
        !real && p.description ? h('span', { class: 'muted' }, p.description) : null),
      h('footer', null, btns));
  }
  async function load() {
    try {
      const r = await api('/staff/providers');
      clear(box);
      const pending = r.providers.filter((p) => p.status === 'pending');
      box.append(h('h2', null, 'Awaiting approval (' + pending.length + ')'));
      if (!pending.length) box.append(h('p', { class: 'muted' }, 'No pending applications.'));
      pending.forEach((p) => box.append(card(p)));
      box.append(h('h2', { style: 'margin-top:24px' }, 'All providers'));
      r.providers.filter((p) => p.status !== 'pending').forEach((p) => box.append(card(p)));
    } catch (e) { clear(box).append(h('div', { class: 'alert error' }, e.message)); }
  }
  const f = {};
  const inp = (k, label, ph) => h('div', { class: 'field' }, h('label', null, label), (f[k] = h('input', { class: 'input', placeholder: ph || '' })));
  f.kind = h('select', { class: 'select' }, [['independent', 'Independent supplier'], ['platform', 'Online platform'], ['utility', 'Government utility']].map(([v, t]) => h('option', { value: v }, t)));
  const form = h('form', { class: 'panel', novalidate: true },
    h('h2', null, 'Add a real provider listing'),
    h('p', { class: 'sub' }, 'Only add businesses you have verified from their own website or a news source. Listings never receive orders.'),
    h('div', { class: 'form-grid' }, inp('name', 'Business name'), h('div', { class: 'field' }, h('label', null, 'Type'), f.kind),
      inp('phone', 'Phone', '+91 ...'), inp('website', 'Website', 'https://'), inp('source_url', 'Source link', 'https://'),
      inp('address', 'Address (optional)'), inp('coverage', 'Areas covered'), inp('tagline', 'One-line description')),
    h('button', { class: 'btn btn-primary', type: 'submit' }, 'Add listing'));
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/staff/listings', { method: 'POST', body: { name: f.name.value, kind: f.kind.value, phone: f.phone.value, website: f.website.value,
        source_url: f.source_url.value, address: f.address.value, coverage: f.coverage.value, tagline: f.tagline.value } });
      toast('Listing added.', 'success'); form.reset(); load();
    } catch (err) { toast(err.message, 'error'); }
  });
  const qi = h('input', { class: 'input', value: 'water tanker supplier', maxlength: '80', 'aria-label': 'Search text' });
  const imp = h('div', { class: 'panel' }, h('h2', null, 'Import from Google Maps'),
    h('p', { class: 'sub' }, 'Pulls up to 20 public listings (name, phone, website, link). Needs the Places key set on the server. Try different searches, e.g. "water tanker HSR Layout".'),
    h('div', { style: 'display:flex;gap:10px;flex-wrap:wrap' }, qi,
      h('button', { class: 'btn btn-primary', type: 'button', onclick: async (e) => {
        e.target.disabled = true;
        try { const r = await api('/staff/import-places', { method: 'POST', body: { query: qi.value } }); toast('Added ' + r.added + ' listings.', 'success'); load(); }
        catch (err) { toast(err.message, 'error'); }
        e.target.disabled = false;
      } }, 'Import')));
  const logBox = h('div', { class: 'panel' });
  async function loadLog() {
    try {
      const r = await api('/staff/notifications');
      clear(logBox).append(h('h2', null, 'Email and WhatsApp log'),
        h('p', { class: 'sub' }, 'Email keys set: ' + (r.config.email_configured ? 'yes' : 'NO') + ' · WhatsApp keys set: ' + (r.config.whatsapp_configured ? 'yes' : 'NO')),
        h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: async () => {
          try { const t = await api('/staff/test-email', { method: 'POST' }); toast('Test to ' + t.to + ': ' + t.status + (t.error ? ' (' + t.error + ')' : ''), t.status === 'sent' ? 'success' : 'error'); loadLog(); }
          catch (e) { toast(e.message, 'error'); }
        } }, 'Send test email'),
        r.notifications.map((n) => h('div', { class: 'addr-row' }, h('div', null, h('b', null, n.channel + ' → ' + n.to_addr), h('div', { class: 'muted tiny' }, (n.subject || '') + ' · ' + n.created_at + (n.error ? ' · ' + n.error : ''))), badge(n.status === 'sent' ? 'delivered' : n.status === 'failed' ? 'cancelled' : 'placed', n.status))));
    } catch (e) { clear(logBox).append(h('p', { class: 'muted' }, e.message)); }
  }
  loadLog();
  box.parentElement.append(logBox, imp, form);
  load();
})();
