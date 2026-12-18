// South Pearl: the nights strip, the booking sheet, the tours, reviews, photos and the message form.
// Prices and open nights come live from Hospitable through Savannah (api/...).
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const STRIP_DAYS = 120;
  const PHOTOS = { craftsman: 18, cottage: 14 };
  const COVER = { craftsman: 5, cottage: 2 }; // the photo each Airbnb listing leads with
  const NAMES = { craftsman: 'The Craftsman House', cottage: 'The Cottage' };
  const ICON_OK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const ICON_OPEN = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="2.2"/></svg>';
  const ICON_STAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.9L12 16.9l-5.2 2.8 1-5.9-4.3-4.1 5.9-.8z" fill="currentColor"/></svg>';
  const coarse = matchMedia('(pointer: coarse)').matches;
  const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

  const state = { home: 'craftsman', cal: {}, info: null, inDay: null, outDay: null, quote: null };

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
  const span = (a, b) => (parse(a).getMonth() === parse(b).getMonth() ? `${short(a)} to ${parse(b).getDate()}` : `${short(a)} to ${short(b)}`);
  const money = (cents, html = true) => {
    const whole = Math.floor(cents / 100), c = cents % 100;
    const w = '$' + whole.toLocaleString('en-US');
    if (!c) return w;
    return html ? `${w}<span class="c">.${String(c).padStart(2, '0')}</span>` : `${w}.${String(c).padStart(2, '0')}`;
  };
  const days = () => state.cal[state.home] || [];
  const byDate = () => Object.fromEntries(days().map((d) => [d.date, d]));

  // ---------- minimum stays ----------
  // Hospitable gives each day its own minimum stay and check-in/out closures. A free night only
  // counts as open when some real stay could include it: a 1-night gap under a 2-night minimum can't be booked.
  function stays(ds) {
    const free = ds.map((d) => d.available && d.price > 0);
    const canLeave = (k) => k >= ds.length || !ds[k].no_checkout;
    ds.forEach((d) => { d.start = false; d.open = false; });
    for (let i = 0; i < ds.length; i++) {
      if (!free[i] || ds[i].no_checkin) continue;
      let end = i; // the run of free nights from i
      while (end + 1 < ds.length && free[end + 1]) end++;
      const need = Math.max(1, ds[i].min_stay || 1);
      let lastOut = -1; // the latest check-out morning that makes a valid stay from i
      for (let k = i + need; k <= end + 1; k++) if (canLeave(k)) lastOut = k;
      if (lastOut < 0) continue;
      ds[i].start = true;
      for (let j = i; j < lastOut; j++) ds[j].open = true;
    }
    return ds;
  }

  // ---------- the two homes ----------
  function fillRows() {
    for (const home of ['craftsman', 'cottage']) {
      const ds = state.cal[home];
      const stateEl = $(`[data-state="${home}"]`), fromEl = $(`[data-from="${home}"]`);
      if (!ds || !ds.length) { stateEl.textContent = ''; fromEl.textContent = ''; continue; }
      const tonight = ds[0];
      stateEl.classList.toggle('is-taken', !tonight.start);
      stateEl.innerHTML = tonight.start ? `${ICON_OK}Open tonight` : `${ICON_OPEN}Booked tonight`;
      const open = ds.slice(0, 60).filter((d) => d.open).map((d) => d.price);
      fromEl.innerHTML = open.length ? `from ${money(Math.min(...open))}<span class="c"> a night</span>` : 'Full for now';
    }
  }

  // ---------- the strip of nights ----------
  function drawStrip() {
    const strip = $('[data-strip]');
    const ds = days().slice(0, STRIP_DAYS);
    if (!ds.length) return;
    const prices = ds.filter((d) => d.open).map((d) => d.price);
    // one minimum for every night: say it once in the legend; otherwise mark each night that has one
    const mins = new Set(ds.filter((d) => d.start).map((d) => d.min_stay || 1));
    const same = mins.size === 1 ? [...mins][0] : 0;
    const note = $('[data-min-note]');
    const marked = !same && [...mins].some((m) => m > 1);
    const example = Math.max(...mins, 0);
    note.hidden = !(same > 1 || marked);
    note.innerHTML = same > 1 ? `${same}-night minimum` : marked ? `<b>${example}+</b> minimum nights from that day` : '';
    const lo = Math.min(...prices, Infinity), hi = Math.max(...prices, 0);
    const frag = document.createDocumentFragment();
    ds.forEach((d, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'night';
      b.dataset.date = d.date;
      const dt = parse(d.date);
      const pct = hi > lo ? 30 + ((d.price - lo) / (hi - lo)) * 70 : 70;
      b.style.setProperty('--h', `${Math.round(pct)}%`);
      b.style.setProperty('--i', Math.min(i, 40));
      const first = i === 0 || dt.getDate() === 1;
      const price = d.open ? money(d.price, false).replace('.00', '') : '';
      // when some nights carry a minimum, every night keeps the row so the bars stay level
      const min = marked ? `<i class="night__min">${d.start && d.min_stay > 1 ? `${d.min_stay}+` : ''}</i>` : '';
      b.innerHTML = `${first ? `<span class="night__month" aria-hidden="true">${dt.toLocaleDateString(undefined, { month: 'long' })}</span>` : ''}<span class="night__col"><span class="night__price" aria-hidden="true" data-price="${price}">${price}</span><span class="night__bar"></span></span><span class="night__day" aria-hidden="true">${dt.toLocaleDateString(undefined, { weekday: 'narrow' })}<b>${dt.getDate()}</b>${min}</span>`;
      const say = !d.open ? (d.available ? 'not available, the gap is shorter than the minimum stay' : 'taken')
        : `${money(d.price, false)} a night${d.start && d.min_stay > 1 ? `, stays from this night are ${d.min_stay} nights or more` : ''}`;
      b.setAttribute('aria-label', `${long(d.date)}, ${say}`);
      if (!d.open) b.setAttribute('aria-disabled', 'true');
      frag.append(b);
    });
    strip.replaceChildren(frag);
    // start a couple of nights before the first open one, so a booked week doesn't hide the rest
    const firstOpen = ds.findIndex((d) => d.start);
    strip.scrollLeft = firstOpen > 3 ? strip.children[firstOpen - 2].offsetLeft - 8 : 0;
    paint();
  }

  function hint(text, warn = false) {
    const h = $('#nights-hint');
    h.textContent = text;
    h.classList.toggle('is-warn', warn);
  }
  const startHint = () => hint(`${coarse ? 'Tap' : 'Pick'} the night you arrive, then the morning you leave.`);

  function pick(date) {
    const map = byDate();
    const d = map[date];
    if (!state.inDay || state.outDay || date <= state.inDay) {
      // a new check-in
      if (!d || !d.open) { hint(d && d.available ? `That gap is shorter than the minimum stay. Pick another night.` : 'That night is taken. Pick another.', true); return; }
      if (d.no_checkin) { hint('Check-in isn’t possible that day. Pick another.', true); return; }
      if (!d.start) { hint(`A stay can’t start ${short(date)}: stays from that night are ${d.min_stay} nights or more and the nights after it are taken. Try an earlier night.`, true); return; }
      state.inDay = date; state.outDay = null; state.quote = null;
      hint(d.min_stay > 1 ? `Now the morning you leave. Stays from ${short(date)} are ${d.min_stay} nights or more.` : `Arriving ${long(date)}. Now the morning you leave.`);
    } else {
      // the check-out morning: every night before it must be free
      for (let n = state.inDay; n < date; n = addDays(n, 1)) {
        if (!map[n] || !map[n].available) { hint(`${long(n)} is taken, so the stay can’t run past it.`, true); return; }
      }
      const need = map[state.inDay].min_stay || 1;
      if (nightsBetween(state.inDay, date) < need) { hint(`Stays from ${short(state.inDay)} are ${need} nights or more.`, true); return; }
      if (d && d.no_checkout) { hint('Check-out isn’t possible that day. Pick another.', true); return; }
      state.outDay = date;
      hint(`Leaving ${long(date)}. Pick another night to start over.`);
    }
    paint();
    priceStay();
  }

  function stayCents() {
    if (!state.inDay || !state.outDay) return 0;
    const map = byDate();
    let t = 0;
    for (let n = state.inDay; n < state.outDay; n = addDays(n, 1)) t += map[n].price;
    return t;
  }

  // the full price, cleaning and tax included, as soon as the nights are picked
  let quoteSeq = 0;
  async function priceStay() {
    state.quote = null;
    if (!state.inDay || !state.outDay) return;
    const seq = ++quoteSeq;
    try {
      const q = await api('quote', { home: state.home, arrival: state.inDay, departure: state.outDay, guests: 1 });
      if (seq === quoteSeq) { state.quote = q; paint(); }
    } catch (e) {
      if (seq === quoteSeq) hint(e.message, true);
    }
  }

  function paint() {
    const need = state.inDay ? Math.max(1, (byDate()[state.inDay] || {}).min_stay || 1) : 1;
    $$('.night').forEach((b) => {
      const dt = b.dataset.date;
      const inRange = state.inDay && (state.outDay ? dt >= state.inDay && dt < state.outDay : dt >= state.inDay && dt < addDays(state.inDay, need));
      const isOut = !!state.outDay && dt === state.outDay;
      b.classList.toggle('is-in', !!inRange);
      b.classList.toggle('is-out', isOut);
      b.setAttribute('aria-pressed', inRange ? 'true' : 'false');
      const tag = $('.night__price', b);
      tag.textContent = isOut ? 'Out' : tag.dataset.price;
    });
    const sum = $('[data-sum]'), go = $('[data-open-book]'), foot = $('[data-foot]'), dockSum = $('[data-dock-sum]');
    const name = NAMES[state.home];
    if (state.inDay && state.outDay) {
      const n = nightsBetween(state.inDay, state.outDay);
      const total = state.quote ? `${money(state.quote.total_cents)} total with cleaning and tax` : `${money(stayCents())} for the nights`;
      sum.innerHTML = `<strong>${span(state.inDay, state.outDay)}, ${n} night${n > 1 ? 's' : ''}</strong><br>${total}`;
      dockSum.innerHTML = `<strong>${name}</strong>, ${span(state.inDay, state.outDay)}${state.quote ? `, ${money(state.quote.total_cents)}` : ''}`;
      go.disabled = false;
      foot.classList.add('is-set');
    } else {
      sum.textContent = state.inDay ? `Arriving ${long(state.inDay)}.` : 'No dates yet.';
      dockSum.innerHTML = `<strong>${name}</strong>, pick your nights`;
      go.disabled = true;
      foot.classList.remove('is-set');
    }
  }

  // ---------- loading ----------
  async function load() {
    const live = $('[data-live]');
    startHint();
    try {
      const [info, a, b] = await Promise.all([api('homes'), api('calendar/craftsman'), api('calendar/cottage')]);
      state.info = info;
      state.cal.craftsman = stays(a.days);
      state.cal.cottage = stays(b.days);
      $$('[data-brand]').forEach((el) => { el.textContent = info.brand; });
      live.textContent = 'Live calendar';
      live.classList.add('is-live');
      fillRows();
      drawStrip();
      if (info.booking === 'request') {
        $('[data-b-pay]').textContent = 'Send booking request';
        $('[data-b-next]').innerHTML = '<li>Nothing is charged now.</li><li>Felipe texts you to confirm your nights, usually within the hour.</li><li>He sends the check-in details before you arrive.</li><li>Free cancellation until 5 days before check-in.</li>';
      }
    } catch (e) {
      live.textContent = 'Calendar unavailable';
      hint('The calendar didn’t load. Send Felipe a message below and he’ll book you in.', true);
    }
  }

  // 5 → 5.0, 4.81 → 4.81, 4.8 → 4.8, the way Airbnb writes a rating
  const stars = (n) => n.toFixed(2).replace(/0$/, '');

  async function loadReviews() {
    let r;
    try { r = await api('reviews'); } catch { return; }
    if (!r) return;
    // the ribbon under the nav: Airbnb from Hospitable, Vrbo as typed in Savannah's Settings
    const NAME_LONG = { craftsman: 'The Craftsman House', cottage: 'The Cottage' };
    for (const h of ['craftsman', 'cottage']) {
      const a = r[h], v = r.vrbo && r.vrbo[h];
      const air = $(`[data-listed="${h} airbnb"]`), vr = $(`[data-listed="${h} vrbo"]`);
      if (a && air) {
        air.querySelector('b').textContent = `★ ${stars(a.average)}`;
        air.setAttribute('aria-label', `${NAME_LONG[h]} on Airbnb, rated ${stars(a.average)} out of 5 from ${a.count} reviews`);
      }
      if (v && v.count && vr) {
        const score = String(Math.round(v.rating * 10) / 10);
        vr.querySelector('b').textContent = `${score}/10`;
        vr.setAttribute('aria-label', `${NAME_LONG[h]} on Vrbo, rated ${score} out of 10 from ${v.count} reviews`);
      }
    }
    if (!r.craftsman && !r.cottage) return;  // Hospitable unreachable: keep the reviews section hidden
    const tally = $('[data-tally]'), list = $('[data-quotes]');
    tally.replaceChildren();
    list.replaceChildren();
    for (const h of ['craftsman', 'cottage']) {
      const x = r[h];
      if (!x) continue;
      const avg = stars(x.average);
      const row = document.createElement('div');
      row.innerHTML = `<dt></dt><dd>${avg}<span>${x.count} reviews</span></dd>`;
      row.firstChild.textContent = NAMES[h];
      tally.append(row);
      const rating = $(`[data-rating="${h}"]`);
      rating.className = 'home-row__rating';
      rating.innerHTML = `${ICON_STAR}${avg} (${x.count})`;
      rating.setAttribute('aria-label', `rated ${avg} out of 5 from ${x.count} reviews`);
    }
    // the newest short five-star words, set large
    const quotes = [];
    for (let i = 0; i < 2; i++) for (const h of ['craftsman', 'cottage']) if (r[h] && r[h].quotes[i]) quotes.push({ ...r[h].quotes[i], home: NAMES[h] });
    for (const q of quotes.slice(0, 1)) {
      const li = document.createElement('li');
      const bq = document.createElement('blockquote');
      bq.textContent = q.text;
      const who = document.createElement('p');
      const when = q.when ? parse(q.when + '-15').toLocaleDateString(undefined, { month: 'long', year: 'numeric' }) : '';
      who.textContent = `${q.name}, ${q.home}${when ? `, ${when}` : ''}`;
      li.append(bq, who);
      list.append(li);
    }
    $('[data-reviews]').hidden = false;
  }

  // ---------- photos ----------
  const gallery = $('[data-gallery-sheet]');
  $$('[data-gallery]').forEach((btn) => btn.addEventListener('click', () => {
    const home = btn.dataset.gallery, n = PHOTOS[home];
    $('[data-gallery-title]').textContent = NAMES[home];
    const order = [COVER[home], ...Array.from({ length: n }, (_, i) => i).filter((i) => i !== COVER[home])];
    $('[data-gallery-grid]').replaceChildren(...order.map((k, i) => {
      const img = new Image();
      const f = `photos/gallery/${home}-${String(k).padStart(2, '0')}`;
      img.src = `${f}-600.jpg`;
      img.srcset = `${f}-600.jpg 600w, ${f}-1440.jpg 1440w`;
      img.sizes = i === 0 ? '(min-width: 60rem) 1150px, 100vw' : '(min-width: 60rem) 575px, 100vw';
      img.alt = `${NAMES[home]}, photo ${i + 1} of ${n}`;
      img.loading = i < 3 ? 'eager' : 'lazy';
      img.width = 1440; img.height = 960;
      return img;
    }));
    gallery.showModal();
    gallery.scrollTop = 0;
  }));
  gallery.addEventListener('click', (e) => { if (e.target === gallery) gallery.close(); });

  // ---------- form checks, one message per field ----------
  function fieldError(el, msg) {
    const err = document.getElementById(el.id + '-err');
    el.setAttribute('aria-invalid', msg ? 'true' : 'false');
    if (err) err.textContent = msg || '';
  }
  const EMPTY = { first_name: 'Add your first name.', last_name: 'Add your last name.', phone: 'Add a phone number Felipe can text.', email: 'Add your email so we can tell you when Felipe replies.', text: 'Write your message.' };
  function check(form) {
    let bad = null;
    $$('input[required], textarea[required]', form).forEach((el) => {
      const v = el.value.trim();
      let msg = '';
      if (!v) msg = EMPTY[el.name] || 'Fill this in.';
      else if (el.type === 'tel' && v.replace(/\D/g, '').length < 10) msg = 'That number looks short. Include the area code.';
      else if (el.type === 'email' && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v)) msg = 'Check your email address.';
      fieldError(el, msg);
      if (msg && !bad) bad = el;
    });
    if (bad) bad.focus();
    return !bad;
  }
  $$('input, textarea').forEach((el) => el.addEventListener('input', () => { if (el.getAttribute('aria-invalid') === 'true') fieldError(el, ''); }));
  const serverError = (err, phoneEl, help) => {
    if (/phone/i.test(err.message)) { fieldError(phoneEl, err.message); phoneEl.focus(); help.textContent = ''; }
    else { help.textContent = err.message; help.classList.add('is-error'); }
  };

  // ---------- the booking sheet ----------
  const sheet = $('[data-book]');

  async function openSheet() {
    if (!state.inDay || !state.outDay) { toPlan(); return; }
    const home = state.info.homes[state.home];
    $('[data-b-home]').textContent = home.name;
    $('[data-b-photo]').src = `photos/gallery/${state.home}-${String(COVER[state.home]).padStart(2, '0')}-600.jpg`;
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
      const quote = await api('quote', { home: state.home, arrival: state.inDay, departure: state.outDay, guests: Number($('[data-b-guests]').value) });
      const avg = Math.round(quote.stay_cents / quote.nights);
      body.innerHTML = `
        <tr><td>${quote.nights} night${quote.nights > 1 ? 's' : ''}, about ${money(avg, false)} each</td><td>${money(quote.stay_cents)}</td></tr>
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

  $('[data-b-guests]').addEventListener('change', refreshQuote);
  sheet.addEventListener('click', (e) => { if (e.target === sheet) sheet.close(); });
  $('[data-b-form]').addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = e.currentTarget, help = $('[data-b-help]'), pay = $('[data-b-pay]');
    help.classList.remove('is-error');
    help.textContent = '';
    if (!check(form)) return;
    const f = new FormData(form);
    pay.setAttribute('aria-busy', 'true');
    pay.disabled = true;
    help.textContent = state.info.booking === 'pay' ? 'Opening the secure payment page' : 'Sending your request';
    try {
      const r = await api('book', {
        home: state.home, arrival: state.inDay, departure: state.outDay, guests: Number($('[data-b-guests]').value),
        first_name: f.get('first_name'), last_name: f.get('last_name'), phone: f.get('phone'), email: f.get('email'), note: f.get('note'), company: f.get('company'),
      });
      window.location.href = r.pay_url || r.link;
    } catch (err) {
      if (/email/i.test(err.message)) { fieldError($('#b-email'), err.message); $('#b-email').focus(); help.textContent = ''; }
      else serverError(err, $('#b-phone'), help);
      pay.removeAttribute('aria-busy');
      pay.disabled = false;
    }
  });

  // ---------- the message form ----------
  $('[data-ask]').addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = e.currentTarget, help = $('[data-help]', form), btn = $('button[type="submit"]', form);
    help.classList.remove('is-error');
    help.textContent = '';
    if (!check(form)) return;
    const f = Object.fromEntries(new FormData(form));
    if (state.inDay && state.outDay) Object.assign(f, { home: state.home, arrival: state.inDay, departure: state.outDay });
    btn.setAttribute('aria-busy', 'true');
    btn.disabled = true;
    help.textContent = 'Sending';
    try {
      const r = await api('message', f);
      form.reset();
      $('[data-ask-fields]').hidden = true;
      const sent = $('[data-sent]');
      $('[data-sent-link]').href = r.link || '#';
      sent.hidden = false;
      sent.focus();
    } catch (err) {
      if (/email/i.test(err.message)) { fieldError($('#a-email'), err.message); $('#a-email').focus(); help.textContent = ''; }
      else serverError(err, $('#a-phone'), help);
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
    $('#plan').scrollIntoView({ behavior: calm() ? 'auto' : 'smooth', block: 'center' });
    setTimeout(() => $('[data-strip]').focus({ preventScroll: true }), 400);
  }
  $$('[data-to-plan]').forEach((a) => a.addEventListener('click', toPlan));
  $('[data-plan]').addEventListener('submit', (e) => { e.preventDefault(); openSheet(); });
  $('[data-dock-go]').addEventListener('click', () => (state.inDay && state.outDay ? openSheet() : toPlan()));
  $('[data-strip]').addEventListener('click', (e) => { const b = e.target.closest('.night'); if (b) pick(b.dataset.date); });
  $$('[data-scroll]').forEach((b) => b.addEventListener('click', () => {
    const strip = $('[data-strip]');
    strip.scrollBy({ left: Number(b.dataset.scroll) * strip.clientWidth * 0.8, behavior: calm() ? 'auto' : 'smooth' });
  }));
  $$('input[name="home"]').forEach((r) => r.addEventListener('change', () => {
    state.home = r.value; state.inDay = state.outDay = null; state.quote = null;
    startHint();
    drawStrip();
  }));

  // the dock shows once the planner is off screen; the nav darkens past the photograph
  const dock = $('[data-dock]'), nav = $('[data-nav]');
  dock.hidden = false;
  dock.classList.add('is-away');
  let planSeen = true, askSeen = false;
  const sync = () => dock.classList.toggle('is-away', planSeen || askSeen || window.scrollY < 200);
  new IntersectionObserver(([e]) => { planSeen = e.isIntersecting; sync(); }, { threshold: 0.15 }).observe($('#plan'));
  new IntersectionObserver(([e]) => { askSeen = e.isIntersecting; sync(); }, { threshold: 0.2 }).observe($('#ask'));
  new IntersectionObserver(([e]) => nav.classList.toggle('is-down', !e.isIntersecting), { rootMargin: '-40% 0px 0px 0px' }).observe($('.hero'));

  load();
  loadReviews();
})();
