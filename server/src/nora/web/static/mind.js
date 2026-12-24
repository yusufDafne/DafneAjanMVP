// "Nora'nın zihni" canlı bakış: Düşünme (Nora ↔ AI iç diyaloğu), Konuşmalar (kullanıcının gördüğü), Ayrıntılar
// (sistem hareketleri). Yalnızca admin; veri /api/v1/admin/mind uç noktasından, maskeli gelir.
(function () {
  if (typeof IS_ADMIN === 'undefined' || !IS_ADMIN) return;
  const card = document.querySelector('#mindCard');
  if (!card) return;
  const POLL_MS = 5000;
  const THINKING_WINDOW_S = 25;
  const ROLE_LABELS = {
    user: 'Kullanıcı', control: 'Nora → AI', check: 'Doğrulayıcı', thought: 'AI düşüncesi',
    tool_call: 'Araç', tool_result: 'Araç sonucu', ai_text: 'Nora', model: 'Nora',
  };
  // Kişi/cihaz başına sabit ton: aynı anda konuşan farklı kişiler ayırt edilsin (rol renkleriyle çakışmaz).
  const WHO_TONES = ['#9cc8ee', '#f0a3b5', '#b7d97a', '#f5b07a', '#e59ad8', '#e8e28c'];
  const toneFor = (who) => {
    let hash = 0;
    for (const char of String(who || '')) hash = (hash * 31 + char.codePointAt(0)) >>> 0;
    return WHO_TONES[hash % WHO_TONES.length];
  };
  const seen = {thinking: new Set(), conversations: new Set()};
  const firstLoad = {thinking: true, conversations: true};
  let view = 'thinking';
  let live = true;
  let timer = null;
  let lastAt = null;

  const tabs = [...card.querySelectorAll('[role="tab"]')];
  const pulse = card.querySelector('#mindPulse');
  const pulseText = card.querySelector('#mindPulseText');
  const liveToggle = card.querySelector('#mindLiveToggle');

  const clock = (ts) => {
    const date = new Date(ts * 1000);
    const today = new Date().toDateString() === date.toDateString();
    return today ? date.toLocaleTimeString('tr-TR') : date.toLocaleString('tr-TR', {dateStyle: 'short', timeStyle: 'short'});
  };
  const kilo = (n) => (n == null ? '—' : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n));

  function clampedText(text, className) {
    const wrap = document.createElement('div');
    wrap.className = 'mind-text-wrap';
    const body = document.createElement('p');
    body.className = className;
    body.textContent = String(text || '').replace(/\n{2,}/g, '\n').trim();  // boş satırlar kısaltmayı bozuyordu
    wrap.appendChild(body);
    requestAnimationFrame(() => {
      if (body.scrollHeight <= body.clientHeight + 2) return;
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'mind-more';
      more.textContent = 'devamı';
      more.setAttribute('aria-expanded', 'false');
      more.addEventListener('click', () => {
        const open = body.classList.toggle('is-open');
        more.textContent = open ? 'kısalt' : 'devamı';
        more.setAttribute('aria-expanded', String(open));
      });
      wrap.appendChild(more);
    });
    return wrap;
  }

  function step(item, who) {
    const row = document.createElement('li');
    row.className = 'mind-step';
    row.dataset.role = item.role;
    const role = document.createElement('span');
    role.className = 'mind-role';
    role.textContent = item.role === 'user' ? who : (ROLE_LABELS[item.role] || item.role);
    if (item.role === 'user') row.style.setProperty('--role-color', toneFor(who));
    row.appendChild(role);
    if (item.name) {
      const name = document.createElement('code');
      name.className = 'mind-tool';
      name.textContent = item.name;
      row.appendChild(name);
    }
    const isData = item.role === 'tool_call' || item.role === 'tool_result' || item.role === 'check';
    row.appendChild(clampedText(item.text || '', isData ? 'mind-text mind-data' : 'mind-text'));
    return row;
  }

  function turnHead(who, meta, at) {
    const head = document.createElement('div');
    head.className = 'mind-turn-head';
    const name = document.createElement('strong');
    name.textContent = who || '';  // sohbet turunda kimlik kullanıcı satırında yazar
    const info = document.createElement('span');
    info.className = 'mind-run-meta';
    info.textContent = meta;
    const when = document.createElement('time');
    when.textContent = clock(at);
    head.append(name, info, when);
    return head;
  }

  // En yeni tur üstte; yeni turlar geldiğinde okunan yer kaymasın diye kaydırma korunur.
  function replaceKeepingScroll(target, fragment) {
    const atTop = target.scrollTop < 8;
    const before = target.scrollHeight;
    target.replaceChildren(fragment);
    if (!atTop) target.scrollTop += target.scrollHeight - before;
  }

  function renderThinking(data) {
    const target = card.querySelector('#mindThinking');
    if (!data.turns.length) {
      target.textContent = 'Son kayıtlarda Nora ile AI arasında bir diyalog yok. Bir sohbet başladığında burada akar.';
      return;
    }
    const fragment = document.createDocumentFragment();
    for (const turn of data.turns) {
      const section = document.createElement('section');
      section.className = 'mind-turn';
      const tokens = turn.calls.reduce((sum, call) => sum + (call.inputTokens || 0), 0);
      section.appendChild(turnHead(turn.kind === 'chat' && turn.question ? '' : turn.who,
        `${turn.calls.length} AI çağrısı · ${kilo(tokens)} girdi token`, turn.at));
      const list = document.createElement('ol');
      list.className = 'mind-steps';
      let previous = '';
      let fresh = false;
      for (const call of turn.calls) {
        const marker = document.createElement('li');
        marker.className = 'mind-call';
        marker.dataset.status = call.status;
        const seconds = call.durationMs ? ` · ${(call.durationMs / 1000).toFixed(1)} sn` : '';
        marker.textContent = `${call.model}${call.inputTokens ? ` · ${kilo(call.inputTokens)} girdi` : ''}${seconds}`
          + (call.error ? ` · ${call.error}` : '') + (call.stripped ? ' · içerik saklama süresi doldu' : '');
        fresh = fresh || (!firstLoad.thinking && !seen.thinking.has(call.id));
        seen.thinking.add(call.id);
        list.appendChild(marker);
        for (const item of call.steps) {
          const key = `${item.role}|${item.name || ''}|${item.text}`;
          if (key === previous) continue;  // aynı kullanıcı mesajı her çağrıda tekrar gönderilir
          previous = key;
          list.appendChild(step(item, turn.who));
        }
      }
      if (fresh) section.classList.add('is-new');
      section.appendChild(list);
      fragment.appendChild(section);
    }
    replaceKeepingScroll(target, fragment);
    firstLoad.thinking = false;
  }

  function renderConversations(data) {
    const target = card.querySelector('#mindConversations');
    if (!data.turns.length) {
      target.textContent = 'Henüz kayıtlı konuşma yok.';
      return;
    }
    const fragment = document.createDocumentFragment();
    for (const turn of data.turns) {
      const section = document.createElement('section');
      section.className = 'mind-turn';
      section.appendChild(turnHead('', turn.answer ? '' : 'cevap bekleniyor', turn.at));
      const list = document.createElement('ol');
      list.className = 'mind-steps';
      list.appendChild(step({role: 'user', text: turn.question}, turn.who));
      if (turn.answer) list.appendChild(step({role: 'ai_text', text: turn.answer}, turn.who));
      section.appendChild(list);
      if (!firstLoad.conversations && !seen.conversations.has(turn.id)) section.classList.add('is-new');
      seen.conversations.add(turn.id);
      fragment.appendChild(section);
    }
    replaceKeepingScroll(target, fragment);
    firstLoad.conversations = false;
  }

  function updatePulse() {
    const now = Date.now() / 1000;
    const thinking = lastAt && now - lastAt < THINKING_WINDOW_S;
    pulse.dataset.state = !live ? 'paused' : thinking ? 'thinking' : 'idle';
    pulseText.textContent = !live
      ? 'Akış durduruldu'
      : thinking
        ? 'Düşünüyor…'
        : lastAt ? `Boşta · son düşünce ${clock(lastAt)}` : 'Boşta';
  }

  async function load() {
    if (view === 'details') {
      if (typeof refreshOperationActivity === 'function') refreshOperationActivity();
      if (typeof refreshSessionActivity === 'function') refreshSessionActivity();
      return;
    }
    try {
      const data = await adminRequest(`/api/v1/admin/mind?view=${view}`);
      if (view === 'thinking') {
        lastAt = data.lastAt;
        renderThinking(data);
      } else {
        renderConversations(data);
      }
    } catch (error) {
      const target = card.querySelector(view === 'thinking' ? '#mindThinking' : '#mindConversations');
      target.textContent = `Akış alınamadı: ${error.message}`;
    }
    updatePulse();
  }

  function schedule() {
    clearTimeout(timer);
    if (!live || document.hidden) return;
    timer = setTimeout(async () => { await load(); schedule(); }, POLL_MS);
  }

  function select(next, focus = false) {
    view = next;
    for (const tab of tabs) {
      const active = tab.dataset.view === next;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      card.querySelector(`#${tab.getAttribute('aria-controls')}`).hidden = !active;
      if (active && focus) tab.focus();
    }
    load().then(schedule);
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => select(tab.dataset.view));
    tab.addEventListener('keydown', (event) => {
      const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
      if (!step) return;
      event.preventDefault();
      select(tabs[(index + step + tabs.length) % tabs.length].dataset.view, true);
    });
  });
  liveToggle.addEventListener('click', () => {
    live = !live;
    liveToggle.setAttribute('aria-pressed', String(live));
    liveToggle.textContent = live ? 'Canlı' : 'Durdu';
    updatePulse();
    if (live) load().then(schedule); else clearTimeout(timer);
  });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) load().then(schedule); });
  select('thinking');
})();
