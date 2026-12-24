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

  // Rozete tıklanınca açılan küçük ayrıntı penceresi (model, süre, token); akışta maliyet yazmaz.
  const popover = document.createElement('div');
  popover.className = 'mind-popover';
  popover.setAttribute('popover', '');
  popover.setAttribute('role', 'dialog');
  popover.setAttribute('aria-label', 'AI çağrısı ayrıntısı');
  card.appendChild(popover);
  let popoverOwner = null;

  function showCallDetail(button, call, roleLabel) {
    if (popoverOwner === button && popover.matches(':popover-open')) {
      popover.hidePopover();
      return;
    }
    const lines = [
      [roleLabel, clock(call.at)],
      ['Model', call.model || '—'],
      ['Süre', call.durationMs ? `${(call.durationMs / 1000).toFixed(1)} sn` : '—'],
      ['Girdi / çıktı token', `${kilo(call.inputTokens)} / ${kilo(call.outputTokens)}`],
    ];
    if (call.error) lines.push(['Hata', call.error]);
    if (call.stripped) lines.push(['İçerik', 'saklama süresi doldu']);
    popover.replaceChildren(...lines.map(([key, value]) => {
      const row = document.createElement('div');
      const term = document.createElement('span');
      term.textContent = key;
      const detail = document.createElement('strong');
      detail.textContent = value;
      row.append(term, detail);
      return row;
    }));
    popoverOwner = button;
    popover.showPopover();
    const anchor = button.getBoundingClientRect();
    const box = popover.getBoundingClientRect();
    const top = anchor.top - box.height - 8;
    popover.style.top = `${top > 8 ? top : anchor.bottom + 8}px`;
    popover.style.left = `${Math.min(Math.max(8, anchor.left), window.innerWidth - box.width - 8)}px`;
  }
  card.addEventListener('scroll', () => popover.matches(':popover-open') && popover.hidePopover(), true);

  // Uzun metin 2 satırda kısalır; metne tıklamak (ya da Enter) tamamını açar, "devamı" satırı yok.
  function clampedText(text, className) {
    const body = document.createElement('p');
    body.className = className;
    const clean = String(text || '');
    body.textContent = className.includes('mind-data')
      ? clean.replace(/\s+/g, ' ').trim()  // JSON/araç verisi tek satırda okunur
      : clean.replace(/\n{2,}/g, '\n').trim();
    requestAnimationFrame(() => {
      if (body.scrollHeight <= body.clientHeight + 2) return;
      body.classList.add('is-clamped');
      body.tabIndex = 0;
      body.setAttribute('role', 'button');
      body.setAttribute('aria-expanded', 'false');
      body.title = 'Tamamını göstermek için tıklayın';
      const toggle = () => body.setAttribute('aria-expanded', String(body.classList.toggle('is-open')));
      body.addEventListener('click', toggle);
      body.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); toggle(); }
      });
    });
    return body;
  }

  function step(item, who, at, call) {
    const row = document.createElement('li');
    row.className = 'mind-step';
    row.dataset.role = item.role;
    if (call?.error) row.dataset.error = 'true';
    const label = item.role === 'user' ? who : (ROLE_LABELS[item.role] || item.role);
    const role = document.createElement(call ? 'button' : 'span');
    role.className = 'mind-role';
    role.textContent = label;
    if (call) {
      role.type = 'button';
      role.setAttribute('aria-haspopup', 'dialog');
      role.title = 'Model, süre ve token';
      role.addEventListener('click', () => showCallDetail(role, call, label));
    }
    row.appendChild(role);
    if (item.role === 'user') row.style.setProperty('--role-color', toneFor(who));
    const content = document.createElement('div');
    content.className = 'mind-content';
    if (item.name) {
      const name = document.createElement('code');
      name.className = 'mind-tool';
      name.textContent = item.name;
      content.appendChild(name);
    }
    const isData = item.role === 'tool_call' || item.role === 'tool_result' || item.role === 'check';
    content.appendChild(clampedText(item.text || '', isData ? 'mind-text mind-data' : 'mind-text'));
    row.appendChild(content);
    if (at) {  // mesajın gönderildiği saat, satırın sonunda
      const when = document.createElement('time');
      when.className = 'mind-step-time';
      when.textContent = clock(at);
      row.appendChild(when);
    }
    return row;
  }

  // En yeni üstte; yeni turlar geldiğinde okunan yer kaymasın diye kaydırma korunur.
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
      if (!(turn.kind === 'chat' && turn.question)) {  // arka plan işi: adı başlıkta
        const head = document.createElement('div');
        head.className = 'mind-turn-head';
        head.textContent = turn.who;
        section.appendChild(head);
      }
      const list = document.createElement('ol');
      list.className = 'mind-steps';
      let previous = '';
      let fresh = false;
      const groups = [];
      for (const call of turn.calls) {
        fresh = fresh || (!firstLoad.thinking && !seen.thinking.has(call.id));
        seen.thinking.add(call.id);
        const rows = [];
        for (const item of call.steps) {
          const key = `${item.role}|${item.name || ''}|${item.text}`;
          if (key === previous) continue;  // aynı kullanıcı mesajı her çağrıda tekrar gönderilir
          previous = key;
          const timed = item.role === 'user' || item.role === 'ai_text';
          rows.push(step(item, turn.who, timed ? call.at : null, call));
        }
        groups.push(rows.reverse());
      }
      // Kronoloji daima ters: en yeni çağrı üstte, çağrı içinde en yeni adım üstte.
      for (const group of groups.reverse()) list.append(...group);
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
      const list = document.createElement('ol');
      list.className = 'mind-steps';
      if (turn.answer) list.appendChild(step({role: 'ai_text', text: turn.answer}, turn.who, turn.answerAt));  // yeni üstte
      list.appendChild(step({role: 'user', text: turn.question}, turn.who, turn.questionAt || turn.at));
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
