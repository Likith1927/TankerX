/* Saved addresses panel on the account page */
(function () {
  'use strict';
  const { h, $, clear, api, toast } = TX;
  const mount = $('#addresses');
  if (!mount) return;
  let cfg = null;

  async function load() {
    const list = (await api('/me/addresses')).addresses;
    clear(mount);
    mount.append(h('h2', null, 'Saved addresses'), h('p', { class: 'sub' }, 'Use these to fill your delivery details in one tap when ordering.'));
    if (!list.length) mount.append(h('p', { class: 'muted' }, 'No saved addresses yet.'));
    list.forEach((a) => mount.append(h('div', { class: 'addr-row' },
      h('div', null, h('b', null, a.label), h('div', { class: 'muted tiny' }, a.address_line + ', ' + a.area_name + ' ' + a.pincode)),
      h('button', { class: 'btn btn-ghost btn-sm', type: 'button', onclick: async () => {
        try { await api('/me/addresses/' + a.id, { method: 'DELETE' }); await load(); } catch (e) { toast(e.message, 'error'); }
      } }, 'Delete'))));
    mount.append(form());
  }

  function form() {
    const f = {};
    const field = (k, label, ctrl) => h('div', { class: 'field', 'data-field': k }, h('label', null, label), ctrl, h('span', { class: 'field-error', role: 'alert' }));
    f.label = h('input', { class: 'input', maxlength: '30', placeholder: 'Home, Office…' });
    f.address_line = h('input', { class: 'input', maxlength: '200', placeholder: 'House / flat no., building, street' });
    f.landmark = h('input', { class: 'input', maxlength: '120' });
    f.pincode = h('input', { class: 'input', inputmode: 'numeric', maxlength: '6', placeholder: '560034' });
    f.area_id = h('select', { class: 'select' }, h('option', { value: '' }, 'Select area'), cfg.areas.map((a) => h('option', { value: a.id }, a.name)));
    const form = h('form', { novalidate: true, style: 'margin-top:18px' },
      h('h3', { class: 'group' }, 'Add an address'),
      h('div', { class: 'form-grid' }, field('label', 'Name', f.label), field('area_id', 'Area', f.area_id),
        field('address_line', 'Address', f.address_line), field('pincode', 'Pincode', f.pincode), field('landmark', 'Landmark (optional)', f.landmark)),
      h('button', { class: 'btn btn-primary btn-sm', type: 'submit' }, 'Save address'));
    form.addEventListener('submit', async (e) => {
      e.preventDefault(); TX.clearErrors(form);
      try {
        await api('/me/addresses', { method: 'POST', body: { label: f.label.value, address_line: f.address_line.value, landmark: f.landmark.value, pincode: f.pincode.value, area_id: +f.area_id.value || null } });
        toast('Address saved.', 'success'); await load();
      } catch (err) { if (!TX.showErrors(form, err.errors)) toast(err.message, 'error'); }
    });
    return form;
  }

  api('/config').then((c) => { cfg = c; return load(); }).catch((e) => clear(mount).append(h('div', { class: 'alert error' }, e.message)));
})();
