/* TankerX helper: a small rule-based chat (not an AI model). Messages are rendered as text only. */
(function () {
  'use strict';
  const { h, api } = TX;
  if (document.body.classList.contains('admin')) return;

  const log = h('div', { class: 'bot-log', role: 'log', 'aria-live': 'polite' });
  const sugg = h('div', { class: 'bot-sugg' });
  const input = h('input', { class: 'input', placeholder: 'Ask about prices, providers, water needs…', maxlength: '300', 'aria-label': 'Your question' });
  const panel = h('section', { class: 'bot-panel', hidden: true, 'aria-label': 'TankerX helper' },
    h('header', null, h('b', null, 'TankerX helper'), h('span', { class: 'muted tiny' }, 'Rule-based, not AI')),
    log, sugg,
    h('form', { class: 'bot-form', novalidate: true, onsubmit: (e) => { e.preventDefault(); ask(input.value); } }, input, h('button', { class: 'btn btn-primary btn-sm', type: 'submit' }, 'Send')));
  const fab = h('button', { class: 'bot-fab', type: 'button', 'aria-label': 'Open TankerX helper', 'aria-expanded': 'false',
    onclick: () => { const open = panel.hidden; panel.hidden = !open; fab.setAttribute('aria-expanded', String(open)); if (open) { if (!log.children.length) hello(); input.focus(); } } }, 'Ask');
  document.body.append(panel, fab);

  const say = (text, who) => { log.append(h('div', { class: 'bot-msg ' + who }, text)); log.scrollTop = log.scrollHeight; };
  function chips(list) { sugg.replaceChildren(...(list || []).map((q) => h('button', { type: 'button', class: 'chip-btn', onclick: () => ask(q) }, q))); }
  function hello() {
    say('Hi! I can estimate your water needs, quote tanker prices and find providers for your area.', 'bot');
    chips(['How much water do I need for 4 people?', 'Price of a 6000 litre tanker', 'Which providers deliver in HSR Layout?']);
  }
  async function ask(q) {
    q = (q || '').trim(); if (!q) return;
    input.value = ''; say(q, 'me'); sugg.replaceChildren();
    try {
      const r = await api('/assistant', { method: 'POST', body: { message: q } });
      say(r.reply, 'bot');
      if (r.links && r.links.length) log.append(h('div', { class: 'bot-links' }, r.links.map((l) => h('a', { class: 'btn btn-ghost btn-sm', href: l.href }, l.label))));
      chips(r.suggestions);
    } catch (e) { say(e.message, 'bot'); }
  }
})();
