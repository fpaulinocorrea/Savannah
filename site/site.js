// South Pearl: the nights strip, the booking sheet, the tours and the message form.
// Prices and open nights come live from Hospitable through Savannah (api/...).
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const STRIP_DAYS = 120;
  const ICON_OK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const ICON_OPEN = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="2.2"/></svg>';

  const state = { home: 'craftsman', cal: {}, info: null, inDay: null, outDay: null };

  // ---------- helpers ----------
  const api = async (path, body) => {
    const r = await fetch('api/' + path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
    let data = {};
    try { data = await r.json(); } catch { /* empty */ }
    if (!r.ok) throw new Error(data.detail || 'That did not go through. Try again in a minute.');
    return data;
  };
  const parse = (iso) => { const [y, m, d] = iso.split('-').map(Number); return new Date(y, m - 1, d); };
  const iso = (dt) => `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
  const addDays = (s, n) => { const d = parse(s); d.setDate(d.getDate() + n); return iso(d); };
  const nightsBetween = (a, b) => Math.round((parse(b) - parse(a)) / 864e5);
  const short = (s) => parse(s).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  const long = (s) => parse(s).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
  const money = (cents, html = true) => {
    const whole = Math.floor(cents / 100), c = cents % 100;
    const w = '$' + whole.toLocaleString('en-US');
    if (!c) return w;
    return html ? `${w}<span class="c">.${String(c).padStart(2, '0')}</span>` : `${w}.${String(c).padStart(2, '0')}`;
  };
  const days = () => state.cal[state.home] || [];
  const byDate = () => Object.fromEntries(days().map((d) => [d.date, d]));

  // ---------- the two homes ----------
  function fillRows() {
    for (const home of ['craftsman', 'cottage']) {
      const ds = state.cal[home];
      const stateEl = $(`[data-state="${home}"]`), fromEl = $(`[data-from="${home}"]`);
      if (!ds || !ds.length) { stateEl.textContent = ''; fromEl.textContent = ''; continue; }
      const tonight = ds[0];
      stateEl.classList.toggle('is-taken', !tonight.available);
      stateEl.innerHTML = tonight.available ? `${ICON_OK}Open tonight` : `${ICON_OPEN}Booked tonight`;
      const open = ds.slice(0, 60).filter((d) => d.available && d.price > 0).map((d) => d.price);
      fromEl.innerHTML = open.length ? `from ${money(Math.min(...open))}` : 'Full for now';
    }
  }

  // ---------- the strip of nights ----------
  function drawStrip() {
    const strip = $('[data-strip]');
    const ds = days().slice(0, STRIP_DAYS);
    if (!ds.length) return;
    const prices = ds.filter((d) => d.available && d.price > 0).map((d) => d.price);
    const lo = Math.min(...prices, Infinity), hi = Math.max(...prices, 0);
    const frag = document.createDocumentFragment();
    ds.forEach((d, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'night';
      b.dataset.date = d.date;
      const dt = parse(d.date);
      const pct = hi > lo ? 34 + ((d.price - lo) / (hi - lo)) * 66 : 70;
      b.style.setProperty('--h', `${Math.round(pct)}%`);
      b.style.setProperty('--i', Math.min(i, 40));
      const first = i === 0 || dt.getDate() === 1;
      b.innerHTML = `${first ? `<span class="night__month" aria-hidden="true">${dt.toLocaleDateString(undefined, { month: 'long' })}</span>` : ''}<span class="night__bar"></span><span class="night__day" aria-hidden="true">${dt.toLocaleDateString(undefined, { weekday: 'narrow' })}<b>${dt.getDate()}</b></span>`;
      b.setAttribute('aria-label', `${long(d.date)}, ${d.available ? money(d.price, false) : 'taken'}`);
      if (!d.available) b.setAttribute('aria-disabled', 'true');
      b.title = d.available ? `${long(d.date)}  ${money(d.price, false)}` : `${long(d.date)}  taken`;
      frag.append(b);
    });
    strip.replaceChildren(frag);
    // start the strip a few nights before the first open one, so a booked week doesn't hide the rest
    const firstOpen = ds.findIndex((d) => d.available);
    strip.scrollLeft = firstOpen > 3 ? strip.children[firstOpen - 2].offsetLeft - 8 : 0;
    paint();
  }

  function hint(text, warn = false) {
    const h = $('#nights-hint');
    h.textContent = text;
    h.classList.toggle('is-warn', warn);
  }

  function pick(date) {
    const map = byDate();
    const d = map[date];
    if (!state.inDay || state.outDay || date <= state.inDay) {
      // a new check-in
      if (!d || !d.available) { hint('That night is taken. Pick another.', true); return; }
      if (d.no_checkin) { hint('Check-in isn’t possible that day. Pick another.', true); return; }
      state.inDay = date; state.outDay = null;
      hint(d.min_stay > 1 ? `Now the morning you leave. Stays from ${short(date)} are ${d.min_stay} nights or more.` : 'Now tap the morning you leave.');
    } else {
      // the check-out morning: every night before it must be free
      for (let n = state.inDay; n < date; n = addDays(n, 1)) {
        if (!map[n] || !map[n].available) { hint(`${long(n)} is taken, so the stay can’t run past it.`, true); return; }
      }
      const need = map[state.inDay].min_stay || 1;
      if (nightsBetween(state.inDay, date) < need) { hint(`Stays from ${short(state.inDay)} are ${need} nights or more.`, true); return; }
      if (d && d.no_checkout) { hint('Check-out isn’t possible that day. Pick another.', true); return; }
      state.outDay = date;
      hint('Nights picked. Tap another night to start over.');
    }
    paint();
  }

  function stayCents() {
    if (!state.inDay || !state.outDay) return 0;
    const map = byDate();
    let t = 0;
    for (let n = state.inDay; n < state.outDay; n = addDays(n, 1)) t += map[n].price;
    return t;
  }

  function paint() {
    $$('.night').forEach((b) => {
      const dt = b.dataset.date;
      const inRange = state.inDay && (state.outDay ? dt >= state.inDay && dt < state.outDay : dt === state.inDay);
      b.classList.toggle('is-in', !!inRange);
      b.classList.toggle('is-out', !!state.outDay && dt === state.outDay);
      b.setAttribute('aria-pressed', inRange ? 'true' : 'false');
    });
    const sum = $('[data-sum]'), go = $('[data-open-book]'), foot = $('[data-foot]'), dockSum = $('[data-dock-sum]');
    const name = state.info ? state.info.homes[state.home].name : '';
    if (state.inDay && state.outDay) {
      const n = nightsBetween(state.inDay, state.outDay);
      const text = `<strong>${short(state.inDay)} to ${short(state.outDay)}</strong>, ${n} night${n > 1 ? 's' : ''}, ${money(stayCents())} before cleaning and tax`;
      sum.innerHTML = text;
      dockSum.innerHTML = `<strong>${name}</strong>, ${short(state.inDay)} to ${short(state.outDay)}`;
      go.disabled = false;
      foot.classList.add('is-set');
    } else {
      sum.textContent = state.inDay ? `Arriving ${long(state.inDay)}.` : 'No dates yet.';
      dockSum.innerHTML = name ? `<strong>${name}</strong>, pick your nights` : 'Pick your nights';
      go.disabled = true;
      foot.classList.remove('is-set');
    }
  }

  // ---------- loading ----------
  async function load() {
    const live = $('[data-live]');
    try {
      const [info, a, b] = await Promise.all([api('homes'), api('calendar/craftsman'), api('calendar/cottage')]);
      state.info = info;
      state.cal.craftsman = a.days;
      state.cal.cottage = b.days;
      $$('[data-brand]').forEach((el) => { el.textContent = info.brand; });
      live.textContent = 'Live calendar';
      live.classList.add('is-live');
      fillRows();
      drawStrip();
      if (info.booking === 'request') {
        $('[data-b-pay]').textContent = 'Send booking request';
        $('[data-b-fine]').textContent = 'Nothing is charged now. Felipe confirms your nights by text.';
      }
    } catch (e) {
      live.textContent = 'Calendar unavailable';
      hint('The calendar didn’t load. Send Felipe a message below and he’ll book you in.', true);
    }
  }

  // ---------- the booking sheet ----------
  const sheet = $('[data-book]');
  let quote = null;

  async function openSheet() {
    if (!state.inDay || !state.outDay) { toPlan(); return; }
    const home = state.info.homes[state.home];
    $('[data-b-home]').textContent = home.name;
    const n = nightsBetween(state.inDay, state.outDay);
    $('[data-b-dates]').textContent = `${long(state.inDay)} to ${long(state.outDay)}, ${n} night${n > 1 ? 's' : ''}`;
    const sel = $('[data-b-guests]');
    const prev = Number(sel.value) || 2;
    sel.replaceChildren(...Array.from({ length: home.sleeps }, (_, i) => new Option(`${i + 1} guest${i ? 's' : ''}`, i + 1)));
    sel.value = String(Math.min(prev, home.sleeps));
    $('[data-b-help]').textContent = '';
    sheet.showModal();
    await refreshQuote();
  }

  async function refreshQuote() {
    const body = $('[data-bill] tbody'), pay = $('[data-b-pay]');
    pay.disabled = true;
    body.innerHTML = '<tr><td>Pricing your stay</td><td></td></tr>';
    try {
      quote = await api('quote', { home: state.home, arrival: state.inDay, departure: state.outDay, guests: Number($('[data-b-guests]').value) });
      body.innerHTML = `
        <tr><td>${quote.nights} night${quote.nights > 1 ? 's' : ''}</td><td>${money(quote.stay_cents)}</td></tr>
        <tr><td>Cleaning</td><td>${money(quote.cleaning_cents)}</td></tr>
        <tr><td>Lodging and sales tax, ${quote.tax_percent}%</td><td>${money(quote.taxes_cents)}</td></tr>
        <tr class="total"><td>Total</td><td>${money(quote.total_cents)}</td></tr>`;
      pay.disabled = false;
      if (state.info.booking === 'pay') pay.textContent = `Pay ${money(quote.total_cents, false)}`;
    } catch (e) {
      body.innerHTML = '';
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="2"></td>';
      tr.firstChild.textContent = e.message;
      body.append(tr);
    }
  }

  function check(form) {
    let bad = null;
    $$('input[required], textarea[required]', form).forEach((el) => {
      const ok = el.value.trim().length > (el.type === 'tel' ? 6 : 0);
      el.setAttribute('aria-invalid', ok ? 'false' : 'true');
      if (!ok && !bad) bad = el;
    });
    if (bad) bad.focus();
    return !bad;
  }

  $('[data-b-guests]').addEventListener('change', refreshQuote);
  $('[data-b-form]').addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = e.currentTarget, help = $('[data-b-help]'), pay = $('[data-b-pay]');
    help.classList.remove('is-error');
    if (!check(form)) { help.textContent = 'Add your name and phone number.'; help.classList.add('is-error'); return; }
    const f = new FormData(form);
    pay.setAttribute('aria-busy', 'true');
    pay.disabled = true;
    help.textContent = state.info.booking === 'pay' ? 'Opening the secure payment page' : 'Sending';
    try {
      const r = await api('book', {
        home: state.home, arrival: state.inDay, departure: state.outDay, guests: Number($('[data-b-guests]').value),
        first_name: f.get('first_name'), last_name: f.get('last_name'), phone: f.get('phone'), note: f.get('note'), company: f.get('company'),
      });
      window.location.href = r.pay_url || r.link;
    } catch (err) {
      help.textContent = err.message;
      help.classList.add('is-error');
      pay.removeAttribute('aria-busy');
      pay.disabled = false;
    }
  });

  // ---------- the message form ----------
  $('[data-ask]').addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = e.currentTarget, help = $('[data-help]', form), btn = $('button[type="submit"]', form);
    help.classList.remove('is-error');
    if (!check(form)) { help.textContent = 'Add your name, phone and message.'; help.classList.add('is-error'); return; }
    const f = Object.fromEntries(new FormData(form));
    if (state.inDay && state.outDay) Object.assign(f, { home: state.home, arrival: state.inDay, departure: state.outDay });
    btn.setAttribute('aria-busy', 'true');
    btn.disabled = true;
    help.textContent = 'Sending';
    try {
      const r = await api('message', f);
      form.reset();
      help.innerHTML = 'Sent to Felipe. His reply shows on <a></a>, so keep the link.';
      const a = $('a', help);
      a.href = r.link;
      a.textContent = 'your conversation page';
    } catch (err) {
      help.textContent = err.message;
      help.classList.add('is-error');
    }
    btn.removeAttribute('aria-busy');
    btn.disabled = false;
  });

  // ---------- tours: a list beside one pane ----------
  $$('[data-tour]').forEach((list) => {
    const tabs = $$('[role="tab"]', list);
    const choose = (tab, focus) => {
      tabs.forEach((t) => {
        const on = t === tab;
        t.setAttribute('aria-selected', on ? 'true' : 'false');
        t.tabIndex = on ? 0 : -1;
        const panel = document.getElementById(t.getAttribute('aria-controls'));
        panel.classList.toggle('is-on', on);
        panel.hidden = !on;
      });
      if (focus) tab.focus();
    };
    tabs.forEach((t, i) => {
      t.addEventListener('click', () => choose(t));
      t.addEventListener('keydown', (e) => {
        const k = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
        if (k) { e.preventDefault(); choose(tabs[(i + k + tabs.length) % tabs.length], true); }
        if (e.key === 'Home') { e.preventDefault(); choose(tabs[0], true); }
        if (e.key === 'End') { e.preventDefault(); choose(tabs[tabs.length - 1], true); }
      });
    });
    choose(tabs[0]);
  });

  // ---------- wiring ----------
  function toPlan(e) {
    if (e) e.preventDefault();
    $('#plan').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'center' });
    setTimeout(() => $('[data-strip]').focus({ preventScroll: true }), 400);
  }
  $$('[data-to-plan]').forEach((a) => a.addEventListener('click', toPlan));
  $('[data-plan]').addEventListener('submit', (e) => { e.preventDefault(); openSheet(); });
  $('[data-dock-go]').addEventListener('click', () => (state.inDay && state.outDay ? openSheet() : toPlan()));
  $('[data-strip]').addEventListener('click', (e) => { const b = e.target.closest('.night'); if (b) pick(b.dataset.date); });
  $$('input[name="home"]').forEach((r) => r.addEventListener('change', () => {
    state.home = r.value; state.inDay = state.outDay = null;
    hint('Tap the night you arrive, then the morning you leave.');
    drawStrip();
  }));
  $$('input, textarea').forEach((el) => el.addEventListener('input', () => el.removeAttribute('aria-invalid')));

  // the dock shows once the planner is off screen; the nav darkens past the photograph
  const dock = $('[data-dock]'), nav = $('[data-nav]');
  dock.hidden = false;
  dock.classList.add('is-away');
  let planSeen = true, footSeen = false;
  const sync = () => dock.classList.toggle('is-away', planSeen || footSeen || window.scrollY < 200);
  new IntersectionObserver(([e]) => { planSeen = e.isIntersecting; sync(); }, { threshold: 0.15 }).observe($('#plan'));
  new IntersectionObserver(([e]) => { footSeen = e.isIntersecting; sync(); }, { threshold: 0.2 }).observe($('#ask'));
  new IntersectionObserver(([e]) => nav.classList.toggle('is-down', !e.isIntersecting), { rootMargin: '-40% 0px 0px 0px' }).observe($('.hero'));

  load();
})();
