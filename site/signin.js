// Sign in, make an account, forgot and reset a password. One card, four modes, each with its own address.
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const params = new URLSearchParams(location.search);
  const safeNext = (raw) => {
    const v = (raw || '').replace(/^\/+/, '');
    return v.startsWith('account') && !v.includes('//') && !v.includes('\\') ? v : 'account';
  };
  const next = safeNext(params.get('next'));
  const mode = params.get('reset') ? 'reset' : params.has('new') ? 'new' : params.has('forgot') ? 'forgot' : 'signin';
  const ERRORS = {
    'google-cancelled': 'Google sign-in was cancelled. Try again, or use your email.',
    'google-expired': 'That Google sign-in took too long. Try again.',
    'google-failed': 'Google sign-in didn’t go through. Try again, or use your email.',
  };

  const api = async (path, body) => {
    const r = await fetch('api/' + path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
    let data = {};
    try { data = await r.json(); } catch { /* empty */ }
    if (!r.ok) { const e = new Error(data.detail || 'That didn’t go through. Try again in a minute.'); e.status = r.status; throw e; }
    return data;
  };

  function fieldError(el, msg) {
    const err = document.getElementById(el.id + '-err');
    el.setAttribute('aria-invalid', msg ? 'true' : 'false');
    if (err) err.textContent = msg || '';
  }
  $$('input').forEach((el) => el.addEventListener('input', () => { if (el.getAttribute('aria-invalid') === 'true') fieldError(el, ''); }));
  const help = $('[data-help]'), go = $('[data-go]'), alertBox = $('[data-alert]');
  const say = (text, bad = false) => { help.textContent = text; help.classList.toggle('is-error', bad); };
  const alarm = (text) => { alertBox.textContent = text; alertBox.hidden = !text; };

  // ---------- the four modes ----------
  const MODES = {
    signin: { title: 'Sign in to see your stays', lead: 'Your bookings, payments and invoices, and changing or cancelling a stay.', go: 'Sign in', google: 'Continue with Google' },
    new: { title: 'Make an account', lead: 'Keep your stays in one place, and change or cancel them yourself.', go: 'Make my account', google: 'Sign up with Google' },
    forgot: { title: 'Reset your password', lead: 'We’ll email you a link to choose a new one.', go: 'Email me a link', google: '' },
    reset: { title: 'Choose a new password', lead: 'Then you’re signed in on this device. Other devices are signed out.', go: 'Save and sign in', google: '' },
  };
  const m = MODES[mode];
  $('[data-title]').textContent = m.title;
  $('[data-lead]').textContent = m.lead;
  go.textContent = m.go;
  document.title = `${m.title}, South Pearl`;
  $$('[data-new]').forEach((el) => { el.hidden = mode !== 'new'; });
  $('[data-email-field]').hidden = mode === 'reset';
  $('[data-pw-field]').hidden = mode === 'forgot';
  $('[data-pw-hint]').hidden = !(mode === 'new' || mode === 'reset');
  $('[data-pw-label]').textContent = mode === 'reset' ? 'New password' : 'Password';
  $('#s-pw').autocomplete = mode === 'signin' ? 'current-password' : 'new-password';
  const links = $('[data-links]');
  if (mode === 'new') links.innerHTML = '<a href="signin">Have an account? Sign in</a>';
  if (mode === 'forgot' || mode === 'reset') links.innerHTML = '<a href="signin">Back to sign in</a>';
  if (next !== 'account') $$('a[href^="signin"]', links).forEach((a) => { a.href += (a.href.includes('?') ? '&' : '?') + 'next=' + encodeURIComponent(next); });
  if (ERRORS[params.get('error')]) alarm(ERRORS[params.get('error')]);

  // ---------- Google, once Felipe has set it up ----------
  (async () => {
    try {
      const me = await api('me');
      if (me.signed_in && mode !== 'reset') { location.replace(next); return; }
      if (me.google_ready && m.google) {
        $('[data-google]').hidden = false;
        $('[data-google-label]').textContent = m.google;
        $('[data-google-go]').href = `auth/google/start?next=${encodeURIComponent(next)}`;
      }
    } catch { /* the form still works */ }
  })();

  // ---------- show the password ----------
  $('[data-show-pw]').addEventListener('click', (e) => {
    const pw = $('#s-pw'), on = pw.type === 'password';
    pw.type = on ? 'text' : 'password';
    e.currentTarget.setAttribute('aria-pressed', on ? 'true' : 'false');
    e.currentTarget.setAttribute('aria-label', on ? 'Hide password' : 'Show password');
  });

  function check() {
    const need = [];
    const email = $('#s-email'), pw = $('#s-pw');
    if (mode === 'new') {
      if (!$('#s-first').value.trim()) need.push([$('#s-first'), 'Add your first name.']);
      if (!$('#s-last').value.trim()) need.push([$('#s-last'), 'Add your last name.']);
      const ph = $('#s-phone').value.replace(/\D/g, '');
      if (ph && ph.length < 10) need.push([$('#s-phone'), 'That number looks short. Include the area code.']);
    }
    if (mode !== 'reset' && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.value.trim())) need.push([email, email.value.trim() ? 'Check your email address.' : 'Add your email.']);
    if (mode !== 'forgot') {
      if (!pw.value) need.push([pw, 'Add your password.']);
      else if ((mode === 'new' || mode === 'reset') && pw.value.length < 10) need.push([pw, 'Use at least 10 characters.']);
    }
    $$('input').forEach((el) => fieldError(el, ''));
    need.forEach(([el, msg]) => fieldError(el, msg));
    if (need.length) need[0][0].focus();
    return !need.length;
  }

  $('[data-form]').addEventListener('submit', async (e) => {
    e.preventDefault();
    alarm('');
    say('');
    if (!check()) return;
    go.disabled = true;
    go.setAttribute('aria-busy', 'true');
    const f = Object.fromEntries(new FormData(e.currentTarget));
    try {
      if (mode === 'signin') {
        await api('auth/signin', { email: f.email, password: f.password });
        location.replace(next);
      } else if (mode === 'new') {
        await api('auth/signup', { email: f.email, password: f.password, first_name: f.first_name, last_name: f.last_name, phone: f.phone, company: f.company });
        location.replace(next === 'account' ? 'account' : `account?then=${encodeURIComponent(next)}`);
      } else if (mode === 'forgot') {
        await api('auth/forgot', { email: f.email });
        say('If there’s an account with that email, a link is on its way. It works for 30 minutes.');
      } else {
        await api('auth/reset', { link: params.get('reset'), password: f.password });
        location.replace('account');
      }
    } catch (err) {
      if (err.status === 401) { fieldError($('#s-pw'), err.message); $('#s-pw').focus(); }
      else if (/email/i.test(err.message) && mode !== 'reset') { fieldError($('#s-email'), err.message); $('#s-email').focus(); }
      else if (/phone|number/i.test(err.message)) { fieldError($('#s-phone'), err.message); $('#s-phone').focus(); }
      else if (/password|characters/i.test(err.message)) { fieldError($('#s-pw'), err.message); $('#s-pw').focus(); }
      else say(err.message, true);
    }
    go.disabled = false;
    go.removeAttribute('aria-busy');
  });
})();
