// The strip of nights: one priced bar per night, picked by tap. Shared by the home page (booking)
// and the guest portal (changing a stay, where the guest's own nights are marked as theirs).
window.SPStrip = (() => {
  const parse = (iso) => { const [y, m, d] = iso.split('-').map(Number); return new Date(y, m - 1, d); };
  const long = (s) => parse(s).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
  const iso = (dt) => `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
  const addDays = (s, n) => { const d = parse(s); d.setDate(d.getDate() + n); return iso(d); };
  const money = (cents) => {
    const w = '$' + Math.floor(cents / 100).toLocaleString('en-US'), c = cents % 100;
    return c ? `${w}.${String(c).padStart(2, '0')}` : w;
  };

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
    // the guest's own nights are always theirs to keep
    ds.forEach((d) => { if (d.mine) d.open = true; });
    return ds;
  }

  // Draw the bars. `note` is the legend item that says the minimum stay; `extend` marks nights a stay can't start on.
  function draw(strip, ds, { note } = {}) {
    const prices = ds.filter((d) => d.open).map((d) => d.price);
    const mins = new Set(ds.filter((d) => d.start).map((d) => d.min_stay || 1));
    const same = mins.size === 1 ? [...mins][0] : 0;
    const marked = !same && [...mins].some((m) => m > 1);
    if (note) {
      const example = Math.max(...mins, 0);
      note.hidden = !(same > 1 || marked);
      note.innerHTML = same > 1 ? `${same}-night minimum` : marked ? `<b>${example}+</b> minimum nights from that day` : '';
    }
    const lo = Math.min(...prices, Infinity), hi = Math.max(...prices, 0);
    const frag = document.createDocumentFragment();
    ds.forEach((d, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'night' + (d.mine ? ' is-mine' : '');
      b.dataset.date = d.date;
      const dt = parse(d.date);
      const pct = hi > lo ? 30 + ((d.price - lo) / (hi - lo)) * 70 : 70;
      b.style.setProperty('--h', `${Math.round(pct)}%`);
      b.style.setProperty('--i', Math.min(i, 40));
      const first = i === 0 || dt.getDate() === 1;
      const price = d.open ? money(d.price).replace('.00', '') : '';
      // when some nights carry a minimum, every night keeps the row so the bars stay level
      const min = marked ? `<i class="night__min">${d.start && d.min_stay > 1 ? `${d.min_stay}+` : ''}</i>` : '';
      b.innerHTML = `${first ? `<span class="night__month" aria-hidden="true">${dt.toLocaleDateString(undefined, { month: 'long' })}</span>` : ''}<span class="night__col"><span class="night__price" aria-hidden="true" data-price="${price}">${price}</span><span class="night__bar"></span></span><span class="night__day" aria-hidden="true">${dt.toLocaleDateString(undefined, { weekday: 'narrow' })}<b>${dt.getDate()}</b>${min}</span>`;
      const say = d.mine ? `one of your nights now, ${money(d.price)}`
        : !d.open ? (d.available ? 'not available, the gap is shorter than the minimum stay' : 'taken')
          : `${money(d.price)} a night${d.start && d.min_stay > 1 ? `, stays from this night are ${d.min_stay} nights or more` : ''}`;
      b.setAttribute('aria-label', `${long(d.date)}, ${say}`);
      if (!d.open) b.setAttribute('aria-disabled', 'true');
      frag.append(b);
    });
    strip.replaceChildren(frag);
  }

  // Show the picked stay: nights in, and the morning out.
  function mark(strip, { inDay, outDay, need = 1 }) {
    strip.querySelectorAll('.night').forEach((b) => {
      const dt = b.dataset.date;
      const inRange = inDay && (outDay ? dt >= inDay && dt < outDay : dt >= inDay && dt < addDays(inDay, need));
      const isOut = !!outDay && dt === outDay;
      b.classList.toggle('is-in', !!inRange);
      b.classList.toggle('is-out', isOut);
      b.setAttribute('aria-pressed', inRange ? 'true' : 'false');
      const tag = b.querySelector('.night__price');
      tag.textContent = isOut ? 'Out' : tag.dataset.price;
    });
  }

  return { stays, draw, mark, parse, iso, addDays, long };
})();
