// The guest portal: your stays, one stay and its messages, changing and cancelling it, billing, invoices and your details.
// One page with real addresses (account, account/stays/…, account/billing, …) that work on refresh.
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const S = window.SPStrip;
  const ROOT = document.querySelector('base').getAttribute('href') || '/';
  const view = $('[data-view]');
  const coarse = matchMedia('(pointer: coarse)').matches;
  const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const ICON = {
    ok: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    wait: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="2.2"/></svg>',
    off: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 12h10" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
    back: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    bad: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 7v6M12 16.5v.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
    left: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M15 6l-6 6 6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    right: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M9 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };
  let me = null;

  // ---------- helpers ----------
  const h = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const money = (cents, html = true, always = false) => {
    const neg = cents < 0, a = Math.abs(cents);
    const w = (neg ? '−' : '') + '$' + Math.floor(a / 100).toLocaleString('en-US'), c = String(a % 100).padStart(2, '0');
    if (c === '00' && !always) return w;
    return html ? `${w}<span class="c">.${c}</span>` : `${w}.${c}`;
  };
  const cents = (v) => money(v, true, true);  // the invoice shows every cent
  const short = (s) => S.parse(s).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  const long = (s) => S.long(s);
  const span = (a, b) => (S.parse(a).getMonth() === S.parse(b).getMonth() ? `${short(a)} to ${S.parse(b).getDate()}` : `${short(a)} to ${short(b)}`);
  const year = (s) => S.parse(s).getFullYear();
  const nights = (a, b) => Math.round((S.parse(b) - S.parse(a)) / 864e5);
  const when = (iso) => new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  const dayOf = (iso) => new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  // free cancellation ends at check-in time (3 pm Denver) five days ahead: say it the way the site does
  const freeEnd = (iso) => `${new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })} at 3 pm`;

  async function api(path, { method = 'GET', body } = {}) {
    const r = await fetch('api/' + path, body !== undefined || method !== 'GET'
      ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) } : {});
    let data = {};
    try { data = await r.json(); } catch { /* empty */ }
    if (r.status === 401 && path !== 'auth/signin') { toSignin(); throw new Error('Sign in to see this.'); }
    if (!r.ok) { const e = new Error(data.detail || 'That didn’t go through. Try again in a minute.'); e.status = r.status; throw e; }
    return data;
  }
  const here = () => location.pathname.slice(ROOT.length).replace(/\/+$/, '') || 'account';
  function toSignin() {
    const next = here() + location.search;
    location.replace(`signin?next=${encodeURIComponent(next)}`);
  }
  function go(path, replace = false) {
    history[replace ? 'replaceState' : 'pushState']({}, '', ROOT + path);
    render();
  }
  const notice = (text, bad = false) => `<div class="notice${bad ? ' is-bad' : ''}" role="${bad ? 'alert' : 'status'}">${bad ? ICON.bad : ICON.ok}<p>${h(text)}</p></div>`;
  const back = (href, text) => `<a class="p-back" href="${href}">${ICON.back}${h(text)}</a>`;
  const loading = (tall = false) => { view.setAttribute('aria-busy', 'true'); view.innerHTML = `<span class="skel${tall ? ' skel--tall' : ''}"></span><span class="skel"></span><span class="skel"></span>`; };
  function failed(err, retry) {
    view.removeAttribute('aria-busy');
    view.innerHTML = `<div class="p-head"><h1>That didn’t load.</h1><p class="p-lead">${h(err.message)}</p></div><button class="btn btn--quiet" type="button" data-retry>Try again</button>`;
    $('[data-retry]', view).addEventListener('click', retry);
  }
  function shown(title) {
    view.removeAttribute('aria-busy');
    document.title = `${title}, South Pearl`;
    const head = $('h1', view);
    if (head && document.activeElement !== document.body && !view.contains(document.activeElement)) { head.tabIndex = -1; head.focus({ preventScroll: true }); }
  }
  const STATE = {
    booked: ['Confirmed', 'ok'], staying: ['You’re there', 'ok'], requested: ['Waiting for Felipe', 'wait'], paying: ['Confirming payment', 'wait'],
    'change-waiting': ['Change waiting for payment', 'wait'], past: ['Stayed', 'off'], cancelled: ['Cancelled', 'off'], unpaid: ['Not paid', 'off'],
  };
  const stateTag = (st) => { const [w, k] = STATE[st] || ['', 'off']; return `<span class="state ${k === 'wait' ? 'is-wait' : k === 'off' ? 'is-off' : ''}">${ICON[k]}${w}</span>`; };

  // ---------- your stays ----------
  async function stays() {
    loading();
    let d;
    try { d = await api('stays'); } catch (e) { failed(e, stays); return; }
    const rows = d.upcoming.map((s) => {
      const owed = s.pending ? `<div class="owed"><p>Your change to ${h(span(s.pending.arrival, s.pending.departure))} is held until ${h(new Date(new Date(s.pending.created_at).getTime() + 35 * 6e4).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }))}.</p>${s.pending.pay_url ? `<a class="btn btn--small" href="${h(s.pending.pay_url)}">Pay ${money(s.pending.delta_cents, false)}</a>` : ''}</div>` : '';
      return `<a class="stay-row" href="account/stays/${h(s.id)}">
          <img class="stay-row__photo" src="${h(s.photo)}" width="48" height="48" alt="">
          <span class="stay-row__name">${h(s.name)}<span class="stay-row__when">${h(span(s.arrival, s.departure))}, ${s.nights} night${s.nights === 1 ? '' : 's'}</span></span>
          ${stateTag(s.state)}
          <span class="stay-row__total">${money(s.total_cents)}</span>
        </a>${owed}`;
    }).join('');
    const past = d.past.map((s) => `<li>
        <a class="past__go" href="account/stays/${h(s.id)}">${h(s.name)}<span class="past__when">${h(span(s.arrival, s.departure))}, ${year(s.arrival)}</span></a>
        ${stateTag(s.state)}
        <a class="btn btn--quiet" href="./?home=${h(s.home)}#plan">Book again</a>
      </li>`).join('');
    view.innerHTML = `
      <div class="p-head"><h1>Your stays, ${h(me.first_name || 'welcome')}.</h1>
        <p class="p-lead">Open a stay to message Felipe, change your dates or cancel.</p></div>
      ${d.upcoming.length ? `<div class="stays glass">${rows}</div>`
        : `<div class="glass empty"><p>No stays coming up. Your nights show up here once you book.</p><a class="btn" href="./#plan">Pick your nights</a></div>`}
      ${d.past.length ? `<h2 class="p-sub">Past and cancelled</h2><ul class="past">${past}</ul>` : ''}
      <p class="muted small p-note">Booked with another email? <a class="linkish" href="account/profile#emails">Add it</a> and those stays show up here.</p>`;
    shown('Your stays');
  }

  // ---------- one stay ----------
  async function stay(id) {
    loading(true);
    const q = new URLSearchParams(location.search);
    let s;
    try { s = await api(`stays/${encodeURIComponent(id)}${q.get('changed') ? `?changed=${encodeURIComponent(q.get('changed'))}` : ''}`); } catch (e) { failed(e, () => stay(id)); return; }
    let top = '';
    if (s.change_result) top = s.change_result.status === 'applied' ? notice('Your stay is changed. We emailed you the details.')
      : s.change_result.status === 'failed' ? notice('Hospitable wouldn’t move your stay, so nothing changed and your payment was refunded. Felipe has a note and will help.', true)
        : notice('Confirming your payment. This takes a few seconds.');
    if (q.has('cancelled')) top = notice(Number(q.get('cancelled')) ? `Your stay is cancelled. ${money(Number(q.get('cancelled')), false)} is on its way back to your card; it takes 5 to 10 days to show.` : 'Your stay is cancelled. We emailed you a note.');
    const lead = {
      booked: 'Booked and paid. Felipe texts you the check-in details before you arrive.', staying: 'Enjoy your stay. Message Felipe here if you need anything.',
      requested: 'Felipe will confirm your nights by text, usually within the hour. Nothing has been charged.', paying: 'Confirming your payment.',
      'change-waiting': 'A change is waiting for payment.', past: 'Thanks for staying.', cancelled: 'This stay is cancelled.',
    }[s.state] || '';
    const rows = [
      ['Arrive', `${long(s.arrival)}, from 3 pm`], ['Leave', `${long(s.departure)}, by 11 am`], ['Nights', String(s.nights)],
      ['Guests', s.rules.guests ? `<span class="guests-edit"><label class="visually-hidden" for="g-sel">Guests</label><select id="g-sel" data-guests>${Array.from({ length: s.sleeps }, (_, i) => `<option value="${i + 1}"${i + 1 === s.guests ? ' selected' : ''}>${i + 1}</option>`).join('')}</select><button class="btn btn--quiet btn--small" type="button" data-save-guests hidden>Save</button></span>` : String(s.guests)],
      ['Total', money(s.total_cents)],
      ...(s.paid_cents ? [['Paid', money(s.paid_cents)]] : []),
      ...(s.refunded_cents ? [['Refunded', money(s.refunded_cents)]] : []),
      ['Status', stateTag(s.state)],
      ...(s.code ? [['Confirmation', h(s.code)]] : []),
      ...(s.invoice ? [['Invoice', `<a class="linkish" href="account/invoices/${h(s.invoice)}">${h(s.invoice)}</a>`]] : []),
    ];
    const canDates = s.rules.dates !== 'none';
    const freeLine = s.can_cancel && s.state !== 'requested' && new Date(s.free_until) > new Date()
      ? `<p class="muted small">Free cancellation until ${h(freeEnd(s.free_until))}.</p>`
      : (!s.can_cancel && ['booked', 'staying', 'requested'].includes(s.state) && s.cancel_why ? `<p class="muted small">${h(s.cancel_why)}</p>` : '');
    view.innerHTML = `${back('account', 'Your stays')}${top}
      <div class="p-grid">
        <section class="p-stay" aria-labelledby="stay-title">
          <h1 id="stay-title">${h(s.name)}</h1>
          <p class="p-lead">${h(lead)}</p>
          <dl class="facts">${rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>
          <p class="form__help" aria-live="polite" data-guests-help></p>
          <div class="acts">
            ${canDates ? `<a class="btn btn--quiet" href="account/stays/${h(s.id)}/change">Change dates</a>` : ''}
            ${s.can_cancel ? `<a class="btn btn--stop" href="account/stays/${h(s.id)}/cancel">Cancel this stay</a>` : ''}
          </div>
          ${freeLine}
        </section>
        <section class="chat glass" aria-label="Messages with Felipe">
          <ol class="chat__msgs" data-msgs aria-live="polite"></ol>
          <form class="chat__reply" data-reply novalidate>
            <label for="r-text" class="visually-hidden">Write to Felipe</label>
            <textarea id="r-text" rows="2" placeholder="Write to Felipe" required></textarea>
            <button class="btn" type="submit">Send</button>
            <p class="form__help" aria-live="polite" data-help></p>
          </form>
        </section>
      </div>`;
    drawMsgs(s.messages);
    wireChat(s.id);
    const sel = $('[data-guests]', view);
    if (sel) {
      const save = $('[data-save-guests]', view), gh = $('[data-guests-help]', view);
      sel.addEventListener('change', () => { save.hidden = Number(sel.value) === s.guests; });
      save.addEventListener('click', async () => {
        save.disabled = true; save.setAttribute('aria-busy', 'true'); gh.classList.remove('is-error'); gh.textContent = 'Saving';
        try {
          const r = await api(`stays/${s.id}/change`, { method: 'POST', body: { arrival: s.arrival, departure: s.departure, guests: Number(sel.value) } });
          if (r.status === 'pay') { location.href = r.pay_url; return; }
          s.guests = Number(sel.value); save.hidden = true; gh.textContent = `Saved: ${s.guests} guest${s.guests === 1 ? '' : 's'}.`;
        } catch (e) { gh.textContent = e.message; gh.classList.add('is-error'); }
        save.disabled = false; save.removeAttribute('aria-busy');
      });
    }
    shown(s.name);
    if (s.state === 'paying' || (s.change_result && s.change_result.status === 'pending_payment')) setTimeout(() => { if (here() === `account/stays/${id}`) stay(id); }, 3000);
  }

  function drawMsgs(msgs) {
    const list = $('[data-msgs]', view);
    list.replaceChildren();
    if (!msgs.length) {
      const li = document.createElement('li');
      li.className = 'chat__empty';
      li.textContent = 'Write to Felipe here. His replies show up on this page, and we email you when one arrives.';
      list.append(li);
    }
    for (const m of msgs) {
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

  function wireChat(id) {
    const form = $('[data-reply]', view), box = $('#r-text'), help = $('[data-help]', form), btn = $('button', form);
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!box.value.trim()) { box.setAttribute('aria-invalid', 'true'); box.focus(); return; }
      btn.disabled = true; btn.setAttribute('aria-busy', 'true'); help.textContent = ''; help.classList.remove('is-error');
      try {
        await api(`stays/${id}/messages`, { method: 'POST', body: { text: box.value } });
        box.value = '';
        const s = await api(`stays/${id}`);
        drawMsgs(s.messages);
      } catch (err) { help.textContent = err.message; help.classList.add('is-error'); }
      btn.disabled = false; btn.removeAttribute('aria-busy');
    });
    box.addEventListener('input', () => box.removeAttribute('aria-invalid'));
    box.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) form.requestSubmit(); });
  }

  // ---------- change dates: the strip of nights again ----------
  async function change(id) {
    loading(true);
    let s, cal;
    try { [s, cal] = await Promise.all([api(`stays/${encodeURIComponent(id)}`), api(`stays/${encodeURIComponent(id)}/calendar`)]); } catch (e) { failed(e, () => change(id)); return; }
    const rules = cal.rules;
    if (rules.dates === 'none') {
      view.innerHTML = `${back(`account/stays/${h(id)}`, 'Back to your stay')}<section class="panel glass"><h1>These dates can’t change here.</h1><p class="p-lead">${h(rules.why)}</p><div class="panel__acts"><a class="btn" href="account/stays/${h(id)}">Message Felipe</a></div></section>`;
      shown('Change your dates');
      return;
    }
    const extend = rules.dates === 'extend';
    const ds = S.stays(cal.days.slice(0, 180));
    const pick = { inDay: extend ? s.arrival : null, outDay: null, quote: null, seq: 0 };
    const backNotice = new URLSearchParams(location.search).has('back') ? notice('Payment not finished, so nothing changed. Your new nights are held for half an hour if you want to try again.', true) : '';
    view.innerHTML = `${back(`account/stays/${h(id)}`, 'Back to your stay')}${backNotice}
      <div class="p-head"><h1>Change your dates</h1>
        <p class="p-lead">${extend ? h(rules.why) : 'Pick new nights. Nights you keep cost what you paid; new nights cost today’s price.'}</p></div>
      <form class="change glass" data-change novalidate>
        <div class="nights">
          <div class="nights__top">
            <p class="nights__hint" id="c-hint" aria-live="polite"></p>
            <div class="nights__arrows">
              <button type="button" class="icon-btn icon-btn--small" data-scroll="-1" aria-label="Earlier nights">${ICON.left}</button>
              <button type="button" class="icon-btn icon-btn--small" data-scroll="1" aria-label="Later nights">${ICON.right}</button>
            </div>
          </div>
          <div class="nights__strip" data-strip tabindex="0" role="group" aria-label="Nights, with the price of each" aria-describedby="c-hint"></div>
          <ul class="legend" aria-hidden="true">
            <li><i class="legend__mine"></i>Your stay now</li>
            <li><i class="legend__yours"></i>New dates</li>
            <li><i class="legend__open"></i>Open</li>
            <li><i class="legend__taken"></i>Not available</li>
            <li data-min-note hidden></li>
          </ul>
        </div>
        <div class="change__foot" data-foot>
          <p class="change__sum" data-sum></p>
          <button class="btn" type="submit" data-go disabled>Change dates</button>
        </div>
        <p class="form__help" aria-live="polite" data-help></p>
        <details class="how" data-how hidden><summary>How it’s worked out</summary><table class="bill num"><tbody data-bill></tbody></table></details>
      </form>
      <p class="muted small p-note">Want another home, or something this can’t do? <a class="linkish" href="account/stays/${h(id)}">Message Felipe</a>.</p>`;
    const strip = $('[data-strip]', view), hintEl = $('#c-hint'), sum = $('[data-sum]', view), goBtn = $('[data-go]', view), foot = $('[data-foot]', view);
    S.draw(strip, ds, { note: $('[data-min-note]', view) });
    const byDate = Object.fromEntries(ds.map((d) => [d.date, d]));
    const hint = (t, warn = false) => { hintEl.textContent = t; hintEl.classList.toggle('is-warn', warn); };
    const startHint = () => hint(extend ? `${coarse ? 'Tap' : 'Pick'} the new morning you leave.` : `${coarse ? 'Tap' : 'Pick'} the night you arrive, then the morning you leave.`);
    startHint();
    sum.innerHTML = `<strong>Your stay now: ${h(span(s.arrival, s.departure))}</strong>, ${s.nights} night${s.nights === 1 ? '' : 's'}, ${money(s.total_cents)}.`;
    const first = [...strip.children].find((b) => b.dataset.date >= s.arrival) || strip.children[0];
    if (first) strip.scrollLeft = Math.max(0, first.offsetLeft - 80);

    function free(date) { const d = byDate[date]; return d && (d.mine || (d.available && d.price > 0)); }
    function choose(date) {
      const d = byDate[date];
      if (extend) {
        if (date <= s.arrival) { hint('Your stay starts before that. Pick a later morning.', true); return; }
        for (let n = s.departure; n < date; n = S.addDays(n, 1)) if (!free(n)) { hint(`${long(n)} is taken, so the stay can’t run past it.`, true); return; }
        if (date < s.departure) { hint('Here you can add nights at the end. To leave earlier, message Felipe.', true); return; }
        pick.outDay = date;
      } else if (!pick.inDay || pick.outDay || date <= pick.inDay) {
        if (!d || !d.open) { hint('That night is taken. Pick another.', true); return; }
        if (d.no_checkin && !d.mine) { hint('Check-in isn’t possible that day. Pick another.', true); return; }
        pick.inDay = date; pick.outDay = null;
        hint(`Arriving ${long(date)}. Now the morning you leave.`);
      } else {
        for (let n = pick.inDay; n < date; n = S.addDays(n, 1)) if (!free(n)) { hint(`${long(n)} is taken, so the stay can’t run past it.`, true); return; }
        pick.outDay = date;
      }
      S.mark(strip, { inDay: pick.inDay, outDay: pick.outDay });
      if (pick.inDay && pick.outDay) { hint(`Leaving ${long(pick.outDay)}.${extend ? '' : ' Pick another night to start over.'}`); price(); } else { sum.innerHTML = `Arriving ${h(long(pick.inDay))}.`; goBtn.disabled = true; foot.classList.remove('is-set'); }
    }

    async function price() {
      const seq = ++pick.seq;
      goBtn.disabled = true;
      sum.textContent = 'Pricing your new dates';
      try {
        const q = await api(`stays/${id}/change/quote`, { method: 'POST', body: { arrival: pick.inDay, departure: pick.outDay, guests: s.guests } });
        if (seq !== pick.seq) return;
        pick.quote = q;
        const n = q.nights;
        const diff = q.delta_cents > 0 ? `<strong>${money(q.delta_cents)} more.</strong>` : q.delta_cents < 0 ? (q.refund_now ? `<strong>${money(-q.delta_cents)} back to your card.</strong>` : `<strong>${money(-q.delta_cents)} less.</strong>`) : '<strong>The same price.</strong>';
        sum.innerHTML = `${h(span(q.arrival, q.departure))}, ${n} night${n === 1 ? '' : 's'}. Was ${money(q.old_total)}, now ${money(q.total_cents)}.<br>${diff}`;
        goBtn.textContent = q.delta_cents > 0 && q.by_card ? `Pay ${money(q.delta_cents, false)}` : q.delta_cents < 0 && q.refund_now ? `Change and get ${money(-q.delta_cents, false)} back` : 'Change dates';
        goBtn.disabled = false;
        foot.classList.add('is-set');
        $('[data-bill]', view).innerHTML = `
          ${q.kept ? `<tr><td>${q.kept} night${q.kept === 1 ? '' : 's'} you keep, at what you paid</td><td>${money(q.nightly.slice(0, q.nightly.length).filter((_, i) => byDate[S.addDays(q.arrival, i)] && byDate[S.addDays(q.arrival, i)].mine).reduce((a, b) => a + b, 0))}</td></tr>` : ''}
          ${q.added ? `<tr><td>${q.added} new night${q.added === 1 ? '' : 's'}, at today’s price</td><td>${money(q.nightly.filter((_, i) => !(byDate[S.addDays(q.arrival, i)] && byDate[S.addDays(q.arrival, i)].mine)).reduce((a, b) => a + b, 0))}</td></tr>` : ''}
          <tr><td>Cleaning</td><td>${money(q.cleaning_cents)}</td></tr>
          <tr><td>Lodging and sales tax, ${h(q.tax_percent)}%</td><td>${money(q.taxes_cents)}</td></tr>
          <tr class="total"><td>New total</td><td>${money(q.total_cents)}</td></tr>`;
        $('[data-how]', view).hidden = false;
      } catch (e) {
        if (seq !== pick.seq) return;
        sum.textContent = '';
        hint(e.message, true);
        foot.classList.remove('is-set');
      }
    }

    strip.addEventListener('click', (e) => { const b = e.target.closest('.night'); if (b) choose(b.dataset.date); });
    $$('[data-scroll]', view).forEach((b) => b.addEventListener('click', () => strip.scrollBy({ left: Number(b.dataset.scroll) * strip.clientWidth * 0.8, behavior: calm() ? 'auto' : 'smooth' })));
    $('[data-change]', view).addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!pick.quote) return;
      const help = $('[data-help]', view);
      goBtn.disabled = true; goBtn.setAttribute('aria-busy', 'true'); help.classList.remove('is-error');
      help.textContent = pick.quote.delta_cents > 0 && pick.quote.by_card ? 'Opening the secure payment page' : 'Changing your stay';
      try {
        const r = await api(`stays/${id}/change`, { method: 'POST', body: { arrival: pick.quote.arrival, departure: pick.quote.departure, guests: s.guests } });
        if (r.status === 'pay') { location.href = r.pay_url; return; }
        go(`account/stays/${id}?changed=${encodeURIComponent(r.change)}`);
        return;
      } catch (err) { help.textContent = err.message; help.classList.add('is-error'); }
      goBtn.disabled = false; goBtn.removeAttribute('aria-busy');
    });
    shown('Change your dates');
  }

  // ---------- cancel ----------
  async function cancel(id) {
    loading();
    let q;
    try { q = await api(`stays/${encodeURIComponent(id)}/cancel/quote`); } catch (e) { failed(e, () => cancel(id)); return; }
    const head = `${back(`account/stays/${h(id)}`, 'Back to your stay')}`;
    if (!q.allowed) {
      view.innerHTML = `${head}<section class="panel glass"><h1>This stay can’t be cancelled here.</h1><p class="p-lead">${h(q.why)}</p><div class="panel__acts"><a class="btn" href="account/stays/${h(id)}">Message Felipe</a></div></section>`;
      shown('Cancel your stay');
      return;
    }
    const fmt = freeEnd(q.free_until);
    const lead = q.nothing_paid ? 'Nothing was charged, so nothing is due.' : q.full ? `You’re cancelling before ${fmt}, so everything you paid comes back.` : `Free cancellation ended ${fmt}. Here’s what comes back.`;
    const lines = q.lines.map((l) => `<tr><td>${h(l.label)}</td><td>${money(l.cents)}</td></tr>`).join('');
    const to = q.cards.length ? `To your ${h(q.cards.join(' and '))}, in 5 to 10 days.` : 'To the card you paid with, in 5 to 10 days.';
    view.innerHTML = `${head}<section class="panel glass" aria-labelledby="c-title">
        <h1 id="c-title">Cancel your stay at ${h(q.name)}, ${h(span(q.arrival, q.departure))}?</h1>
        <p class="p-lead">${h(lead)}</p>
        ${q.nothing_paid ? '' : `<table class="bill num"><tbody>${q.full ? '' : lines}<tr class="total"><td>You get back</td><td>${money(q.refund_cents)}</td></tr></tbody></table><p class="muted small">${to}</p>`}
        <div class="panel__acts">
          <a class="btn btn--quiet" href="account/stays/${h(id)}">Keep my stay</a>
          <button class="btn btn--stop" type="button" data-cancel>${q.refund_cents ? `Cancel and refund ${money(q.refund_cents, false)}` : 'Cancel my stay'}</button>
        </div>
        <p class="form__help" aria-live="polite" data-help></p>
      </section>`;
    $('[data-cancel]', view).addEventListener('click', async (e) => {
      const btn = e.currentTarget, help = $('[data-help]', view);
      btn.disabled = true; btn.setAttribute('aria-busy', 'true'); help.classList.remove('is-error'); help.textContent = 'Cancelling and refunding';
      try {
        const r = await api(`stays/${id}/cancel`, { method: 'POST' });
        go(`account/stays/${id}?cancelled=${r.refunded_cents}`);
        return;
      } catch (err) { help.textContent = err.message; help.classList.add('is-error'); }
      btn.disabled = false; btn.removeAttribute('aria-busy');
    });
    shown('Cancel your stay');
  }

  // ---------- billing ----------
  const WHAT = { booking: 'Payment', change: 'Payment for a change', cancel: 'Refund, cancelled', 'host-cancel': 'Refund, cancelled by Felipe', 'change-failed': 'Refund, change didn’t go through' };
  async function billing() {
    loading();
    let b;
    try { b = await api('billing'); } catch (e) { failed(e, billing); return; }
    const pays = b.payments.map((p) => `<tr>
        <td>${h(dayOf(p.at))}</td><td><a href="account/stays/${h(p.stay_id)}">${h(p.stay)}</a></td>
        <td>${h(p.kind === 'refund' && p.reason === 'change' ? 'Refund, shorter stay' : WHAT[p.reason] || (p.kind === 'refund' ? 'Refund' : 'Payment'))}</td>
        <td class="ledger__card">${h(p.card)}</td>
        <td class="num${p.kind === 'refund' ? ' is-back' : ''}">${money(p.kind === 'refund' ? -p.amount_cents : p.amount_cents)}</td>
        <td>${p.receipt ? `<a href="${h(p.receipt)}" target="_blank" rel="noopener">Receipt</a>` : ''}</td></tr>`).join('');
    const invs = b.invoices.map((i) => `<li><span><strong>${h(i.number)}</strong><span class="past__when">${h(i.stay)}${i.cancelled ? ', cancelled' : ''}</span></span><a class="btn btn--quiet btn--small" href="account/invoices/${h(i.number)}">Open</a></li>`).join('');
    const cards = b.cards === null ? '<p class="muted small">Your saved cards didn’t load just now. Try again in a minute.</p>'
      : b.cards.length ? `<ul class="cards">${b.cards.map((c) => `<li><span>${h(c.brand)} ending ${h(c.last4)} <span class="muted small">expires ${h(c.exp)}</span></span><button class="btn btn--quiet btn--small" type="button" data-remove="${h(c.id)}">Remove</button></li>`).join('')}</ul>`
        : '<p class="muted small">No saved cards. When you pay while signed in, Stripe can save your card for next time.</p>';
    view.innerHTML = `<div class="p-head"><h1>Billing</h1><p class="p-lead">Every payment and refund, an invoice for each stay, and your saved cards.</p></div>
      <h2 class="p-sub">Payments and refunds</h2>
      ${b.payments.length ? `<div class="glass box ledger-wrap"><table class="ledger"><thead><tr><th>Date</th><th>Stay</th><th>What</th><th class="ledger__card">Card</th><th class="num">Amount</th><th><span class="visually-hidden">Receipt</span></th></tr></thead><tbody>${pays}</tbody></table></div>`
        : '<div class="glass empty"><p>No payments yet. They show up here when you book.</p></div>'}
      <div class="cols">
        <section><h2 class="p-sub">Invoices</h2>${b.invoices.length ? `<ul class="cards">${invs}</ul>` : '<p class="muted small">Each stay gets an invoice once it’s paid.</p>'}</section>
        <section><h2 class="p-sub">Saved cards</h2><div data-cards>${cards}</div><p class="form__help" aria-live="polite" data-card-help></p></section>
      </div>
      <section class="section p-note"><h2>Invoice details</h2>
        <p class="muted small">Printed on your invoices. Leave them empty to use your name and email.</p>
        <form class="p-form" data-bill-form novalidate>
          <div class="form__pair">
            <div class="field"><label for="b-name">Name</label><input id="b-name" name="bill_name" autocomplete="name" value="${h(b.bill.name)}"></div>
            <div class="field"><label for="b-co">Company <span class="opt">(optional)</span></label><input id="b-co" name="bill_company" autocomplete="organization" value="${h(b.bill.company)}"></div>
          </div>
          <div class="field"><label for="b-addr">Address <span class="opt">(optional)</span></label><textarea id="b-addr" name="bill_address" rows="3" autocomplete="street-address">${h(b.bill.address)}</textarea></div>
          <div class="row"><button class="btn" type="submit">Save</button><p class="form__help" aria-live="polite" data-help></p></div>
        </form></section>`;
    $$('[data-remove]', view).forEach((btn) => btn.addEventListener('click', async () => {
      const help = $('[data-card-help]', view);
      btn.disabled = true; btn.setAttribute('aria-busy', 'true');
      try { await api(`billing/cards/${encodeURIComponent(btn.dataset.remove)}`, { method: 'DELETE' }); btn.closest('li').remove(); help.textContent = 'Card removed.'; } catch (e) { help.textContent = e.message; help.classList.add('is-error'); btn.disabled = false; }
      btn.removeAttribute('aria-busy');
    }));
    saveForm($('[data-bill-form]', view));
    shown('Billing');
  }

  function saveForm(form, after) {
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const help = $('[data-help]', form), btn = $('button[type="submit"]', form);
      btn.disabled = true; btn.setAttribute('aria-busy', 'true'); help.classList.remove('is-error'); help.textContent = '';
      try { me = await api('me', { method: 'PATCH', body: Object.fromEntries(new FormData(form)) }); help.textContent = 'Saved.'; if (after) after(); } catch (err) { help.textContent = err.message; help.classList.add('is-error'); }
      btn.disabled = false; btn.removeAttribute('aria-busy');
    });
  }

  // ---------- an invoice ----------
  async function invoice(num) {
    loading(true);
    let v;
    try { v = await api(`invoices/${encodeURIComponent(num)}`); } catch (e) { failed(e, () => invoice(num)); return; }
    const seller = [v.seller.business || v.seller.name, `Felipe, host`, v.seller.address, v.seller.web, `Short-term rental registration ${v.seller.registration}`].filter(Boolean).join('\n');
    const pays = v.payments.map((p) => `<tr class="is-sub"><td>${p.kind === 'refund' ? 'Refunded' : 'Paid'} ${h(dayOf(p.at + 'T12:00:00'))}${p.card ? `, ${h(p.card)}` : ''}</td><td>${cents(p.kind === 'refund' ? p.amount_cents : -p.amount_cents)}</td></tr>`).join('');
    const kept = v.paid_cents - v.refunded_cents;
    view.innerHTML = `<div class="inv-acts">${back('account/billing', 'Billing')}<button class="btn btn--quiet btn--small" type="button" data-print>Print or save as PDF</button></div>
      <div class="inv-well"><article class="inv" aria-labelledby="inv-title">
        <div class="inv__top"><p class="inv__mark">${h(v.seller.name)}</p>
          <div class="inv__meta"><h1 id="inv-title" class="visually-hidden">Invoice ${h(v.number)}</h1><strong>Invoice ${h(v.number)}</strong><span>Issued ${h(dayOf(v.issued + 'T12:00:00'))}</span>${v.stay.code ? `<span>Confirmation ${h(v.stay.code)}</span>` : ''}</div></div>
        <div class="inv__parties"><div><h2>From</h2><p>${h(seller)}</p></div><div><h2>Bill to</h2><p>${h(v.bill_to.join('\n'))}</p></div></div>
        <div><h2 class="visually-hidden">The stay</h2><p><strong>${h(v.stay.name)}</strong>, ${h(long(v.stay.arrival))} to ${h(long(v.stay.departure))}, ${v.stay.nights} night${v.stay.nights === 1 ? '' : 's'}, ${v.stay.guests} guest${v.stay.guests === 1 ? '' : 's'}${v.status === 'cancelled' ? `. Cancelled ${h(dayOf(v.cancelled_at + 'T12:00:00'))}` : ''}.</p></div>
        <table><thead><tr><th>Item</th><th>Amount</th></tr></thead><tbody>
          ${v.nights.map((n) => `<tr><td>Night of ${h(n.label)}</td><td>${cents(n.cents)}</td></tr>`).join('')}
          <tr><td>Cleaning</td><td>${cents(v.cleaning_cents)}</td></tr>
          <tr><td>Lodging and sales tax, ${h(v.tax_percent)}%</td><td>${cents(v.taxes_cents)}</td></tr>
          <tr class="inv__total"><td>Total</td><td>${cents(v.total_cents)}</td></tr>
          ${pays}
          <tr class="inv__total"><td>${v.status === 'cancelled' ? 'Kept after cancelling' : 'Balance due'}</td><td>${cents(v.status === 'cancelled' ? kept : v.balance_cents)}</td></tr>
        </tbody></table>
        <p class="inv__foot">No booking fee. Payments by card through Stripe.</p>
      </article></div>`;
    $('[data-print]', view).addEventListener('click', () => window.print());
    shown(`Invoice ${v.number}`);
  }

  // ---------- your details ----------
  async function profile() {
    loading();
    try { me = await api('me'); } catch (e) { failed(e, profile); return; }
    const q = new URLSearchParams(location.search);
    let top = '';
    if (q.get('connected') === 'google') top = notice('Google is connected. You can sign in with it now.');
    if (q.get('error') === 'google-taken') top = notice('That Google account is already used by another account here.', true);
    if (q.get('error') === 'verify-first') top = notice('Confirm your email first, then connect Google.', true);
    view.innerHTML = `${top}<div class="p-head"><h1>Your details</h1><p class="p-lead">How Felipe reaches you, and how you sign in.</p></div>
      <section class="section" aria-labelledby="d-title"><h2 id="d-title">You</h2>
        <form class="p-form" data-details novalidate>
          <div class="form__pair">
            <div class="field"><label for="p-first">First name</label><input id="p-first" name="first_name" autocomplete="given-name" value="${h(me.first_name)}" required></div>
            <div class="field"><label for="p-last">Last name</label><input id="p-last" name="last_name" autocomplete="family-name" value="${h(me.last_name)}" required></div>
          </div>
          <div class="field"><label for="p-phone">Phone</label><input id="p-phone" name="phone" type="tel" autocomplete="tel" inputmode="tel" value="${h(me.phone)}" placeholder="303 555 0142"></div>
          <div class="field"><label for="p-email">Email</label><input id="p-email" name="email" type="email" autocomplete="email" value="${h(me.email)}"><p class="form__help">Changing it sends a code to the new address.</p></div>
          <div class="row"><button class="btn" type="submit">Save</button><p class="form__help" aria-live="polite" data-help></p></div>
        </form></section>
      <section class="section" aria-labelledby="w-title"><h2 id="w-title">Ways to sign in</h2>
        <ul class="ways">
          ${me.google || me.google_ready ? `<li><span>Google ${me.google ? stateTag('booked').replace('Confirmed', 'Connected') : ''}</span>
            ${me.google ? '<button class="btn btn--quiet btn--small" type="button" data-unlink>Disconnect</button>' : '<a class="btn btn--quiet btn--small" href="auth/google/start?connect=1&next=account%2Fprofile">Connect</a>'}</li>` : ''}
          <li><span>Password ${me.password ? stateTag('booked').replace('Confirmed', 'Set') : ''}</span><button class="btn btn--quiet btn--small" type="button" data-pw-open aria-expanded="false" aria-controls="pw-form">${me.password ? 'Change' : 'Set a password'}</button></li>
        </ul>
        <form class="p-form" id="pw-form" data-pw hidden novalidate>
          ${me.password ? '<div class="field"><label for="p-cur">Current password</label><input id="p-cur" name="current_password" type="password" autocomplete="current-password"></div>' : ''}
          <div class="field"><label for="p-new">New password</label><input id="p-new" name="password" type="password" autocomplete="new-password" minlength="10"><p class="form__help">At least 10 characters. Other devices are signed out.</p></div>
          <div class="row"><button class="btn" type="submit">Save password</button><p class="form__help" aria-live="polite" data-help></p></div>
        </form>
        <p class="form__help" aria-live="polite" data-ways-help></p></section>
      <section class="section" id="emails" aria-labelledby="e-title"><h2 id="e-title">Other emails</h2>
        <p class="muted small">Booked with a different email? Add it here and confirm it, and those stays join your account.</p>
        ${me.emails.length ? `<ul class="ways">${me.emails.map((e) => `<li><span>${h(e)}</span><button class="btn btn--quiet btn--small" type="button" data-drop="${h(e)}">Remove</button></li>`).join('')}</ul>` : ''}
        <form class="p-form" data-add novalidate>
          <div class="field"><label for="p-add">Email you booked with</label><input id="p-add" name="email" type="email" autocomplete="off" placeholder="you@example.com"></div>
          <div class="field" data-add-code hidden><label for="p-code">Code from that email</label><input id="p-code" class="code-input" name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7"></div>
          <div class="row"><button class="btn" type="submit" data-add-go>Send a code</button><p class="form__help" aria-live="polite" data-help></p></div>
        </form></section>
      <section class="section" aria-labelledby="o-title"><h2 id="o-title">Signed in elsewhere?</h2>
        <div class="row"><button class="btn btn--quiet" type="button" data-everywhere>Sign out everywhere</button></div></section>
      <section class="section" aria-labelledby="x-title"><h2 id="x-title">Delete my account</h2>
        <p class="muted small">This erases your name, email, phone and sign-in. Records of your stays and payments stay, without your account, because tax rules require them. It can’t be undone.</p>
        <form class="p-form" data-delete novalidate>
          <div class="field"><label for="p-del">Type delete to confirm</label><input id="p-del" name="confirm" autocomplete="off"></div>
          <div class="row"><button class="btn btn--stop" type="submit">Delete my account</button><p class="form__help" aria-live="polite" data-help></p></div>
        </form></section>`;
    saveForm($('[data-details]', view), () => { if (!me.verified) render(); });
    const pwForm = $('[data-pw]', view), pwOpen = $('[data-pw-open]', view);
    pwOpen.addEventListener('click', () => { pwForm.hidden = !pwForm.hidden; pwOpen.setAttribute('aria-expanded', String(!pwForm.hidden)); if (!pwForm.hidden) $('input', pwForm).focus(); });
    saveForm(pwForm, () => { pwForm.reset(); });
    const unlink = $('[data-unlink]', view);
    if (unlink) unlink.addEventListener('click', async () => {
      const help = $('[data-ways-help]', view);
      try { me = await api('me/providers/google', { method: 'DELETE' }); profile(); } catch (e) { help.textContent = e.message; help.classList.add('is-error'); }
    });
    $$('[data-drop]', view).forEach((b) => b.addEventListener('click', async () => { await api(`me/emails/${encodeURIComponent(b.dataset.drop)}`, { method: 'DELETE' }); profile(); }));
    const add = $('[data-add]', view);
    add.addEventListener('submit', async (e) => {
      e.preventDefault();
      const help = $('[data-help]', add), btn = $('[data-add-go]', add), codeBox = $('[data-add-code]', add);
      help.classList.remove('is-error'); btn.disabled = true;
      try {
        if (codeBox.hidden) {
          await api('me/emails', { method: 'POST', body: { email: $('#p-add').value } });
          codeBox.hidden = false; btn.textContent = 'Confirm'; help.textContent = 'We sent a 6-digit code to that address.'; $('#p-code').focus();
        } else {
          const r = await api('me/emails/verify', { method: 'POST', body: { code: $('#p-code').value } });
          help.textContent = r.linked ? `Added. ${r.linked} stay${r.linked === 1 ? '' : 's'} joined your account.` : 'Added.';
          setTimeout(profile, 1600);
        }
      } catch (err) { help.textContent = err.message; help.classList.add('is-error'); }
      btn.disabled = false;
    });
    $('[data-everywhere]', view).addEventListener('click', async () => { await api('auth/signout-everywhere', { method: 'POST' }); location.replace('signin'); });
    const del = $('[data-delete]', view);
    del.addEventListener('submit', async (e) => {
      e.preventDefault();
      const help = $('[data-help]', del);
      try { await api('me', { method: 'DELETE', body: { confirm: $('#p-del').value } }); location.replace('./'); } catch (err) { help.textContent = err.message; help.classList.add('is-error'); }
    });
    shown('Your details');
    if (location.hash === '#emails') $('#emails').scrollIntoView();
  }

  // ---------- confirm your email first ----------
  function verifyGate() {
    view.innerHTML = `<section class="panel glass" aria-labelledby="v-title">
        <h1 id="v-title">Confirm your email</h1>
        <p class="p-lead">We sent a 6-digit code to ${h(me.email)}. Type it here, or use the button in that email.</p>
        <form class="p-form" data-code novalidate>
          <div class="field"><label for="v-code">Code</label><input id="v-code" class="code-input" inputmode="numeric" autocomplete="one-time-code" maxlength="7" aria-describedby="v-code-err"><p class="field__err" id="v-code-err"></p></div>
          <div class="row"><button class="btn" type="submit">Confirm</button><button class="linkish" type="button" data-resend>Send a new code</button></div>
          <p class="form__help" aria-live="polite" data-help></p>
        </form>
        <details class="how"><summary>Wrong email?</summary>
          <form class="p-form" data-new-email novalidate><div class="field"><label for="v-email">Your email</label><input id="v-email" name="email" type="email" value="${h(me.email)}"></div>
          <div class="row"><button class="btn btn--quiet" type="submit">Use this email</button><p class="form__help" aria-live="polite" data-help></p></div></form>
        </details>
      </section>`;
    const form = $('[data-code]', view), help = $('[data-help]', form), box = $('#v-code');
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      help.classList.remove('is-error');
      if (box.value.replace(/\D/g, '').length !== 6) { box.setAttribute('aria-invalid', 'true'); $('#v-code-err').textContent = 'The code is 6 digits.'; box.focus(); return; }
      try { me = await api('auth/verify', { method: 'POST', body: { code: box.value } }); afterVerify(); } catch (err) { box.setAttribute('aria-invalid', 'true'); $('#v-code-err').textContent = err.message; box.focus(); }
    });
    $('[data-resend]', view).addEventListener('click', async () => {
      try { await api('auth/resend', { method: 'POST' }); help.textContent = 'A new code is on its way.'; } catch (err) { help.textContent = err.message; help.classList.add('is-error'); }
    });
    saveForm($('[data-new-email]', view), () => verifyGate());
    shown('Confirm your email');
  }

  function afterVerify() {
    const then = new URLSearchParams(location.search).get('then');
    const safe = then && then.startsWith('account') && !then.includes('//') ? then : 'account';
    if (safe.includes('?')) location.replace(ROOT + safe); else go(safe, true);  // a claim or link in it runs on a fresh load
  }

  // ---------- the page ----------
  const ROUTES = [
    [/^account$/, () => stays(), 'stays'],
    [/^account\/billing$/, () => billing(), 'billing'],
    [/^account\/profile$/, () => profile(), 'profile'],
    [/^account\/stays\/([\w-]+)$/, (m) => stay(m[1]), 'stays'],
    [/^account\/stays\/([\w-]+)\/change$/, (m) => change(m[1]), 'stays'],
    [/^account\/stays\/([\w-]+)\/cancel$/, (m) => cancel(m[1]), 'stays'],
    [/^account\/invoices\/([\w-]+)$/, (m) => invoice(m[1]), 'billing'],
  ];

  function render() {
    if (!me.verified) { verifyGate(); return; }
    const path = here();
    for (const [re, fn, tab] of ROUTES) {
      const m = path.match(re);
      if (m) {
        $$('[data-route]').forEach((a) => { if (a.dataset.route === tab) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
        fn(m);
        return;
      }
    }
    view.innerHTML = '<div class="p-head"><h1>We couldn’t find that page.</h1></div><a class="btn btn--quiet" href="account">Your stays</a>';
    shown('Not found');
  }

  // links inside the portal move without reloading the page
  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[href]');
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || a.target) return;
    const url = new URL(a.href, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith(ROOT + 'account')) return;
    e.preventDefault();
    const who = $('[data-who]');
    if (who) who.open = false;
    history.pushState({}, '', url.pathname + url.search + url.hash);
    window.scrollTo(0, 0);
    render();
  });
  window.addEventListener('popstate', render);
  $('[data-signout]').addEventListener('click', async () => { try { await api('auth/signout', { method: 'POST' }); } catch { /* signed out anyway */ } location.replace('./'); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { const who = $('[data-who]'); if (who && who.open) { who.open = false; $('summary', who).focus(); } } });

  async function boot() {
    const q = new URLSearchParams(location.search);
    try {
      if (q.get('verify')) {
        try { me = await api('auth/verify', { method: 'POST', body: { link: q.get('verify') } }); } catch (e) { me = null; view.innerHTML = notice(e.message, true); }
        history.replaceState({}, '', ROOT + here());
      }
      if (!me) me = await api('me');
    } catch (e) { failed(e, boot); return; }
    if (!me.signed_in) { toSignin(); return; }
    const who = $('[data-who]');
    who.hidden = false;
    $('[data-initial]').textContent = (me.first_name || me.email || '?').trim().charAt(0).toUpperCase();
    $('[data-who-name]').textContent = me.email;
    if (me.verified && q.get('add')) {
      try { const r = await api('me/emails/verify', { method: 'POST', body: { link: q.get('add') } }); me = r; } catch { /* the profile shows the state */ }
      history.replaceState({}, '', ROOT + 'account/profile#emails');
    }
    if (me.verified && q.get('claim')) {
      try {
        const r = await api('stays/claim', { method: 'POST', body: { token: q.get('claim') } });
        if (r.ok) { history.replaceState({}, '', ROOT + `account/stays/${r.id}`); }
        else { history.replaceState({}, '', ROOT + 'account/profile#emails'); render(); $('#p-add').value = ''; $('[data-add] [data-help]').textContent = `That stay was booked with ${r.needs_email}. Add that email here to bring it in.`; return; }
      } catch { history.replaceState({}, '', ROOT + 'account'); }
    }
    if (me.verified && q.get('then')) { afterVerify(); return; }
    render();
  }
  boot();
})();
