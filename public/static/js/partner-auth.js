/* Partner onboarding and login forms */
(function () {
  'use strict';
  const { $, $$, api, setCsrf, busy, alertBox, showErrors, clearErrors } = TX;

  function wire(form, endpoint, collect, done) {
    if (!form) return;
    const alertEl = $('#formAlert', form), btn = $('#submitBtn', form);
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearErrors(form); alertBox(alertEl, '');
      busy(btn, true, 'Please wait…');
      try {
        const r = await api(endpoint, { method: 'POST', body: collect() });
        setCsrf(r.csrf); done(r);
      } catch (err) {
        busy(btn, false);
        if (!showErrors(form, err.errors) || err.status !== 422) alertBox(alertEl, err.message);
      }
    });
  }
  const val = (id) => ($('#' + id) ? $('#' + id).value : '');
  const checked = (name) => $$('input[name="' + name + '"]:checked').map((i) => i.value);

  wire($('#partnerLogin'), '/partner/login',
    () => ({ email: val('email'), password: val('password') }),
    () => { window.location.href = '/partner'; });

  wire($('#partnerApply'), '/partner/apply', () => ({
    business_name: val('business_name'), owner_name: val('owner_name'), email: val('email'), phone: val('phone'),
    password: val('password'), address: val('address'), about: val('about'),
    size_ids: checked('size_ids'), water_codes: checked('water_codes'), area_ids: checked('area_ids'),
    accept_terms: $('#accept_terms').checked,
  }), () => { window.location.href = '/partner'; });
})();
