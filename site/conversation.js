// The guest's private page: the stay (if any), Felipe's replies, and a box to write back.
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const params = new URLSearchParams(location.search);
  const token = params.get('t') || '';
  const back = params.has('back');
  const ICON_OK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const ICON_WAIT = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="2.2"/></svg>';
  let lastCount = -1, timer = 0;

  const parse = (iso) => { const [y, m, d] = iso.split('-').map(Number); return new Date(y, m - 1, d); };
  const long = (s) => parse(s).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
  const money = (cents) => { const w = '$' + Math.floor(cents / 100).toLocaleString('en-US'), c = cents % 100; return c ? `${w}<span class="c">.${String(c).padStart(2, '0')}</span>` : w; };
  const when = (iso) => new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });

  const STATES = {
    paid: ['You\'re booked.', 'Paid and confirmed. Felipe will text you the check-in details before you arrive.', 'Confirmed', true],
    pending: ['Confirming your payment.', 'This takes a few seconds. You can keep this page open.', 'Waiting for payment', false],
    expired: ['Payment wasn\'t finished.', 'Nothing was charged and the nights were released. Book again or write to Felipe below.', 'Not booked', false],
    confirmed: ['You\'re booked.', 'Felipe confirmed your nights. You\'ll get the check-in details and your door code before you arrive.', 'Confirmed', true],
    requested: ['Request sent.', 'Nothing was charged. Felipe will confirm your nights by text, usually within the hour.', 'Waiting for Felipe', false],
    open: ['Your conversation with Felipe.', 'Felipe\'s replies show up here, and we email you when one arrives.', '', true],
  };

  function render(d) {
    const st = d.kind === 'booking' ? d.status : 'open';
    let [title, lead, label, ok] = STATES[st] || STATES.open;
    if (back && st === 'pending') { title = 'Payment not finished.'; lead = 'Your nights are held for half an hour. Go back to the home page to try again, or write to Felipe below.'; }
    $('[data-title]').textContent = d.first_name && (st === 'paid' || st === 'confirmed') ? `You're booked, ${d.first_name}.` : title;
    $('[data-lead]').textContent = lead;
    const facts = $('[data-facts]');
    if (d.home || d.arrival) {
      const rows = [];
      if (d.home) rows.push(['Home', d.home]);
      if (d.arrival) rows.push(['Arrive', `${long(d.arrival)}, from 3 pm`], ['Leave', `${long(d.departure)}, by 11 am`]);
      if (d.guests) rows.push(['Guests', String(d.guests)]);
      if (d.quote) rows.push(['Total', money(d.quote.total_cents)]);
      if (label) rows.push(['Status', `<span class="talk__state ${ok ? '' : 'is-wait'}">${ok ? ICON_OK : ICON_WAIT}${label}</span>`]);
      facts.innerHTML = rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('');
      facts.hidden = false;
    }
    // a booked stay can join the guest's account, where they can change or cancel it
    const keep = document.querySelector('[data-keep]');
    if (keep && d.kind === 'booking' && !d.in_account && ['paid', 'confirmed', 'requested'].includes(d.status)) {
      const next = `account?claim=${encodeURIComponent(token)}`;
      keep.querySelector('[data-keep-link]').href = `signin?new=1&next=${encodeURIComponent(next)}`;
      keep.hidden = false;
    }
    const list = $('[data-msgs]');
    if (d.messages.length !== lastCount) {
      lastCount = d.messages.length;
      list.replaceChildren();
      if (!d.messages.length) {
        const li = document.createElement('li');
        li.className = 'talk__empty';
        li.textContent = 'Write to Felipe here. His replies appear on this page.';
        list.append(li);
      }
      for (const m of d.messages) {
        const li = document.createElement('li');
        li.className = m.from === 'you' ? 'you' : 'host';
        const p = document.createElement('p');
        p.textContent = m.body;
        const t = document.createElement('time');
        t.dateTime = m.at;
        t.textContent = `${m.from === 'you' ? 'You' : 'Felipe'}, ${when(m.at)}`;
        li.append(p, t);
        list.append(li);
      }
      list.scrollTop = list.scrollHeight;
    }
    clearTimeout(timer);
    timer = setTimeout(load, st === 'pending' && !back ? 3000 : 20000);
  }

  async function load() {
    if (!token) { $('[data-lead]').textContent = 'This link is missing its key. Use the link from your message.'; return; }
    try {
      const r = await fetch('api/thread?t=' + encodeURIComponent(token));
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail);
      render(d);
    } catch (e) {
      $('[data-lead]').textContent = e.message || 'Couldn\'t load your conversation. Refresh in a minute.';
      timer = setTimeout(load, 20000);
    }
  }

  $('[data-reply]').addEventListener('submit', async (e) => {
    e.preventDefault();
    const box = $('#r-text'), help = $('[data-help]'), btn = $('[data-reply] button');
    if (!box.value.trim()) { box.setAttribute('aria-invalid', 'true'); box.focus(); return; }
    btn.disabled = true; btn.setAttribute('aria-busy', 'true');
    help.textContent = '';
    try {
      const r = await fetch('api/thread?t=' + encodeURIComponent(token), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: box.value }) });
      if (!r.ok) throw new Error((await r.json()).detail);
      box.value = '';
      await load();
    } catch (err) {
      help.textContent = err.message || 'That didn\'t send. Try again.';
      help.classList.add('is-error');
    }
    btn.disabled = false; btn.removeAttribute('aria-busy');
  });
  $('#r-text').addEventListener('input', (e) => e.target.removeAttribute('aria-invalid'));
  document.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && document.activeElement.id === 'r-text') $('[data-reply]').requestSubmit(); });
  load();
})();
