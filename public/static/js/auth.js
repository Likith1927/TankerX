/* Login, signup and staff login */
(function () {
  'use strict';
  const { $, api, busy, showErrors, clearErrors, alertBox, setCsrf } = TX;

  function wire(form, endpoint, fields, onDone) {
    if (!form) return;
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearErrors(form);
      const alertEl = $('#formAlert', form);
      alertBox(alertEl, '');
      const body = {};
      fields.forEach((f) => { body[f] = $('#' + f, form).value.trim(); });
      body.password = $('#password', form).value;      // never trim passwords
      if (form.dataset.admin === '1') body.admin = true;
      const btn = $('#submitBtn', form);
      busy(btn, true);
      try {
        const r = await api(endpoint, { method: 'POST', body });
        setCsrf(r.csrf);
        onDone(r);
      } catch (err) {
        busy(btn, false);
        if (!showErrors(form, err.errors)) alertBox(alertEl, err.message);
        else if (err.status !== 422) alertBox(alertEl, err.message);
      }
    });
  }

  const login = $('#loginForm');
  wire(login, '/auth/login', ['email'], (r) => {
    const admin = login.dataset.admin === '1';
    window.location.href = admin ? (/^\/staff\//.test(login.dataset.next || '') ? login.dataset.next : '/admin') : (login.dataset.next || '/account');
  });
  const signup = $('#signupForm');
  wire(signup, '/auth/signup', ['name', 'email', 'phone'], () => {
    window.location.href = signup.dataset.next || '/account';
  });
})();
