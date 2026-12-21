/* Logged-in customer's order history */
(function () {
  'use strict';
  const { h, $, clear, api, money, fmtDate, toast, modal } = TX;
  const box = $('#orders');

  function card(o) {
    const reorder = '/order?' + new URLSearchParams({ water: o.water_type_id, size: o.size_id, area: o.area_id, qty: o.quantity });
    return h('article', { class: 'card order-card' },
      h('header', null, h('span', { class: 'code' }, o.code), TX.badge(o.status, o.status_label)),
      h('div', { class: 'meta' },
        h('span', null, h('b', null, o.quantity + ' × ' + o.size_label), ' · ' + o.litres.toLocaleString('en-IN') + ' L ' + o.water_name),
        h('span', null, fmtDate(o.delivery_date) + ', ' + o.slot_label),
        h('span', null, o.area_name),
        h('span', null, h('b', null, money(o.total)), ' · ' + TX.payStatus(o.payment_status))),
      h('footer', null,
        h('a', { class: 'btn btn-primary btn-sm', href: '/track?code=' + encodeURIComponent(o.code) }, 'Track'),
        h('a', { class: 'btn btn-ghost btn-sm', href: reorder }, 'Reorder'),
        o.can_cancel ? h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: () => cancel(o) }, 'Cancel') : null));
  }

  function cancel(o) {
    modal('Cancel order ' + o.code + '?', [h('p', { class: 'muted' }, 'You can cancel until the tanker is dispatched.')], [
      { label: 'Keep order' },
      { label: 'Cancel order', class: 'btn-danger', onClick: async (close) => {
        try { await api('/orders/' + encodeURIComponent(o.code) + '/cancel', { method: 'POST', body: {} }); close(); toast('Order cancelled.', 'success'); load(); }
        catch (e) { close(); toast(e.message, 'error'); }
      } },
    ]);
  }

  async function load() {
    try {
      const r = await api('/me/orders');
      clear(box);
      if (!r.orders.length) {
        box.append(h('div', { class: 'card empty-state' }, h('h3', null, 'No orders yet'),
          h('p', null, 'When you place an order while logged in, it will show up here.'),
          h('a', { class: 'btn btn-accent', href: '/order' }, 'Order a tanker')));
        return;
      }
      r.orders.forEach((o) => box.append(card(o)));
    } catch (e) {
      clear(box).append(h('div', { class: 'alert error' }, e.message));
    }
  }
  load();
})();
