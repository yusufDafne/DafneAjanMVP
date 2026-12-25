const IS_ADMIN = document.body.dataset.admin === 'true';
const chatToggle = document.querySelector('#chatToggle');
chatToggle.addEventListener('click', () => {
  const open = document.body.classList.toggle('chat-open');
  chatToggle.setAttribute('aria-expanded', String(open));
  chatToggle.textContent = open ? 'Sohbeti kapat' : 'Sohbeti aç';
  if (open) messages.scrollTop = messages.scrollHeight;
});
const SHEET_INDEX_JOB_KEY = 'noraSheetTemplateIndexJobId';
const messages = document.querySelector('#messages');
const form = document.querySelector('#form');
const input = document.querySelector('#input');
const newMessageIndicator = document.querySelector('#newMessageIndicator');
let pendingResponseIndicator = false;
let userScrolledUp = false;
let sheetIndexStatusPoll = null;
let ideaReviewStatusPoll = null;

function isNearMessageBottom() {
  return messages.scrollHeight - messages.scrollTop - messages.clientHeight < 80;
}

function isAtMessageBottom() {
  return messages.scrollHeight - messages.scrollTop - messages.clientHeight <= 4;
}

function scrollToLatestMessage() {
  userScrolledUp = false;
  pendingResponseIndicator = false;
  newMessageIndicator.classList.remove('is-visible');
  messages.scrollTo({
    top: messages.scrollHeight,
    behavior: 'auto'
  });
}

function showLatestMessageIndicator(message) {
  const messageRect = message.getBoundingClientRect();
  const messagesRect = messages.getBoundingClientRect();
  const visibleTop = messagesRect.top + messages.clientTop;
  let visibleBottom = visibleTop + messages.clientHeight;
  const formRect = form.getBoundingClientRect();
  if (getComputedStyle(form).position === 'fixed' && formRect.top < visibleBottom) {
    visibleBottom = Math.min(visibleBottom, formRect.top);
  }
  pendingResponseIndicator =
    messageRect.top < visibleTop || messageRect.bottom > visibleBottom;
  newMessageIndicator.classList.toggle('is-visible', pendingResponseIndicator);
}

function handleNewMessage(message) {
  if (userScrolledUp) {
    showLatestMessageIndicator(message);
  } else {
    scrollToLatestMessage();
  }
}

newMessageIndicator.addEventListener('click', scrollToLatestMessage);
messages.addEventListener('scroll', () => {
  userScrolledUp = !isAtMessageBottom();
  if (isNearMessageBottom() && pendingResponseIndicator) {
    pendingResponseIndicator = false;
    newMessageIndicator.classList.remove('is-visible');
  }
});
let sessionId = localStorage.getItem('agentSessionId');
if (!sessionId) {
  sessionId = window.crypto && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  localStorage.setItem('agentSessionId', sessionId);
}

async function refreshStatus() {
  if (!IS_ADMIN) return;
  const summary = document.querySelector('#system');
  try {
    const response = await fetch('/api/v1/status');
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Sistem durumu alınamadı.');
    renderSystemSummary(data);
    renderTokenUsage(data.usage);
    renderAiApiRequests(data.usage?.aiRecentCalls);
    renderClientUsage(data.usage);
    const status = document.querySelector('.system-status');
    status.classList.toggle('is-offline', !data.gas?.ok);
    document.querySelector('#status').textContent =
      data.gas?.ok ? 'GAS çevrimiçi' : 'GAS bekliyor';
    renderMailScanStatus(data.morningMail);
    refreshScheduledMailDrafts();
    refreshMailRequestHistory();
    refreshReviewPlanFeed();
    refreshMaintenanceControls();
  } catch (error) {
    summary.textContent = `Sistem durumu alınamadı: ${error.message}`;
  }
}

async function refreshAIProviderSettings() {
  const state = document.querySelector('#aiProviderStatus');
  if (!IS_ADMIN || !state) return;
  try {
    const config = await adminRequest('/api/v1/admin/ai-providers');
    renderAIProviderSettings(config);
  } catch (error) {
    state.textContent = `AI sağlayıcı ayarları alınamadı: ${error.message}`;
  }
}

function renderAIProviderSettings(config) {
  const claudeTarget = document.querySelector('#claudeModelChoices');
  const claude = config.claude || {};
  claudeTarget.replaceChildren();
  if (!claude.configured) {
    claudeTarget.textContent = 'Claude API anahtarı yapılandırılmamış.';
  } else if (!claude.allowlistConfigured) {
    claudeTarget.textContent =
      'ANTHROPIC_ALLOWED_MODEL_IDS boş; izinli Claude modeli listelenmiyor.';
  } else if (!claude.models?.length) {
    claudeTarget.textContent =
      'Allowlist içindeki etkin Haiku veya Sonnet modeli bulunamadı.';
  } else {
    for (const [index, model] of claude.models.entries()) {
      const label = document.createElement('label');
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.value = model.id;
      checkbox.checked = Boolean(model.enabled);
      checkbox.id = `claude-model-${index}`;
      label.htmlFor = checkbox.id;
      label.append(
        checkbox,
        document.createTextNode(` ${model.displayName} (${model.family})`)
      );
      claudeTarget.appendChild(label);
    }
  }

  const gemini = config.gemini || {};
  const enabled = document.querySelector('#geminiEnabled');
  const keyStatus = document.querySelector('#geminiKeyStatus');
  const geminiTarget = document.querySelector('#geminiModelChoices');
  enabled.checked = Boolean(gemini.enabled);
  keyStatus.textContent = !gemini.configured
    ? 'Gemini API anahtarı .env içinde yapılandırılmamış.'
    : !gemini.allowlistConfigured
      ? 'GEMINI_ALLOWED_MODEL_IDS boş; izinli Gemini modeli listelenmiyor.'
      : 'Gemini API anahtarı yapılandırılmış.';
  geminiTarget.replaceChildren();
  if (!gemini.configured) {
    geminiTarget.textContent = 'Gemini API anahtarı yapılandırılmamış.';
  } else if (!gemini.allowlistConfigured) {
    geminiTarget.textContent =
      'GEMINI_ALLOWED_MODEL_IDS boş; izinli Gemini modeli listelenmiyor.';
  } else if (!gemini.models?.length) {
    geminiTarget.textContent = 'Şu anda erişilebilir Gemini modeli yok.';
  } else {
    for (const [index, model] of gemini.models.entries()) {
      const label = document.createElement('label');
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.value = model.id;
      checkbox.checked = Boolean(model.enabled);
      checkbox.id = `gemini-model-${index}`;
      label.htmlFor = checkbox.id;
      label.append(
        checkbox,
        document.createTextNode(` ${model.displayName}`)
      );
      geminiTarget.appendChild(label);
    }
  }
  document.querySelector('#routingEnabled').checked = Boolean(config.routing);
  document.querySelector('#escalateOnSignal').checked = Boolean(config.escalateOnSignal);
  const escalationSelect = document.querySelector('#escalationModel');
  escalationSelect.replaceChildren(new Option('Kompleks hücreden seç', ''));
  for (const model of [...(config.claude?.models || []), ...(config.gemini?.models || [])]) {
    if (model.enabled) escalationSelect.add(new Option(model.displayName || model.id, model.id));
  }
  escalationSelect.value = config.escalationModel || '';
  renderRoutingGrid(config.routing);
  document.querySelector('#routingGrid').hidden = !config.routing;
  const hasClaude = Boolean(config.claude?.enabled);
  const hasGemini = Boolean(gemini.modelIds?.length);
  const hasGeminiPriority = Boolean(gemini.enabled && hasGemini);
  document.querySelector('#aiProviderStatus').textContent = !config.aiAvailable
    ? 'AI kullanılamıyor; etkin bir Claude veya Gemini modeli seçin.'
    : !hasClaude && hasGemini
      ? 'Claude etkin değil; seçili Gemini modelleri tüm isteklerde kullanılır.'
      : hasGeminiPriority
        ? 'AI kullanılabilir. Basit isteklerde seçili Gemini modelleri önceliklidir; başarısız olursa Claude denenir.'
        : 'AI kullanılabilir. Claude modelleri kullanılır; Gemini basit istek önceliği kapalı.';
}

const ROUTING_CELLS = [
  ['business', 'simple', 'Mesai saati · basit istek'],
  ['business', 'complex', 'Mesai saati · kompleks istek'],
  ['off', 'simple', 'Mesai dışı · basit istek'],
  ['off', 'complex', 'Mesai dışı · kompleks istek']
];

function openModelChoices() {
  return Array.from(document.querySelectorAll(
    '#claudeModelChoices input:checked, #geminiModelChoices input:checked'
  )).map(input => ({id: input.value, name: input.parentElement.textContent.trim()}));
}

function collectRouting() {
  const routing = {};
  for (const row of document.querySelectorAll('#routingGrid [data-period]')) {
    const {period, category} = row.dataset;
    routing[period] = routing[period] || {};
    routing[period][category] = {
      models: Array.from(row.querySelectorAll('input:checked')).map(i => i.value),
      primary: row.querySelector('select').value
    };
  }
  return routing;
}

function syncRoutingPrimary(row) {
  const select = row.querySelector('select');
  const previous = select.value;
  select.replaceChildren();
  for (const input of row.querySelectorAll('input:checked')) {
    const option = new Option(input.parentElement.textContent.trim(), input.value);
    select.add(option);
  }
  if ([...select.options].some(o => o.value === previous)) select.value = previous;
}

function renderRoutingGrid(policy) {
  const grid = document.querySelector('#routingGrid');
  const models = openModelChoices();
  grid.replaceChildren();
  if (!models.length) {
    grid.textContent = 'Önce en az bir model açın.';
    return;
  }
  for (const [period, category, title] of ROUTING_CELLS) {
    const cell = policy?.[period]?.[category];
    const row = document.createElement('div');
    row.dataset.period = period;
    row.dataset.category = category;
    row.append(Object.assign(document.createElement('strong'), {textContent: title}));
    for (const model of models) {
      const label = document.createElement('label');
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.value = model.id;
      checkbox.checked = cell ? cell.models.includes(model.id) : true;
      label.append(checkbox, document.createTextNode(` ${model.name}`));
      row.appendChild(label);
    }
    const select = document.createElement('select');
    select.setAttribute('aria-label', `${title} öncelikli model`);
    row.append(Object.assign(document.createElement('span'), {textContent: 'Öncelikli model:'}), select);
    grid.appendChild(row);
    syncRoutingPrimary(row);
    if (cell?.primary) select.value = cell.primary;
  }
}

async function saveAIProviderSettings() {
  const state = document.querySelector('#aiProviderStatus');
  const button = document.querySelector('#saveAIProviderSettings');
  button.disabled = true;
  state.textContent = 'AI sağlayıcı ayarları kaydediliyor...';
  try {
    const enabledClaudeModels = Array.from(
      document.querySelectorAll('#claudeModelChoices input:checked')
    ).map(input => input.value);
    const enabledGeminiModelIds = Array.from(
      document.querySelectorAll('#geminiModelChoices input:checked')
    ).map(input => input.value);
    const config = await adminRequest('/api/v1/admin/ai-providers', 'PUT', {
      enabledClaudeModels,
      geminiEnabled: document.querySelector('#geminiEnabled').checked,
      geminiEnabledModelIds: enabledGeminiModelIds,
      routing: document.querySelector('#routingEnabled').checked
        ? collectRouting()
        : {},
      escalateOnSignal: document.querySelector('#escalateOnSignal').checked,
      escalationModel: document.querySelector('#escalationModel').value
    });
    renderAIProviderSettings(config);
    state.textContent = 'AI sağlayıcı ayarları kaydedildi.';
    await refreshStatus();
  } catch (error) {
    state.textContent = `AI sağlayıcı ayarları kaydedilemedi: ${error.message}`;
  } finally {
    button.disabled = false;
  }
}

function renderMailScanStatus(mail) {
  const schedule = document.querySelector('#mailScanSchedule');
  const state = document.querySelector('#mailScanStatus');
  if (!schedule || !state) return;
  const lastScan = mail?.lastScanAt
    ? new Date(mail.lastScanAt).toLocaleString()
    : 'henüz yok';
  const nextScan = mail?.nextScanAt
    ? new Date(mail.nextScanAt).toLocaleString()
    : 'belirsiz';
  schedule.textContent = `Son kontrol: ${lastScan} · Sonraki otomatik kontrol: ${nextScan}`;
  if (mail?.manualScanState === 'queued') {
    state.textContent = 'Yönetici kontrol isteği mevcut posta işi bitince sıraya alınacak.';
  } else if (mail?.activePhase === 'manual_scan') {
    state.textContent = 'Yönetici isteğiyle posta üst bilgileri kontrol ediliyor.';
  } else if (mail?.activePhase === 'manual_processing') {
    state.textContent = 'Yönetici isteğiyle bekleyen e-postalar işleniyor.';
  } else if (mail?.activePhase === 'scan') {
    state.textContent = 'Zamanlanmış posta kontrolü sürüyor.';
  } else if (mail?.activePhase === 'draft') {
    state.textContent = 'Bekleyen e-posta yanıtları işleniyor.';
  } else if (mail?.lastScanStatus === 'FAILED') {
    state.textContent = 'Son posta kontrolü başarısız oldu.';
  } else if (mail?.lastScanStatus === 'COMPLETED') {
    state.textContent = `Son posta kontrolü tamamlandı · talepler ${mail.processingWindow || '08:30–19:00'} mesai saatinde işlenir · bekleyen ${mail.deferredRequestCount ?? 0}`;
  } else {
    state.textContent = `Posta kontrolü henüz çalışmadı · talepler ${mail?.processingWindow || '08:30–19:00'} mesai saatinde işlenir · bekleyen ${mail?.deferredRequestCount ?? 0}`;
  }
}

// Gelen talep incelemesi modal pencerede: okuma ve yanıt yazma odak ister (native <dialog>: Esc, odak tuzağı).
async function openMailReview(request, opener) {
  const dialog = document.querySelector('#mailReviewDialog');
  const detail = document.querySelector('#mailReviewContent');
  if (!dialog || !detail) return;
  document.querySelector('#mailReviewTitle').textContent = request.subject || 'İleti incelemesi';
  detail.textContent = 'İleti yükleniyor…';
  dialog.showModal();
  dialog.addEventListener('close', () => opener?.focus(), {once: true});
  try {
    const detailResponse = await fetch(
      `/api/v1/gmail/requests/${encodeURIComponent(request.messageId)}`
    );
    const detailData = await detailResponse.json();
    if (!detailResponse.ok) {
      throw new Error(detailData.detail || 'İleti ayrıntısı alınamadı.');
    }
    detail.replaceChildren();
    const reviewReasons = {
      unsafe_thread_recipients_require_review:
        'Gönderen kurum içi olarak doğrulandı; ancak önceki sürüm Nora’nın adresi veya konuşmadaki alıcıları doğrulayamadığı için otomatik yanıtı durdurdu. Bu, gönderenin güvensiz olduğu anlamına gelmez.',
      nora_address_unverified:
        'Gönderen kurum içi olarak doğrulandı; ancak Nora’nın alıcı adresi Gmail tarafından doğrulanamadığı için otomatik yanıt durduruldu.',
      external_current_recipient:
        'İletinin To/Cc alanında kurum dışı bir alıcı bulundu. Dış alıcıya otomatik yanıt gönderilmedi.',
      external_thread_participant:
        'Konuşmanın önceki iletilerinde kurum dışı bir katılımcı bulundu. Otomatik yanıt durduruldu.',
      current_recipient_header_unreadable:
        'Gelen iletinin To/Cc alıcı bilgileri okunamadı; otomatik yanıt durduruldu.',
      thread_history_header_unreadable:
        'Önceki iletilerin alıcı bilgileri doğrulanamadı; otomatik yanıt durduruldu.',
      thread_participants_unverified:
        'Grup konuşmasının tüm alıcıları doğrulanamadı. Güvenli olmadığı için Tümünü Yanıtla yapılmadı.',
      group_thread_history_unavailable:
        'Grup konuşmasının geçmişi doğrulanamadığı için alıcı listesi teyit edilemedi; otomatik yanıt durduruldu.',
      sender_not_internal:
        'Gönderen izinli kurum içi adreslerden biri olarak doğrulanamadı.',
      sender_is_nora:
        'İleti Nora’nın kendi adreslerinden birinden gelmiş görünüyor; otomatik yanıt durduruldu.',
      escalated_for_review:
        'İstek yönetici incelemesine yönlendirildi.',
      sender_mismatch:
        'Gönderen bilgisi doğrulanamadı.',
      missing_message_body:
        'İleti gövdesi alınamadı.'
    };
    const reason = document.createElement('p');
    reason.className = 'mail-review-reason';
    reason.textContent =
      `İnceleme nedeni: ${reviewReasons[detailData.outcome] || 'Ek doğrulama gerekiyor.'}`;
    const senderLine = document.createElement('p');
    senderLine.className = 'mail-review-meta';
    senderLine.textContent =
      `Gönderen: ${detailData.fromName || ''} ` +
      `<${detailData.fromEmail}> · ` +
      `${new Date(detailData.receivedAt).toLocaleString()}`;
    const subjectLine = document.createElement('p');
    subjectLine.className = 'mail-review-meta';
    subjectLine.textContent = `Konu: ${detailData.subject}`;
    const body = document.createElement('div');
    body.className = 'mail-review-body';
    body.textContent = detailData.body;
    detail.append(reason, senderLine, subjectLine, body);

    const form = document.createElement('form');
    form.className = 'mail-review-form';
    const replySubject = document.createElement('input');
    replySubject.maxLength = 255;
    replySubject.required = true;
    replySubject.setAttribute('aria-label', 'Yanıt konusu');
    replySubject.value = /^re\s*:/i.test(detailData.subject || '')
      ? detailData.subject
      : `Re: ${detailData.subject || ''}`;
    const replyBody = document.createElement('textarea');
    replyBody.rows = 8;
    replyBody.maxLength = 6000;
    replyBody.required = true;
    replyBody.placeholder = 'Göndericiye yanıtınızı yazın';
    replyBody.setAttribute('aria-label', 'Yanıt metni');
    const actions = document.createElement('div');
    actions.className = 'mail-review-actions';
    const draftButton = document.createElement('button');
    draftButton.type = 'submit';
    draftButton.textContent = 'Yanıtla';
    const dismissButton = document.createElement('button');
    dismissButton.type = 'button';
    dismissButton.className = 'button-quiet';
    dismissButton.textContent = 'İletiyi yoksay';
    const actionStatus = document.createElement('span');
    actionStatus.className = 'email-status';
    actions.append(draftButton, dismissButton, actionStatus);
    form.append(replySubject, replyBody, actions);
    detail.appendChild(form);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      draftButton.disabled = true;
      actionStatus.textContent = 'Yanıt gönderiliyor...';
      try {
        const draftResponse = await fetch(
          `/api/v1/gmail/requests/${encodeURIComponent(request.messageId)}/reply`,
          {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              subject: replySubject.value,
              body: replyBody.value
            })
          }
        );
        const draftData = await draftResponse.json();
        if (!draftResponse.ok) {
          throw new Error(
            draftData.detail || 'Yanıt gönderilemedi.'
          );
        }
        actionStatus.textContent = 'Yanıt gönderildi.';
        setTimeout(() => dialog.close(), 900);
        await Promise.all([
          refreshMailRequestHistory(),
          refreshScheduledMailDrafts()
        ]);
      } catch (error) {
        actionStatus.textContent = error.message;
        draftButton.disabled = false;
      }
    });
    dismissButton.addEventListener('click', async () => {
      if (!confirm('Bu ileti yoksayılsın mı?')) return;
      dismissButton.disabled = true;
      try {
        const dismissResponse = await fetch(
          `/api/v1/gmail/requests/${encodeURIComponent(request.messageId)}/dismiss`,
          {method: 'POST'}
        );
        const dismissData = await dismissResponse.json();
        if (!dismissResponse.ok) {
          throw new Error(
            dismissData.detail || 'İleti yoksayılamadı.'
          );
        }
        await refreshMailRequestHistory();
        dialog.close();
      } catch (error) {
        actionStatus.textContent = error.message;
        dismissButton.disabled = false;
      }
    });
    dialog.querySelector('textarea')?.focus();
  } catch (error) {
    detail.textContent = `İleti açılamadı: ${error.message}`;
  }
}

document.querySelector('#mailReviewClose')?.addEventListener('click', () => {
  document.querySelector('#mailReviewDialog')?.close();
});
document.querySelector('#mailReviewDialog')?.addEventListener('click', (event) => {
  if (event.target === event.currentTarget) event.currentTarget.close();  // arka plana tıklama kapatır
});

async function refreshMailRequestHistory() {
  const target = document.querySelector('#mailRequestHistory');
  if (!target) return;
  try {
    const response = await fetch('/api/v1/gmail/requests?limit=50');
    const payload = await response.text();
    let data;
    try {
      data = JSON.parse(payload);
    } catch {
      throw new Error(
        response.ok
          ? 'Talep geçmişi yanıtı geçerli JSON değil.'
          : `Talep geçmişi alınamadı (HTTP ${response.status}).`
      );
    }
    if (!response.ok) {
      const detail = data && typeof data === 'object' ? data.detail : null;
      throw new Error(
        typeof detail === 'string'
          ? detail
          : `Talep geçmişi alınamadı (HTTP ${response.status}).`
      );
    }
    if (!data || typeof data !== 'object' || !Array.isArray(data.requests)) {
      throw new Error('Talep geçmişi yanıtında e-posta listesi bulunamadı.');
    }
    target.replaceChildren();
    if (!data.requests.length) {
      target.textContent = 'Henüz gelen e-posta talebi yok.';
      return;
    }
    const statusLabels = {
      QUEUED: 'Sırada',
      DEFERRED: 'Ertelendi',
      PROCESSING: 'İşleniyor',
      REPLIED: 'Yanıtlandı',
      IGNORED: 'Yoksayıldı',
      NEEDS_REVIEW: 'İnceleme gerekli',
      AWAITING_APPROVAL: 'Onay bekliyor',
      FAILED: 'Başarısız',
      RECEIVED: 'Alındı'
    };
    for (const request of data.requests) {
      if (!request || typeof request !== 'object') {
        throw new Error('Talep geçmişinde geçersiz e-posta kaydı var.');
      }
      const card = document.createElement('article');
      card.className = 'mail-row';
      card.dataset.status = request.status || 'UNKNOWN';
      const status = document.createElement('span');
      status.className = 'mail-request-status';
      status.dataset.status = request.status || 'UNKNOWN';
      status.textContent = statusLabels[request.status] || request.status || 'Bilinmiyor';
      if (request.status === 'NEEDS_REVIEW' && !request.reviewAvailable) {
        status.textContent = 'İnceleme · içerik yok';
      }
      const fields = document.createElement('div');
      fields.className = 'mail-row-main';
      const subjectValue = document.createElement('strong');
      subjectValue.className = 'mail-row-subject';
      subjectValue.textContent = request.subject || 'Konu yok';
      subjectValue.title = request.subject || '';
      const senderValue = document.createElement('span');
      senderValue.className = 'mail-row-sender';
      senderValue.textContent = request.fromName
        ? `${request.fromName} · ${request.fromEmail || ''}`
        : request.fromEmail || 'Bilinmiyor';
      senderValue.title = senderValue.textContent;
      fields.append(subjectValue, senderValue);
      const when = document.createElement('time');
      when.className = 'mail-row-time';
      const received = request.receivedAt ? new Date(request.receivedAt) : null;
      when.textContent = received && !Number.isNaN(received.getTime())
        ? received.toLocaleString('tr-TR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'})
        : '';
      card.append(status, fields, when);
      if (request.status === 'NEEDS_REVIEW' && request.reviewAvailable) {
        const review = document.createElement('button');
        review.type = 'button';
        review.className = 'mail-row-action';
        review.textContent = 'İncele';
        review.addEventListener('click', () => openMailReview(request, review));
        card.appendChild(review);
      }
      if (request.status === 'FAILED' && request.nextProcessAt) {
        const retry = document.createElement('span');
        retry.className = 'mail-row-sender';
        retry.textContent =
          `Yeniden deneme: ${new Date(request.nextProcessAt).toLocaleTimeString()}`;
        fields.appendChild(retry);
      }
      target.appendChild(card);
    }
  } catch (error) {
    target.textContent = `Talep geçmişi alınamadı: ${error.message}`;
  }
}

function renderOperationActivity(events) {
  const target = document.querySelector('#operationActivityFeed');
  target.replaceChildren();
  if (!events.length) {
    target.textContent = 'Son 24 saatte kaydedilmiş sistem hareketi yok.';
    return;
  }

  const operationLabels = {
    'mail.inbox.scan': 'Gelen kutusu taraması',
    'mail.inbox.manual_scan': 'Elle posta kontrolü',
    'mail.inbound_email.process': 'E-posta işleme',
    'mail.inbound_email.fetch': 'E-posta ayrıntılarını alma',
    'mail.inbound_email.reply_generation': 'Yanıt hazırlanması',
    'mail.inbound_email.send_reply': 'Yanıt gönderimi',
    'mail.inbound_email.defer': 'E-posta erteleme',
    'mail.inbound_email.deferred_acknowledgement': 'Bekleme bildirimi',
    'mail.worker.lifecycle': 'Posta worker',
    'gas.gmail.inbox.search': 'Gelen kutusu sorgusu',
    'gas.gmail.messages.get': 'E-posta ayrıntılarını alma',
    'gas.gmail.email.send': 'Gmail gönderimi',
    'gas.sheets.metadata': 'Sheet metadata okuma',
    'gas.system.ping': 'GAS bağlantı kontrolü',
    'anthropic.messages.create': 'Claude yanıt üretimi',
    'worker.heartbeat': 'Arka plan worker kontrolü'
  };
  const statusLabels = {
    started: 'başladı',
    succeeded: 'tamamlandı',
    failed: 'başarısız',
    stopped: 'durduruldu'
  };

  for (const event of events.slice(0, 100)) {
    if (!event || typeof event !== 'object') continue;
    const row = document.createElement('div');
    row.className = 'operation-feed-row';
    row.dataset.status = event.status || 'unknown';
    const occurredAt = Number(event.occurredAt);
    const timestamp = document.createElement('time');
    timestamp.className = 'operation-feed-time';
    timestamp.textContent = Number.isFinite(occurredAt)
      ? new Date(occurredAt * 1000).toLocaleTimeString()
      : '—';
    const details = document.createElement('span');
    details.className = 'operation-feed-details';
    const key = `${event.component}.${event.operation}`;
    const label = operationLabels[key] || key;
    const status = statusLabels[event.status] || event.status || 'durum bilinmiyor';
    const duration = Number.isFinite(event.durationMs)
      ? ` · ${(event.durationMs / 1000).toFixed(1)} sn`
      : '';
    const error = event.errorType
      ? ` · ${event.errorType}${event.errorCode ? ` (${event.errorCode})` : ''}`
      : '';
    const mode = event.mode ? ` · mod ${event.mode}` : '';
    const attempt = Number.isInteger(event.attemptNo)
      ? ` · deneme ${event.attemptNo}`
      : '';
    const provider = event.provider
      ? ` · ${event.provider}${event.model ? `/${event.model}` : ''}`
      : '';
    const retry = event.retryDecision ? ` · tekrar ${event.retryDecision}` : '';
    const notification = event.notificationStatus
      ? ` · bildirim ${event.notificationStatus}`
      : '';
    details.textContent = `${label}: ${status}${duration}${error}${mode}${attempt}${provider}${retry}${notification}`;
    row.append(timestamp, details);
    target.appendChild(row);
  }
}

const SESSION_LABELS = {discovery: 'Keşif ve kalite seansı', idea: 'Fikir seansı'};
const SESSION_JOB_LABELS = {
  sheet_template_index: 'tablo keşfi',
  knowledge_deepen: 'bilgi derinleştirme',
  knowledge_quality: 'not kalite kontrolü',
  knowledge_analysis: 'GAS analiz betikleri',
  idea_generation: 'fikir üretimi'
};
const SESSION_STATUS_LABELS = {
  running: 'çalışıyor', ran: 'tamamlandı', failed: 'başarısız', skipped: 'atlandı'
};

async function refreshSessionActivity() {
  const box = document.querySelector('#sessionActivity');
  if (!IS_ADMIN || !box) return;
  try {
    const data = await adminRequest('/api/v1/admin/session-activity');
    box.replaceChildren();
    box.hidden = !data.runs.length;
    if (!data.runs.length) return;
    if (data.active.length) {
      const head = document.createElement('div');
      head.className = 'session-activity-head';
      const spinner = document.createElement('span');
      spinner.className = 'session-spinner';
      spinner.setAttribute('aria-hidden', 'true');
      const names = data.active.map((key) => SESSION_LABELS[key] || key).join(' · ');
      head.append(spinner, document.createTextNode(`${names} sürüyor`));
      box.appendChild(head);
    }
    for (const run of data.runs) {
      const row = document.createElement('div');
      row.className = 'session-activity-row';
      row.dataset.status = run.status;
      const when = new Date(run.startedAt * 1000).toLocaleTimeString();
      const seconds = run.endedAt ? ` · ${Math.round(run.endedAt - run.startedAt)} sn` : '';
      const why = run.skipReason || run.errorType ? ` · ${run.skipReason || run.errorType}` : '';
      row.textContent =
        `${when}  ${SESSION_LABELS[run.session] || run.session} · ` +
        `${SESSION_JOB_LABELS[run.kind] || run.kind}: ` +
        `${SESSION_STATUS_LABELS[run.status] || run.status}${seconds}${why}`;
      box.appendChild(row);
    }
  } catch (error) {
    box.hidden = true;
  }
}

async function refreshRecentTurns() {
  const target = document.querySelector('#recentTurns');
  if (!IS_ADMIN || !target) return;
  try {
    const data = await adminRequest('/api/v1/admin/turns?limit=50');
    target.replaceChildren();
    const rows = data.turns.map((turn) => [
      new Date(turn.createdAt * 1000).toLocaleString(),
      turn.admin ? 'admin' : 'kullanıcı',
      turn.needLabel || '-',
      turn.tools.join(', ') || '-',
      turn.signals.join(', ') || '-',
      turn.feedback ? (turn.feedback === 'up' ? '👍' : '👎') : '-',
      turn.model || '-',
      `${turn.inputTokens ?? '-'} / ${turn.outputTokens ?? '-'} (önbellek ${turn.cachedTokens ?? '-'})`,
      turn.durationMs != null ? `${(turn.durationMs / 1000).toFixed(1)} sn` : '-'
    ]);
    renderMetricTable(target, 'Turlar',
      ['Zaman', 'Kim', 'İhtiyaç', 'Araçlar', 'Sinyaller', 'Geri bildirim', 'Model', 'Token girdi / çıktı', 'Süre'],
      rows, 'Henüz kayıtlı tur yok.');
  } catch (error) {
    target.textContent = `Turlar yüklenemedi: ${error.message}`;
  }
}
async function refreshRegressions() {
  const runsBox = document.querySelector('#regressionRuns');
  const box = document.querySelector('#regressionCandidates');
  if (!IS_ADMIN || !box) return;
  try {
    const data = await adminRequest('/api/v1/admin/regressions');
    runsBox.replaceChildren();
    renderMetricTable(runsBox, 'Son koşular', ['Koşu', 'Zaman', 'Commit', 'GAS', 'Temiz'],
      data.runs.map((run) => [`#${run.runId}`, new Date(run.startedAt * 1000).toLocaleString(),
        run.gitSha || '-', run.gasVersion || '-', `${run.clean}/${run.total}`]),
      'Henüz kayıtlı koşu yok.');
    box.replaceChildren();
    if (!data.candidates.length) {
      box.textContent = 'Onay bekleyen aday yok.';
      return;
    }
    for (const candidate of data.candidates) {
      const form = document.createElement('form');
      form.className = 'management-form regression-candidate';
      const label = document.createElement('p');
      label.textContent = `${candidate.question} — ${candidate.signals.join(', ') || 'sinyal yok'}`
        + (candidate.note ? ` — kullanıcı notu: ${candidate.note}` : '');
      const expect = document.createElement('input');
      expect.placeholder = 'Beklenen (ör. ISPARTA; 30 Kasım|30.11.2026)';
      expect.maxLength = 400;
      const forbid = document.createElement('input');
      forbid.placeholder = 'Geçmemeli (ör. 2025)';
      forbid.maxLength = 200;
      const add = document.createElement('button');
      add.type = 'submit';
      add.textContent = 'Sete ekle';
      const ignore = document.createElement('button');
      ignore.type = 'button';
      ignore.textContent = 'Yok say';
      const state = document.createElement('div');
      state.className = 'management-state';
      state.setAttribute('role', 'status');
      const split = (value) => value.split(';').map((item) => item.trim()).filter(Boolean);
      const decide = async (action) => {
        try {
          await adminRequest('/api/v1/admin/regressions', 'POST', {
            candidate_id: candidate.id, action, expect: split(expect.value), forbid: split(forbid.value)
          });
          await refreshRegressions();
        } catch (error) {
          state.textContent = `Kaydedilemedi: ${error.message}`;
        }
      };
      form.addEventListener('submit', (event) => { event.preventDefault(); decide('add'); });
      ignore.addEventListener('click', () => decide('ignore'));
      form.append(label, expect, forbid, add, ignore, state);
      box.appendChild(form);
    }
  } catch (error) {
    box.textContent = `Gerileme seti yüklenemedi: ${error.message}`;
  }
}
document.querySelector('#regressionDisclosure')?.addEventListener('toggle', (event) => {
  if (event.target.open) refreshRegressions();
});
document.querySelector('#recentTurnsDisclosure')?.addEventListener('toggle', (event) => {
  if (event.target.open) refreshRecentTurns();
});

let operationActivityLoading = false;
async function refreshOperationActivity() {
  const target = document.querySelector('#operationActivityFeed');
  const queueSummary = document.querySelector('#mailQueueSummary');
  if (!IS_ADMIN || !target || operationActivityLoading) return;
  operationActivityLoading = true;
  try {
    const mode = document.querySelector('#operationModeFilter')?.value || '';
    const runId = document.querySelector('#operationRunFilter')?.value.trim() || '';
    const component = document.querySelector('#operationComponentFilter')?.value.trim() || '';
    const status = document.querySelector('#operationStatusFilter')?.value || '';
    const date = document.querySelector('#operationDateFilter')?.value || '';
    const params = new URLSearchParams({ hours: '24', limit: '100' });
    if (mode) params.set('mode', mode);
    if (runId) params.set('runId', runId);
    if (component) params.set('component', component);
    if (status) params.set('status', status);
    if (date) params.set('date', date);
    const data = await adminRequest(
      `/api/v1/admin/operations?${params.toString()}`
    );
    if (!Array.isArray(data.events)) {
      throw new Error('Sistem hareketi listesi bulunamadı.');
    }
    const queue = data.mailQueue || {};
    const counts = queue.processingCounts || {};
    const nextRetry = queue.nextRetryAt
      ? ` · sonraki deneme ${new Date(queue.nextRetryAt * 1000).toLocaleTimeString()}`
      : '';
    const staleCount = data.inboundMailProcessing?.staleCount || 0;
    const retention = data.summary?.retention || {};
    const oldestEvent = Number(retention.oldestOccurredAt);
    const retentionText = Number.isFinite(oldestEvent)
      ? ` · işlem günlüğü ${retention.eventCount || 0}/${retention.maxEvents || 200000}, en eski ${new Date(oldestEvent * 1000).toLocaleDateString()}`
      : '';
    queueSummary.textContent =
      `Kuyruk: ${counts.QUEUED || 0} sırada · ` +
      `${counts.PROCESSING || 0} işleniyor · ` +
      `${queue.retryingRequestCount || 0} yeniden denenecek · ` +
      `${counts.DEFERRED || 0} ertelendi · ` +
      `${staleCount} takılmış · ` +
      `worker ${queue.workerRunning ? 'çalışıyor' : 'beklemede'}${nextRetry}${retentionText}`;
    renderOperationActivity(data.events);
  } catch (error) {
    target.textContent = `Sistem hareketleri alınamadı: ${error.message}`;
    queueSummary.textContent = `Posta kuyruğu alınamadı: ${error.message}`;
  } finally {
    operationActivityLoading = false;
  }
}

function renderSystemSummary(data) {
  const services = [
    ['posta', data.morningMail?.workerRunning],
    ['hatırlatma', data.reminders?.workerRunning],
    ['gece işleri', data.nightlyReview?.workerRunning]
  ];
  const runningServices = services
    .filter(([, running]) => running)
    .map(([name]) => name);
  const workerSummary = runningServices.length
    ? `Çalışıyor: ${runningServices.join(', ')}`
    : 'Arka plan işleri çalışmıyor';
  const aiSummary = data.aiAvailable
    ? `Hazır${data.model ? ` · ${data.model}` : ''}`
    : 'Etkin Claude veya Gemini modeli yok';
  const maintenance = data.maintenance;
  const summary = [
    ['GAS bağlantısı', data.gas?.ok ? 'Bağlı' : 'Yanıt vermiyor'],
    ['Yapay zekâ', aiSummary],
    ['Arka plan işleri', workerSummary],
    ['Bakım modu', maintenance?.active ? 'Açık' : 'Kapalı'],
    ['Keşif modu', maintenance?.discoveryEnabled ? 'Açık' : 'Kapalı'],
    ['Fikir modu', maintenance?.ideaEnabled ? 'Açık' : 'Kapalı'],
    ['Kalite modu', maintenance?.qualityEnabled ? 'Açık' : 'Kapalı'],
    ['Son güncelleme', new Date().toLocaleTimeString()]
  ];
  const target = document.querySelector('#system');
  target.replaceChildren();
  for (const [label, value] of summary) {
    const row = document.createElement('p');
    const name = document.createElement('span');
    name.textContent = label;
    const result = document.createElement('strong');
    result.textContent = value;
    row.append(name, result);
    target.appendChild(row);
  }
}

function renderMetricTable(target, title, headers, rows, emptyMessage) {
  const heading = document.createElement('h4');
  heading.textContent = title;
  target.appendChild(heading);
  if (!rows.length) {
    const empty = document.createElement('p');
    empty.className = 'usage-note';
    empty.textContent = emptyMessage;
    target.appendChild(empty);
    return;
  }
  const wrapper = document.createElement('div');
  wrapper.className = 'usage-table-wrap';
  const table = document.createElement('table');
  table.className = 'usage-table';
  const head = document.createElement('thead');
  const headerRow = document.createElement('tr');
  for (const header of headers) {
    const cell = document.createElement('th');
    cell.textContent = header;
    headerRow.appendChild(cell);
  }
  head.appendChild(headerRow);
  table.appendChild(head);
  const body = document.createElement('tbody');
  for (const row of rows) {
    const tableRow = document.createElement('tr');
    for (const value of row) {
      const cell = document.createElement('td');
      cell.textContent = String(value);
      tableRow.appendChild(cell);
    }
    body.appendChild(tableRow);
  }
  table.appendChild(body);
  wrapper.appendChild(table);
  target.appendChild(wrapper);
}

function renderTokenUsage(usage) {
  const target = document.querySelector('#tokenUsage');
  target.replaceChildren();
  const total = usage?.aiLast24Hours || {};
  renderMetricTable(
    target,
    'Tüm sistem · son 24 saat',
    ['Metrik', 'Değer'],
    [
      ['Model çağrısı', total.modelCalls ?? 0],
      ['Girdi tokenı', Number(total.inputTokens || 0).toLocaleString()],
      ['Çıktı tokenı', Number(total.outputTokens || 0).toLocaleString()],
      ['Token toplamı', Number(total.tokens || 0).toLocaleString()],
      ['Usage bilgisi olmayan çağrı', total.unavailableCalls ?? 0]
    ],
    'Henüz AI model çağrısı yok.'
  );
  const modelRows = (total.byModel || []).map(model => [
    model.provider === 'anthropic' ? 'Claude' : 'Gemini',
    model.model,
    model.modelCalls,
    Number(model.inputTokens).toLocaleString(),
    Number(model.outputTokens).toLocaleString(),
    Number(model.tokens).toLocaleString()
  ]);
  renderMetricTable(
    target,
    'Model bazında · son 24 saat',
    ['Sağlayıcı', 'Model', 'Çağrı', 'Girdi tokenı', 'Çıktı tokenı', 'Toplam token'],
    modelRows,
    'Bu dönemde AI token kullanımı yok.'
  );
  const note = document.createElement('p');
  note.className = 'usage-note';
  note.textContent = total.note || 'Gerçek kullanım ve yerel tahminler birlikte raporlanır.';
  target.appendChild(note);
}

function renderAiApiRequests(calls) {
  const target = document.querySelector('#aiApiRequests');
  if (!target) return;
  target.replaceChildren();
  const recentCalls = Array.isArray(calls) ? calls.slice(0, 50) : [];
  if (!recentCalls.length) {
    const empty = document.createElement('p');
    empty.className = 'ai-api-request-empty';
    empty.textContent = 'Son 24 saatte kaydedilmiş AI API yanıtı yok.';
    target.appendChild(empty);
    return;
  }

  const table = document.createElement('table');
  table.className = 'ai-api-request-table';
  const head = document.createElement('thead');
  const headerRow = document.createElement('tr');
  for (const label of ['Saat', 'Model', 'Girdi', 'Çıktı', 'Toplam']) {
    const header = document.createElement('th');
    header.scope = 'col';
    header.textContent = label;
    headerRow.appendChild(header);
  }
  head.appendChild(headerRow);
  table.appendChild(head);
  const body = document.createElement('tbody');

  for (const call of recentCalls) {
    const row = document.createElement('tr');
    row.className = 'ai-api-request-row';
    const timestamp = Number(call.requestedAt);
    const timeCell = document.createElement('td');
    const timeValue = document.createElement('time');
    if (Number.isFinite(timestamp)) {
      const date = new Date(timestamp * 1000);
      timeValue.dateTime = date.toISOString();
      const today = date.toDateString() === new Date().toDateString();
      timeValue.textContent = today
        ? date.toLocaleTimeString('tr-TR')
        : date.toLocaleString('tr-TR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
      timeValue.title = date.toLocaleString('tr-TR');
    } else {
      timeValue.textContent = 'Zaman bilgisi yok';
    }
    timeCell.appendChild(timeValue);
    row.appendChild(timeCell);
    const model = document.createElement('td');
    const provider = call.provider === 'anthropic'
      ? 'Claude'
      : call.provider === 'gemini'
        ? 'Gemini'
        : 'AI';
    const shortModel = String(call.model || 'Model bilgisi yok').replace(/^(gemini|claude)-/, '');
    model.textContent = shortModel;
    model.title = `${provider} · ${call.model || ''}`;
    model.dataset.provider = call.provider || 'ai';
    row.appendChild(model);
    for (const value of [call.inputTokens, call.outputTokens, call.tokens]) {
      const cell = document.createElement('td');
      cell.textContent = value == null
        ? '—'
        : Number(value).toLocaleString('tr-TR');
      row.appendChild(cell);
    }
    body.appendChild(row);
  }
  table.appendChild(body);
  target.appendChild(table);
}

async function refreshAiApiRequests() {
  const target = document.querySelector('#aiApiRequests');
  if (!IS_ADMIN || !target) return;
  try {
    const data = await adminRequest('/api/v1/admin/ai/recent-calls');
    if (!Array.isArray(data.calls)) {
      throw new Error('AI API yanıt listesi bulunamadı.');
    }
    renderAiApiRequests(data.calls);
  } catch (error) {
    target.textContent = `AI API istekleri alınamadı: ${error.message}`;
  }
}

function renderClientUsage(usage) {
  const target = document.querySelector('#clientUsage');
  target.replaceChildren();
  const clients = usage?.chatByIp || {};
  const clientCount = clients.recent?.length || 0;
  document.querySelector('#clientUserCount').textContent =
    `(${clientCount} kayıt)`;
  const present = entries => entries.map(item => [
    item.ip,
    Number(item.requestCount).toLocaleString(),
    new Date(item.lastSeen).toLocaleString(),
    `${Number(item.inputChars).toLocaleString()} / ${Number(item.outputChars).toLocaleString()}`,
    Number(item.approxTokensFromChars).toLocaleString()
  ]);
  renderMetricTable(
    target,
    'Son kullanan IP’ler',
    ['IP', 'Sohbet', 'Son kullanım', 'Girdi/çıktı karakter', 'Yaklaşık token'],
    present(clients.recent || []),
    'Henüz kayıtlı sohbet kullanımı yok.'
  );
  renderMetricTable(
    target,
    'En sık kullanan IP’ler · birikimli',
    ['IP', 'Sohbet', 'Son kullanım', 'Girdi/çıktı karakter', 'Yaklaşık token'],
    present(clients.mostActive || []),
    'Henüz kayıtlı sohbet kullanımı yok.'
  );
  const modelRows = (usage?.claudeByIpLast24Hours || []).map(item => [
    item.ip,
    item.modelCalls,
    Number(item.inputTokens).toLocaleString(),
    Number(item.outputTokens).toLocaleString(),
    Number(item.tokens).toLocaleString(),
    item.unavailableCalls
  ]);
  renderMetricTable(
    target,
    'AI token kullanımı · IP başına, son 24 saat',
    ['IP', 'Model çağrısı', 'Girdi tokenı', 'Çıktı tokenı', 'Toplam token', 'Usage yok'],
    modelRows,
    'Bu dönemde IP ile eşleşen model çağrısı yok.'
  );
  const note = document.createElement('p');
  note.className = 'usage-note';
  note.textContent =
    `${clients.retention || 'Mesaj içerikleri kaydedilmez.'} ` +
    'Karakterden türetilen token sayısı yaklaşık değerdir. AI tokenları model çağrısı bazındadır; arka plan işleri IP’ye bağlanmaz.';
  target.appendChild(note);
}

async function refreshPublicMaintenanceStatus() {
  try {
    const response = await fetch('/api/v1/maintenance/status');
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Bakım durumu alınamadı.');
    const banner = document.querySelector('#maintenanceNotice');
    banner.hidden = !data.active;
    banner.textContent = data.active ? data.message : '';
  } catch (error) {
    console.error('Maintenance status unavailable:', error);
  }
}

function renderSheetDiscoveryOverview(data) {
  const overview = document.querySelector('#sheetDiscoveryOverview');
  const recommendationTarget = document.querySelector(
    '#sheetDiscoveryRecommendation'
  );
  const latestJob = data.latestJob;
  const result = latestJob?.result?.sheetDiscovery;
  const run = result?.discoveryMetrics?.run || {};
  const memory =
    result?.discoveryMetrics?.memory || data.discoveryMetrics || {};
  const metrics = Object.keys(run).length ? run : memory;
  const profileCoverage =
    metrics.profileCoveragePercent ?? memory.profileCoveragePercent ?? 0;
  const headerCoverage =
    metrics.headerCompletenessPercent ??
    memory.headerCompletenessPercent ??
    0;
  const noteCoverage = memory.aiNoteCoveragePercent || 0;
  const metricValue = key => metrics[key] ?? memory[key] ?? 0;
  const readiness = Math.round(
    (profileCoverage + headerCoverage + noteCoverage) / 3
  );
  const completedAt = result?.completedAt || latestJob?.updatedAt;
  const completedLabel = completedAt
    ? new Date(
        typeof completedAt === 'number' ? completedAt * 1000 : completedAt
      ).toLocaleString('tr-TR')
    : 'henüz yok';
  overview.textContent =
    `Son keşif: ${completedLabel}; ` +
    `yeterlilik %${readiness} (profil, başlık ve AI notu kapsamı ortalaması); ` +
    `${metricValue('profiledTabs')}/${metricValue('knownTabs')} sekme profili ` +
    `(%${profileCoverage}), ` +
    `${metrics.headersCompleteTabs || 0} başlığı tam, ` +
    `${metricValue('hiddenTabs')} gizli, ` +
    `${metricValue('protectedTabs')} korumalı, ` +
    `${metricValue('inaccessibleTabs')} erişilemeyen. ` +
    `AI notu kapsamı: %${noteCoverage} ` +
    `(${memory.currentAiNotes || 0}/${memory.expectedAiNotes || 0}), ` +
    `${memory.dueAiNotes || 0} vadesi gelen.`;

  const savedRecommendation = result?.strategyRecommendation
    ? {
        strategy: result.strategyRecommendation,
        decisionSource: result.strategyDecisionSource
      }
    : data.nextManualStrategy;
  const manualStrategy = savedRecommendation?.strategy;
  const nightlyStrategy = data.latestNightlyStrategy?.strategy;
  if (!manualStrategy && !nightlyStrategy) {
    recommendationTarget.textContent =
      'Sonraki keşif önerisi henüz yok. İlk keşif sonunda ölçümlere göre oluşturulur.';
    return;
  }
  const levelNames = {low: 'düşük', medium: 'orta', high: 'yüksek'};
  const renderRecommendation = (strategy, source) => {
    if (!strategy) return '';
    const reason = [
      strategy.reason,
      strategy.fallbackReason,
      strategy.fallbackErrorType
        ? `AI hata türü: ${strategy.fallbackErrorType}`
        : ''
    ].filter(Boolean).join(' ');
    return (
      `${levelNames[strategy.recommendedLevel] || 'belirsiz'} yoğunluk ` +
      `(${source}); ${reason} ` +
      `kontrol aralığı: ${strategy.nextReviewDays || '?'} gün`
    );
  };
  const source = savedRecommendation?.decisionSource === 'ai'
    ? 'AI'
    : 'yerel ölçütler';
  const messages = [];
  if (manualStrategy) {
    messages.push(
      `Sonraki manuel keşif: ${renderRecommendation(manualStrategy, source)}`
    );
  }
  if (nightlyStrategy) {
    const nightlySource =
      data.latestNightlyStrategy.decisionSource === 'ai'
        ? 'AI'
        : 'yerel ölçütler';
    messages.push(
      `Gece profili: ${renderRecommendation(nightlyStrategy, nightlySource)}`
    );
  }
  const usageModels = (data.localUsage?.models || [])
    .slice(0, 5)
    .map(model =>
      `${model.model}: ${model.modelCalls} çağrı, ` +
      `${Number(model.tokens).toLocaleString()} token`
    )
    .join('; ');
  const quota = data.localUsage?.source === 'anthropic_local_usage'
    ? `Claude yerel kullanımı · son 24 saat — ${usageModels || 'henüz çağrı yok'}. ` +
      'Bakiye ve faturalama Anthropic Console’da görüntülenir.'
    : 'Claude model kullanım ölçümü mevcut değil.';
  recommendationTarget.textContent =
    `${messages.join(' · ')}. ${quota}`;
}

async function refreshSheetDiscoveryOverview() {
  try {
    const data = await adminRequest('/api/v1/sheet-discovery');
    renderSheetDiscoveryOverview(data);
  } catch (error) {
    document.querySelector('#sheetDiscoveryOverview').textContent =
      `Keşif ölçümleri alınamadı: ${error.message}`;
  }
}

function renderSheetDiscoveryJob(item) {
  const state = document.querySelector('#sheetDiscoveryJobState');
  const startButton = document.querySelector('#startSheetDiscovery');
  const active = ['queued', 'running', 'waiting_approval'].includes(item.status);
  const labels = {
    queued: 'kuyrukta',
    running: 'çalışıyor',
    waiting_approval: 'onay bekliyor',
    completed: 'tamamlandı',
    failed: 'başarısız',
    cancelled: 'iptal edildi'
  };
  let message = `İş ${item.id}: ${labels[item.status] || item.status}.`;
  const result = item.result;
  if (result) {
    const sheetResult = result.sheetDiscovery || result;
    const driveResult = result.driveInventory;
    const indexStatus = {
      completed: 'tamamlandı',
      completed_with_errors: 'bazı kaynaklarda hatayla tamamlandı',
      failed: 'başarısız',
      paused: 'duraklatıldı'
    }[sheetResult.status] || sheetResult.status || 'bilinmiyor';
    message +=
      ` Sheet indeksi ${indexStatus}; ${sheetResult.indexedSources || 0} kaynak indekslendi, ` +
      `${sheetResult.failedSources || 0} kaynak başarısız, ` +
      `${sheetResult.processedSources || 0}/${sheetResult.totalSources || 0} işlendi; ` +
      `${sheetResult.profiledTabs || 0} sekme, ${sheetResult.profiledColumns || 0} kolon, ` +
      `${sheetResult.profiledRows || 0} satır profillendi; ` +
      `${sheetResult.incompleteHeaderTabs || 0} serbest yapılı sekme (başlıksız; hata değil); ` +
      `${sheetResult.contextChanges || 0} bağlam farkı, ` +
      `${sheetResult.gasRequests || 0} GAS isteği, ` +
      `${sheetResult.retryCount || 0} kota tekrarı; ` +
      `${sheetResult.claudeRequests || 0} Claude isteği, ` +
      `${sheetResult.estimatedTokens || 0} tahmini token; ` +
      `${sheetResult.aiReviewSources || 0} kaynak AI notu, ` +
      `${sheetResult.aiReviewedTabs || 0} sekme notu, ` +
      `${sheetResult.aiReviewFailures || 0} AI inceleme hatası ` +
      `(${sheetResult.aiReviewStatus || 'bilinmiyor'}).`;
    if (sheetResult.retryAt) {
      message += ` Sheet yeniden deneme: ${sheetResult.retryAt}.`;
    }
    if (driveResult) {
      const driveStatus = {
        COMPLETED: 'tamamlandı',
        COMPLETED_WITH_GAPS: 'eksik kapsamla tamamlandı',
        FAILED: 'başarısız',
        RUNNING: 'çalışıyor'
      }[driveResult.status] || driveResult.status || 'bilinmiyor';
      message +=
        ` Drive envanteri ${driveStatus}; ${driveResult.filesSeen || 0} dosya, ` +
        `${driveResult.pagesScanned || 0} sayfa, ` +
        `${driveResult.sharedDrives || 0} Shared Drive, ` +
        `${driveResult.incompleteScopes || 0} eksik kapsam.`;
      if (driveResult.errorType) {
        message += ` Drive hata türü: ${driveResult.errorType}.`;
      }
      if (driveResult.retryAt) {
        message += ` Drive yeniden deneme: ${driveResult.retryAt}.`;
      }
    }
  } else if (active) {
    message +=
      ' Ayrıntılı kaynak/sekme ilerlemesi ve kota bekleme bilgisi worker CMD penceresinde.';
  }
  state.textContent = message;
  startButton.disabled = active;
  startButton.textContent = active ? 'Keşif sürüyor...' : 'Keşfi başlat';

  if (sheetIndexStatusPoll) clearTimeout(sheetIndexStatusPoll);
  if (active) {
    sheetIndexStatusPoll = setTimeout(refreshSheetDiscoveryJobStatus, 4000);
  } else {
    refreshSheetDiscoveryOverview();
  }
}

async function refreshSheetDiscoveryJobStatus() {
  const state = document.querySelector('#sheetDiscoveryJobState');
  const startButton = document.querySelector('#startSheetDiscovery');
  const jobId = localStorage.getItem(SHEET_INDEX_JOB_KEY);
  if (!jobId) {
    state.textContent = 'Henüz bir keşif işi başlatılmadı.';
    startButton.disabled = false;
    return;
  }
  try {
    const item = await adminRequest(
      `/api/v1/admin/work-items/${encodeURIComponent(jobId)}`
    );
    renderSheetDiscoveryJob(item);
  } catch (error) {
    state.textContent = `Keşif işi durumu alınamadı: ${error.message}`;
    startButton.disabled = false;
  }
}

async function refreshMaintenanceControls() {
  const state = document.querySelector('#maintenanceState');
  try {
    const response = await fetch('/api/v1/maintenance');
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Bakım durumu alınamadı.');
    state.textContent = data.active
      ? `Bakım etkin (${data.source}). Yönetici sohbeti kullanılabilir.`
      : 'Bakım kapalı.';
    document.querySelector('#maintenanceMessage').value = data.manualMessage;
    document.querySelector('#toggleMaintenance').textContent =
      data.manualEnabled ? 'Bakımı bitir' : 'Bakım modunu aç';
    const discoveryButton = document.querySelector('#toggleDiscoveryMode');
    const ideaButton = document.querySelector('#toggleIdeaMode');
    discoveryButton.disabled = !data.active;
    ideaButton.disabled = !data.active;
    discoveryButton.textContent = data.manualDiscoveryEnabled
      ? 'Keşif modunu kapat'
      : 'Keşif modunu aç';
    ideaButton.textContent = data.manualIdeaEnabled
      ? 'Fikir modunu kapat'
      : 'Fikir modunu aç';
    document.querySelector('#operationalModeState').textContent =
      `Mesai dışı: ${data.offHours ? 'etkin' : 'kapalı'} · ` +
      `Keşif: ${data.discoveryEnabled ? 'etkin' : 'kapalı'} · ` +
      `Fikir: ${data.ideaEnabled ? 'etkin' : 'kapalı'} · ` +
      `Kalite: ${data.qualityEnabled ? 'etkin' : 'kapalı'}`;

    const windows = document.querySelector('#maintenanceWindows');
    windows.replaceChildren();
    if (!data.windows.length) {
      windows.textContent = 'Planlanmış bakım yok.';
      return;
    }
    for (const window of data.windows) {
      const row = document.createElement('div');
      row.className = 'maintenance-window';
      const detail = document.createElement('span');
      detail.textContent =
        `${window.status === 'active' ? 'Etkin' : 'Planlı'}: ` +
        `${new Date(window.startsAt).toLocaleString()} – ` +
        `${new Date(window.endsAt).toLocaleString()} · ${window.message}`;
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.textContent = 'İptal';
      cancel.addEventListener('click', async () => {
        try {
          const result = await fetch(
            `/api/v1/maintenance/windows/${encodeURIComponent(window.id)}`,
            {method: 'DELETE'}
          );
          const resultData = await result.json();
          if (!result.ok) {
            throw new Error(resultData.detail || 'Bakım iptal edilemedi.');
          }
          await refreshMaintenanceControls();
          await refreshPublicMaintenanceStatus();
        } catch (error) {
          state.textContent = `Bakım iptal edilemedi: ${error.message}`;
        }
      });
      row.append(detail, cancel);
      windows.appendChild(row);
    }
  } catch (error) {
    state.textContent = `Bakım durumu alınamadı: ${error.message}`;
  }
}

function appendReviewInlineText(target, text) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  for (const part of parts) {
    if (part.startsWith('**') && part.endsWith('**')) {
      const strong = document.createElement('strong');
      strong.textContent = part.slice(2, -2);
      target.appendChild(strong);
    } else if (part.startsWith('`') && part.endsWith('`')) {
      const code = document.createElement('code');
      code.textContent = part.slice(1, -1);
      target.appendChild(code);
    } else if (part) {
      target.appendChild(document.createTextNode(part));
    }
  }
}

function renderReviewMarkdown(target, markdown) {
  let activeList = null;
  const lines = String(markdown || '').replace(/\r\n/g, '\n').split('\n');
  for (const line of lines) {
    const heading = line.match(/^#{1,4}\s+(.+)$/);
    const bullet = line.match(/^\s*[-*]\s+(.+)$/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (heading) {
      activeList = null;
      const title = document.createElement('h5');
      appendReviewInlineText(title, heading[1]);
      target.appendChild(title);
    } else if (bullet || numbered) {
      const listType = numbered ? 'ol' : 'ul';
      if (!activeList || activeList.tagName.toLowerCase() !== listType) {
        activeList = document.createElement(listType);
        target.appendChild(activeList);
      }
      const item = document.createElement('li');
      appendReviewInlineText(item, (bullet || numbered)[1]);
      activeList.appendChild(item);
    } else if (line.trim()) {
      activeList = null;
      const paragraph = document.createElement('p');
      appendReviewInlineText(paragraph, line.trim());
      target.appendChild(paragraph);
    } else {
      activeList = null;
    }
  }
}

// Aynı listedeki bir kayıt açılınca diğerleri kapanır (toggle olayı kabarmaz, capture gerekir).
function makeAccordion(container) {
  container.addEventListener('toggle', event => {
    if (!event.target.open) return;
    for (const other of container.querySelectorAll(':scope > details[open]')) {
      if (other !== event.target) other.open = false;
    }
  }, true);
}

function createReviewPlanCard(item, index) {
  const card = document.createElement('details');
  card.className = 'review-entry';

  const summary = document.createElement('summary');
  const heading = document.createElement('span');
  heading.className = 'review-heading';
  const title = document.createElement('strong');
  title.textContent = item.title || 'Başlıksız kayıt';
  const metadata = document.createElement('small');
  metadata.textContent = [
    item.typeLabel,
    item.source,
    item.date || 'Tarih belirtilmedi',
    item.model ? `Model: ${item.model}` : null,
    item.ideaModel ? `Fikir modeli: ${item.ideaModel}` : null,
    Number.isInteger(item.ideaCount) ? `${item.ideaCount} fikir` : null
  ].filter(Boolean).join(' · ');
  heading.append(title, metadata);

  const status = document.createElement('span');
  status.className = 'review-status';
  status.dataset.status = String(item.status || 'unknown').toLowerCase();
  status.textContent = ({
    COMPLETED: 'Değerlendirme tamamlandı',
    SKIPPED: 'Değerlendirme atlandı',
    FAILED: 'Değerlendirme başarısız',
    PENDING_REVIEW: 'İnsan incelemesi bekliyor',
    ARCHIVE: 'Uygulandı ve doğrulandı'
  })[item.status] || item.status || 'Bilinmiyor';
  summary.append(heading, status);
  card.appendChild(summary);

  const body = document.createElement('div');
  body.className = 'review-body';
  if (Array.isArray(item.ideas) && item.ideas.length) {
    const ideasSection = document.createElement('section');
    ideasSection.className = 'review-section';
    const ideasTitle = document.createElement('h4');
    ideasTitle.className = 'review-section-title';
    ideasTitle.textContent = 'İncelenen fikirler';
    const ideas = document.createElement('ul');
    ideas.className = 'review-ideas';
    for (const idea of item.ideas) {
      const item = document.createElement('li');
      item.textContent = idea.title || 'Başlıksız fikir';
      ideas.appendChild(item);
    }
    ideasSection.append(ideasTitle, ideas);
    body.appendChild(ideasSection);
  }

  const reportSection = document.createElement('section');
  reportSection.className = 'review-section';
  const reportTitle = document.createElement('h4');
  reportTitle.className = 'review-section-title';
  reportTitle.textContent = item.type === 'review'
    ? 'Değerlendirme raporu'
    : item.type === 'archive'
      ? 'Doğrulanmış plan geçmişi'
      : 'Plan içeriği';
  const report = document.createElement('div');
  report.className = 'review-markdown';
  renderReviewMarkdown(
    report,
    item.content || (item.type === 'review' ? 'Rapor içeriği yok.' : 'Plan içeriği yok.')
  );
  reportSection.append(reportTitle, report);
  body.appendChild(reportSection);
  if (item.type === 'plan') {
    const note = document.createElement('p');
    note.className = 'usage-note';
    note.textContent = 'Bu öneri kendi başına uygulama, commit veya dağıtım onayı değildir.';
    body.appendChild(note);
  }
  card.appendChild(body);
  return card;
}

async function refreshReviewPlanFeed() {
  const target = document.querySelector('#reviewPlanFeed');
  try {
    const response = await fetch('/api/v1/review-plan-feed');
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'İnceleme ve planlar alınamadı.');
    target.textContent = '';
    if (Array.isArray(data.items) && data.items.length) {
      data.items.forEach((item, index) => {
        target.appendChild(createReviewPlanCard(item, index));
      });
    } else {
      target.textContent = 'Henüz inceleme veya plan kaydı yok.';
    }
  } catch (error) {
    target.textContent = `İnceleme ve planlar alınamadı: ${error.message}`;
  }
}

function renderIdeaReviewStatus(item) {
  const state = document.querySelector('#generateIdeasState');
  const button = document.querySelector('#generateIdeasNow');
  if (!item) {
    state.textContent = 'Henüz fikir üretme işi başlatılmadı.';
    button.disabled = false;
    return false;
  }

  const resultStatus = item.result?.status;
  const active = ['queued', 'running', 'waiting_approval'].includes(item.status);
  const failed = item.status === 'failed' || resultStatus === 'failed';
  const time = item.updatedAt
    ? new Date(item.updatedAt * 1000).toLocaleString()
    : '';
  const attempts = `${item.attempts || 0}/${item.maxAttempts || 0}`;
  if (active) {
    const label = item.status === 'running'
      ? 'Fikir üretimi sürüyor'
      : 'Fikir üretimi kuyrukta bekliyor';
    state.textContent = `${label} · deneme ${attempts}${time ? ` · ${time}` : ''}`;
  } else if (failed) {
    const errorType = item.result?.error_type || item.errorCode;
    state.textContent =
      `Fikir üretimi başarısız${errorType ? ` (${errorType})` : ''}` +
      `${time ? ` · ${time}` : ''}. İsterseniz yeniden deneyebilirsiniz.`;
  } else if (resultStatus === 'skipped') {
    state.textContent =
      `Fikir üretimi atlandı: açık fikir bulunamadı.${time ? ` · ${time}` : ''}`;
  } else if (resultStatus === 'already_reviewed') {
    state.textContent =
      `Yeni API değerlendirmesi yapılmadı; bugün için önceki günlük kayıt var.` +
      `${time ? ` · ${time}` : ''} İsterseniz yeniden deneyebilirsiniz.`;
  } else if (resultStatus === 'generated') {
    const filename = item.result?.filename || item.result?.idea_id;
    state.textContent =
      `Yeni fikir kaydedildi${filename ? `: ${filename}` : ''}` +
      `${time ? ` · ${time}` : ''}.`;
    void refreshReviewPlanFeed();
    void refreshAdminIdeas();
  } else if (item.status === 'completed') {
    state.textContent =
      `Fikir üretme işi tamamlandı${time ? ` · ${time}` : ''}.`;
  } else {
    state.textContent =
      `Fikir üretimi durumu: ${item.status}${time ? ` · ${time}` : ''}`;
  }
  button.disabled = active;
  return active;
}

async function refreshIdeaReviewStatus() {
  const button = document.querySelector('#generateIdeasNow');
  try {
    const response = await fetch('/api/v1/admin/work-items/idea-generation/latest');
    const item = await response.json();
    if (!response.ok) {
      throw new Error(item.detail || 'Fikir üretimi durumu alınamadı.');
    }
    if (!item) {
      renderIdeaReviewStatus(null);
      return;
    }
    const active = renderIdeaReviewStatus(item);
    if (ideaReviewStatusPoll) clearTimeout(ideaReviewStatusPoll);
    if (active) {
      ideaReviewStatusPoll = setTimeout(refreshIdeaReviewStatus, 2500);
    }
  } catch (error) {
    document.querySelector('#generateIdeasState').textContent =
      `Fikir üretimi durumu alınamadı: ${error.message}`;
    button.disabled = false;
  }
}

async function refreshEscalations() {
  if (!IS_ADMIN) return;
  const response = await fetch('/api/v1/escalations');
  const data = await response.json();
  document.querySelector('#escalations').textContent =
    data.length ? data.map(item => item.content).join('\n\n---\n\n') : 'Aktif yardım paketi yok.';
}

async function refreshScheduledMailDrafts() {
  const target = document.querySelector('#scheduledMailDrafts');
  try {
    const response = await fetch('/api/v1/gmail/drafts');
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Taslaklar alınamadı.');
    target.replaceChildren();
    if (!data.drafts?.length) {
      target.textContent = 'Onay bekleyen planlanmış taslak yok.';
      return;
    }
    for (const draft of data.drafts) {
      const card = document.createElement('article');
      card.className = 'message email-draft';
      const heading = document.createElement('strong');
      heading.textContent = draft.status === 'SENDING'
        ? 'Gönderim sonucu doğrulanmalı'
        : 'Yanıt taslağı — yönetici gönderimini bekliyor';
      card.appendChild(heading);
      const recipient = document.createElement('p');
      recipient.textContent = `Alıcı: ${draft.to}`;
      card.appendChild(recipient);
      const subject = document.createElement('p');
      subject.textContent = `Konu: ${draft.subject}`;
      card.appendChild(subject);
      const body = document.createElement('pre');
      body.textContent = draft.body;
      card.appendChild(body);

      if (draft.status === 'SENDING') {
        const warning = document.createElement('p');
        warning.textContent =
          'Tekrarlı gönderimi önlemek için taslak kilitlendi. Gmail konuşmasını kontrol edin.';
        card.appendChild(warning);
      } else {
        const actions = document.createElement('div');
        actions.className = 'email-actions';
        const approve = document.createElement('button');
        approve.type = 'button';
        approve.textContent = 'Gönder';
        const status = document.createElement('span');
        status.className = 'email-status';
        actions.append(approve, status);
        card.appendChild(actions);

        approve.addEventListener('click', async () => {
          approve.disabled = true;
          try {
            const sendResponse = await fetch(
              `/api/v1/gmail/drafts/${encodeURIComponent(draft.approvalId)}/send`,
              {
                method: 'POST'
              }
            );
            const result = await sendResponse.json().catch(() => ({}));
            if (!sendResponse.ok) {
              status.textContent = result.detail || 'Yanıt gönderilemedi.';
              approve.disabled = false;
              await refreshScheduledMailDrafts();
              return;
            }
            status.textContent = 'Yanıt gönderildi.';
            await refreshScheduledMailDrafts();
          } catch (error) {
            status.textContent = `Gönderim hatası: ${error.message}`;
            approve.disabled = false;
          }
        });
      }
      target.appendChild(card);
    }
  } catch (error) {
    target.textContent = `Taslaklar alınamadı: ${error.message}`;
  }
}

async function adminRequest(url, method = 'GET', body = undefined) {
  const options = {method};
  if (body !== undefined) {
    options.headers = {'Content-Type':'application/json'};
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || data.error || 'İşlem tamamlanamadı.');
  }
  return data;
}

async function withSubmitSpinner(form, action) {
  const button = form.querySelector('button[type="submit"]');
  if (!button) return action();
  if (button.disabled) return;
  const label = button.textContent;
  const spinner = document.createElement('span');
  spinner.className = 'progress-spinner';
  spinner.setAttribute('aria-hidden', 'true');
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  button.replaceChildren(spinner, document.createTextNode(' İşleniyor...'));
  try {
    return await action();
  } finally {
    button.disabled = false;
    button.removeAttribute('aria-busy');
    button.textContent = label;
  }
}

async function refreshAdminManagement() {
  if (!IS_ADMIN) return;
  await Promise.all([
    refreshAdminPlans(),
    refreshAdminIdeas(),
    refreshAdminCapabilities(),
    refreshAdminSheets(),
    refreshAdminMemory(),
    refreshAdminContacts()
  ]);
}

const memoryOpen = new Set();

function memoryNoteForm(spreadsheetId, tab, placeholder) {
  const form = document.createElement('form');
  form.className = 'management-form';
  const input = document.createElement('input');
  input.maxLength = 600;
  input.required = true;
  input.placeholder = placeholder;
  const button = document.createElement('button');
  button.type = 'submit';
  button.textContent = 'Not ekle';
  const state = document.createElement('div');
  state.className = 'management-state';
  state.setAttribute('role', 'status');
  form.append(input, button, state);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    try {
      await adminRequest('/api/v1/admin/hints', 'POST', {
        spreadsheetId, text: input.value, tab
      });
      await refreshAdminMemory();
    } catch (error) {
      state.textContent = `Not kaydedilemedi: ${error.message}`;
    }
  });
  return form;
}

function memoryDescriptionRow(source) {
  const row = document.createElement('div');
  const fields = [
    ['description', 'Açıklama', 'textarea', 2000],
    ['businessUnit', 'İlgili birim', 'input', 120],
    ['ownerName', 'Dosya sahibi adı', 'input', 120],
    ['ownerEmail', 'Dosya sahibi e-posta', 'input', 320]
  ];
  const show = () => {
    const box = document.createElement('div');
    box.className = 'management-entry';
    for (const [key, label] of fields) {
      const line = document.createElement('small');
      line.style.display = 'block';
      line.textContent = `${label}: ${source[key] || '—'}`;
      box.appendChild(line);
    }
    const when = document.createElement('small');
    when.style.display = 'block';
    when.textContent = source.updatedAt
      ? `Son düzenleme: ${new Date(source.updatedAt * 1000).toLocaleString('tr-TR')}`
      : '';
    const edit = document.createElement('button');
    edit.type = 'button';
    edit.textContent = 'Tablo bilgisini düzenle';
    edit.addEventListener('click', () => {
      const form = document.createElement('form');
      form.className = 'management-form';
      const inputs = {};
      for (const [key, label, tag, max] of fields) {
        const wrap = document.createElement('label');
        wrap.textContent = label;
        const control = document.createElement(tag);
        control.maxLength = max;
        control.value = source[key] || '';
        if (tag === 'textarea') { control.rows = 3; control.required = true; }
        if (key === 'ownerEmail') control.type = 'email';
        inputs[key] = control;
        wrap.appendChild(control);
        form.appendChild(wrap);
      }
      const save = document.createElement('button');
      save.type = 'submit';
      save.textContent = 'Kaydet';
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.textContent = 'Vazgeç';
      cancel.addEventListener('click', () => row.replaceChildren(show()));
      const state = document.createElement('div');
      state.className = 'management-state';
      state.setAttribute('role', 'status');
      form.append(save, cancel, state);
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
          await adminRequest(
            `/api/v1/admin/sheets/${encodeURIComponent(source.spreadsheetId)}/info`,
            'PUT',
            {
              description: inputs.description.value,
              business_unit: inputs.businessUnit.value,
              owner_name: inputs.ownerName.value,
              owner_email: inputs.ownerEmail.value
            }
          );
          await refreshAdminMemory();
        } catch (error) {
          state.textContent = `Bilgi kaydedilemedi: ${error.message}`;
        }
      });
      row.replaceChildren(form);
    });
    box.append(when, edit);
    return box;
  };
  row.replaceChildren(show());
  return row;
}

function memoryFinding(finding) {
  const line = document.createElement('small');
  line.style.display = 'block';
  const label = document.createElement('span');
  label.textContent = `⚠ Şüpheli: ${finding.reason} `;
  const valid = document.createElement('button');
  valid.type = 'button';
  valid.className = 'compact-remove';
  valid.textContent = 'Geçerli';
  valid.addEventListener('click', async () => {
    try {
      await adminRequest(`/api/v1/admin/quality-findings/${finding.id}/valid`, 'POST');
      await refreshAdminMemory();
    } catch (error) {
      label.textContent = `Bulgu güncellenemedi: ${error.message}`;
    }
  });
  line.append(label, valid);
  return line;
}

function memoryNotes(notes) {
  const list = document.createElement('div');
  for (const note of notes) {
    const line = document.createElement('small');
    line.style.display = 'block';
    const label = document.createElement('span');
    const date = new Date(Number(note.updatedAt) * 1000).toLocaleString('tr-TR');
    label.textContent = `• ${note.text} (son değişiklik: ${date}) `;
    const edit = document.createElement('button');
    edit.type = 'button';
    edit.className = 'compact-remove';
    edit.textContent = 'Düzenle';
    edit.addEventListener('click', () => {
      const form = document.createElement('form');
      const input = document.createElement('input');
      input.value = note.text;
      input.maxLength = 600;
      input.required = true;
      const save = document.createElement('button');
      save.type = 'submit';
      save.textContent = 'Kaydet';
      form.append(input, save);
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
          await adminRequest(`/api/v1/admin/hints/${note.id}`, 'PUT', { text: input.value });
          await refreshAdminMemory();
        } catch (error) {
          label.textContent = `Not güncellenemedi: ${error.message}`;
        }
      });
      line.replaceChildren(form);
    });
    line.append(label, edit);
    list.appendChild(line);
    if (note.finding) list.appendChild(memoryFinding(note.finding));
  }
  return list;
}

async function refreshAdminMemory() {
  const target = document.querySelector('#adminMemorySources');
  try {
    const data = await adminRequest('/api/v1/admin/memory-sources');
    target.replaceChildren();
    document.querySelector('#adminMemoryCount').textContent =
      `(${data.sources.length})`;
    if (!data.sources.length) {
      target.textContent = 'Kayıtlı tablo yok.';
      return;
    }
    for (const source of data.sources) {
      const card = document.createElement('details');
      card.className = 'management-disclosure';
      card.open = memoryOpen.has(source.spreadsheetId);
      card.addEventListener('toggle', () => {
        card.open ? memoryOpen.add(source.spreadsheetId)
          : memoryOpen.delete(source.spreadsheetId);
      });
      const summary = document.createElement('summary');
      summary.textContent =
        `${source.displayName} · ${source.tabs.length} sayfa`;
      card.appendChild(summary);
      const tabNames = new Set(source.tabs.map((tab) => tab.name));
      // Var olmayan sayfaya bağlı notlar da görünsün ki yönetici düzeltebilsin.
      const own = source.notes.filter((note) => !note.tab || !tabNames.has(note.tab));
      const about = memoryDescriptionRow(source);
      card.append(about,
        ...source.findings.map(memoryFinding),
        memoryNotes(own),
        memoryNoteForm(source.spreadsheetId, null, 'Tablo hakkında not')
      );
      const tabs = document.createElement('details');
      tabs.open = memoryOpen.has(`${source.spreadsheetId}#tabs`);
      tabs.addEventListener('toggle', () => {
        const key = `${source.spreadsheetId}#tabs`;
        tabs.open ? memoryOpen.add(key) : memoryOpen.delete(key);
      });
      const tabsSummary = document.createElement('summary');
      tabsSummary.textContent = tabs.open ? 'Sayfaları gizle' : `Sayfaları göster (${source.tabs.length})`;
      tabs.addEventListener('toggle', () => {
        tabsSummary.textContent = tabs.open ? 'Sayfaları gizle' : `Sayfaları göster (${source.tabs.length})`;
      });
      tabs.appendChild(tabsSummary);
      for (const tab of source.tabs) {
        const row = document.createElement('div');
        row.className = 'management-entry';
        const name = document.createElement('strong');
        name.textContent = tab.name;
        const size = document.createElement('small');
        size.textContent = ` ${tab.rows ?? '?'} satır × ${tab.columns ?? '?'} sütun`;
        row.append(
          name, size,
          memoryNotes(source.notes.filter((note) => note.tab === tab.name)),
          memoryNoteForm(source.spreadsheetId, tab.name, `"${tab.name}" sayfası hakkında not`)
        );
        tabs.appendChild(row);
      }
      card.appendChild(tabs);
      target.appendChild(card);
    }
  } catch (error) {
    target.textContent = `Hafıza kaynakları alınamadı: ${error.message}`;
  }
}

async function refreshAdminPlans() {
  const target = document.querySelector('#adminPlans');
  try {
    const data = await adminRequest('/api/v1/admin/plans');
    target.replaceChildren();
    document.querySelector('#adminPlanCount').textContent =
      `(${data.plans.length})`;
    if (!data.plans?.length) {
      target.textContent = 'Atanmış plan yok.';
      return;
    }
    for (const plan of data.plans) {
      const entry = document.createElement('details');
      entry.className = 'management-entry accordion-entry';
      const title = document.createElement('summary');
      title.textContent = `${plan.title} · ${plan.status === 'OPEN' ? 'Açık' : 'Tamamlandı'}`;
      entry.appendChild(title);
      const summary = document.createElement('p');
      summary.textContent = `${plan.rationale}\nKapsam: ${plan.boundedScope}`;
      entry.appendChild(summary);
      const criteria = document.createElement('p');
      criteria.textContent = `Kabul ölçütleri: ${(plan.acceptanceCriteria || []).join(' · ')}`;
      entry.appendChild(criteria);
      if (plan.status === 'OPEN') {
        const complete = document.createElement('button');
        complete.type = 'button';
        complete.textContent = 'Tamamlandı olarak işaretle';
        complete.addEventListener('click', async () => {
          const state = document.querySelector('#adminPlanState');
          try {
            await adminRequest(`/api/v1/admin/plans/${encodeURIComponent(plan.id)}/complete`, 'POST');
            state.textContent = 'Plan tamamlandı olarak işaretlendi.';
            await refreshAdminPlans();
          } catch (error) {
            state.textContent = `Plan güncellenemedi: ${error.message}`;
          }
        });
        entry.appendChild(complete);
      }
      target.appendChild(entry);
    }
  } catch (error) {
    target.textContent = `Planlar alınamadı: ${error.message}`;
  }
}

async function refreshAdminIdeas() {
  const target = document.querySelector('#adminIdeas');
  try {
    const data = await adminRequest('/api/v1/development-ideas');
    target.replaceChildren();
    if (!data.openIdeas?.length) {
      target.textContent = 'Açık geliştirme fikri yok.';
      return;
    }
    for (const idea of data.openIdeas) {
      const entry = document.createElement('details');
      entry.className = 'management-entry accordion-entry';
      const title = document.createElement('summary');
      title.textContent = idea.title;
      const description = document.createElement('p');
      description.textContent = idea.description;
      entry.append(title, description);
      target.appendChild(entry);
    }
  } catch (error) {
    target.textContent = `Fikirler alınamadı: ${error.message}`;
  }
}

async function refreshAdminSheets() {
  const target = document.querySelector('#adminSheets');
  try {
    const data = await adminRequest('/api/v1/admin/sheets');
    target.replaceChildren();
    document.querySelector('#adminSheetCount').textContent =
      `(${data.sheets.length})`;
    if (!data.sheets?.length) {
      target.textContent = 'Kayıtlı Sheet kaynağı yok.';
      return;
    }
    for (const sheet of data.sheets) {
      const entry = document.createElement('article');
      entry.className = 'management-entry compact-entry';
      const details = document.createElement('div');
      details.className = 'compact-entry-main';
      const title = document.createElement('strong');
      title.textContent = sheet.displayName;
      const id = document.createElement('small');
      id.textContent = sheet.description || 'Dosya açıklaması yok';
      const unit = document.createElement('small');
      unit.textContent = sheet.businessUnit || 'İlgili birim belirtilmedi';
      const added = document.createElement('small');
      added.textContent =
        `Dizine eklendi: ${new Date(Number(sheet.createdAt) * 1000).toLocaleDateString('tr-TR')}`;
      details.append(title, id, unit, added);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'compact-remove';
      remove.textContent = 'Kaydı kaldır';
      remove.addEventListener('click', async () => {
        const state = document.querySelector('#adminSheetState');
        try {
          await adminRequest(
            `/api/v1/admin/sheets/${encodeURIComponent(sheet.spreadsheetId)}`,
            'DELETE'
          );
          state.textContent = 'Sheet kaydı kaldırıldı.';
          await refreshAdminSheets();
        } catch (error) {
          state.textContent = `Sheet kaldırılamadı: ${error.message}`;
        }
      });
      entry.append(details, remove);
      target.appendChild(entry);
    }
  } catch (error) {
    target.textContent = `Sheet kaynakları alınamadı: ${error.message}`;
  }
}

async function refreshAdminContacts() {
  const target = document.querySelector('#adminContacts');
  try {
    const data = await adminRequest('/api/v1/admin/contacts');
    target.replaceChildren();
    document.querySelector('#adminContactCount').textContent =
      `(${data.contacts.length})`;
    if (!data.contacts?.length) {
      target.textContent = 'Kayıtlı kişi yok.';
      return;
    }
    for (const contact of data.contacts) {
      const entry = document.createElement('article');
      entry.className = 'management-entry compact-entry';
      const details = document.createElement('div');
      details.className = 'compact-entry-main';
      const name = document.createElement('strong');
      name.textContent = contact.displayName;
      const email = document.createElement('small');
      email.textContent = contact.email;
      const role = document.createElement('small');
      role.textContent = [
        contact.title,
        contact.department,
        ...(contact.workAreas || [])
      ].filter(Boolean).join(' · ');
      if (contact.isTemporary) role.textContent += ' · geçici';
      details.append(name, email, role);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'compact-remove';
      remove.textContent = 'Kişiyi kaldır';
      remove.addEventListener('click', async () => {
        try {
          await adminRequest(
            `/api/v1/admin/contacts/${encodeURIComponent(contact.email)}`,
            'DELETE'
          );
          await refreshAdminContacts();
        } catch (error) {
          target.textContent = `Kişi kaldırılamadı: ${error.message}`;
        }
      });
      entry.appendChild(details);
      entry.appendChild(remove);
      target.appendChild(entry);
    }
  } catch (error) {
    target.textContent = `Kişiler alınamadı: ${error.message}`;
  }
}

async function refreshAdminCapabilities() {
  const target = document.querySelector('#adminCapabilities');
  try {
    const data = await adminRequest('/api/v1/admin/capabilities');
    target.replaceChildren();
    document.querySelector('#adminCapabilityCount').textContent =
      `(${data.capabilities.length})`;
    if (!data.capabilities?.length) {
      target.textContent = 'Kayıtlı yetenek yok.';
      return;
    }
    for (const capability of data.capabilities) {
      const entry = document.createElement('article');
      entry.className = 'management-entry compact-entry';
      const details = document.createElement('div');
      details.className = 'compact-entry-main';
      const title = document.createElement('strong');
      title.textContent = capability.title;
      const metadata = document.createElement('small');
      metadata.textContent = `${capability.domain} · ${capability.status} · ${capability.source}`;
      const instructions = document.createElement('small');
      instructions.textContent = capability.instructions;
      details.append(title, metadata, instructions);
      const action = document.createElement('button');
      action.type = 'button';
      action.className = 'compact-remove';
      const enable = capability.status !== 'ACTIVE';
      action.textContent = enable ? 'Etkinleştir' : 'Devre dışı bırak';
      action.addEventListener('click', async () => {
        try {
          const actionName = enable ? 'activate' : 'disable';
          await adminRequest(
            `/api/v1/admin/capabilities/${encodeURIComponent(capability.id)}/${actionName}`,
            'POST'
          );
          await refreshAdminCapabilities();
        } catch (error) {
          target.textContent = `Yetenek güncellenemedi: ${error.message}`;
        }
      });
      entry.append(details, action);
      target.appendChild(entry);
    }
  } catch (error) {
    target.textContent = `Yetenekler alınamadı: ${error.message}`;
  }
}

if (IS_ADMIN) {
  document.querySelector('#adminPlanForm').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const state = document.querySelector('#adminPlanState');
    const criteria = document.querySelector('#adminPlanCriteria').value
      .split(/\r?\n/)
      .map(item => item.trim().replace(/^[-*]\s*/, ''))
      .filter(Boolean);
    try {
      await withSubmitSpinner(form, async () => {
        await adminRequest('/api/v1/admin/plans', 'POST', {
          title: document.querySelector('#adminPlanTitle').value,
          rationale: document.querySelector('#adminPlanRationale').value,
          bounded_scope: document.querySelector('#adminPlanScope').value,
          acceptance_criteria: criteria
        });
        form.reset();
        state.textContent = 'Plan atandı ve yönetici sohbeti bağlamına eklendi.';
        await refreshAdminPlans();
      });
    } catch (error) {
      state.textContent = `Plan atanamadı: ${error.message}`;
    }
  });
  document.querySelector('#adminIdeaForm').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const state = document.querySelector('#adminIdeaState');
    try {
      await withSubmitSpinner(form, async () => {
        await adminRequest('/api/v1/admin/ideas', 'POST', {
          title: document.querySelector('#adminIdeaTitle').value,
          description: document.querySelector('#adminIdeaDescription').value
        });
        form.reset();
        state.textContent = 'Geliştirme fikri kalıcı kuyruğa eklendi.';
        await refreshAdminIdeas();
      });
    } catch (error) {
      state.textContent = `Fikir kaydedilemedi: ${error.message}`;
    }
  });
  document.querySelector('#adminCapabilityForm').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const state = document.querySelector('#adminCapabilityState');
    try {
      await withSubmitSpinner(form, async () => {
        await adminRequest('/api/v1/admin/capabilities', 'POST', {
          title: document.querySelector('#adminCapabilityTitle').value,
          domain: document.querySelector('#adminCapabilityDomain').value,
          instructions: document.querySelector('#adminCapabilityInstructions').value
        });
        form.reset();
        state.textContent = 'Yetenek playbook’u etkinleştirildi.';
        await refreshAdminCapabilities();
      });
    } catch (error) {
      state.textContent = `Yetenek kaydedilemedi: ${error.message}`;
    }
  });
  document.querySelector('#adminSheetForm').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const state = document.querySelector('#adminSheetState');
    try {
      await withSubmitSpinner(form, async () => {
        const result = await adminRequest('/api/v1/admin/sheets', 'POST', {
          spreadsheet_id: document.querySelector('#adminSheetId').value,
          description: document.querySelector('#adminSheetDescription').value,
          business_unit: document.querySelector('#adminSheetBusinessUnit').value,
          owner_name: document.querySelector('#adminSheetOwnerName').value,
          owner_email: document.querySelector('#adminSheetOwnerEmail').value
        });
        form.reset();
        state.textContent =
          `${result.sheet.displayName} doğrulandı; ${result.tabs.length} sekme bulundu ve yönetici kapsamına eklendi.`;
        await refreshAdminSheets();
      });
    } catch (error) {
      state.textContent = `Sheet kaydedilemedi: ${error.message}`;
    }
  });
  document.querySelector('#adminContactForm').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const state = document.querySelector('#adminContactState');
    const contacts = document.querySelector('#adminContactEntries').value
      .split(/\r?\n/)
      .map(line => line.trim())
      .filter(Boolean)
      .map(line => {
        const parts = line.includes('|')
          ? line.split('|').map(part => part.trim())
          : line.split(',').map(part => part.trim());
        const email = parts[1] || '';
        const workAreas = parts[4]
          ? parts[4].split(';').map(area => area.trim()).filter(Boolean)
          : null;
        const temporary = parts[5]
          ? ['geçici', 'temporary', 'true'].includes(parts[5].toLocaleLowerCase('tr-TR'))
          : null;
        return {
          display_name: parts[0] || '',
          email,
          title: parts[2] || null,
          department: parts[3] || null,
          work_areas: workAreas,
          is_temporary: temporary
        };
      });
    try {
      await withSubmitSpinner(form, async () => {
        const result = await adminRequest('/api/v1/admin/contacts', 'POST', {contacts});
        form.reset();
        state.textContent = `${contacts.length} satır işlendi; ${result.contacts.length} kişi listelendi.`;
        await refreshAdminContacts();
      });
    } catch (error) {
      state.textContent = `Kişiler kaydedilemedi: ${error.message}`;
    }
  });
  document.querySelector('#refreshSystem').addEventListener('click', refreshStatus);
  document.querySelector('#generateIdeasNow').addEventListener(
    'click',
    async event => {
      const button = event.currentTarget;
      const state = document.querySelector('#generateIdeasState');
      button.disabled = true;
      state.textContent = 'Fikir üretimi kuyruğa ekleniyor...';
      try {
        const response = await fetch(
          '/api/v1/admin/work-items/idea-generation',
          {
            method: 'POST',
            headers: {'Content-Type':'application/json'},
            body: JSON.stringify({})
          }
        );
        const data = await response.json();
        if (!response.ok) {
          throw new Error(data.detail || 'Fikir üretimi başlatılamadı.');
        }
        await refreshIdeaReviewStatus();
      } catch (error) {
        state.textContent = `Fikir üretimi başlatılamadı: ${error.message}`;
        button.disabled = false;
      }
    }
  );
  document.querySelector('#routingGrid').addEventListener('change', event => {
    const row = event.target.closest('[data-period]');
    if (row) syncRoutingPrimary(row);
  });
  document.querySelector('#routingEnabled').addEventListener('change', event => {
    document.querySelector('#routingGrid').hidden = !event.target.checked;
  });
  for (const id of ['#claudeModelChoices', '#geminiModelChoices']) {
    document.querySelector(id).addEventListener('change', () => {
      renderRoutingGrid(collectRouting());
    });
  }
  document.querySelector('#saveAIProviderSettings').addEventListener(
    'click',
    saveAIProviderSettings
  );
  document.querySelector('#startSheetDiscovery').addEventListener(
    'click',
    async event => {
      const button = event.currentTarget;
      const state = document.querySelector('#sheetDiscoveryJobState');
      button.disabled = true;
      state.textContent = 'Keşif işi kuyruğa ekleniyor...';
      try {
        const aiReview = document.querySelector('#sheetDiscoveryAiReview').checked;
        const aiIntensity = document.querySelector(
          '#sheetDiscoveryAiIntensity'
        ).value;
        const item = await adminRequest(
          `/api/v1/sheet-discovery/run?ai_review=${aiReview}` +
            `&ai_intensity=${encodeURIComponent(aiIntensity)}` +
            `&full_refresh=${document.querySelector('#sheetDiscoveryFullRefresh').checked}`,
          'POST'
        );
        localStorage.setItem(SHEET_INDEX_JOB_KEY, item.jobId);
        await refreshSheetDiscoveryJobStatus();
      } catch (error) {
        button.disabled = false;
        state.textContent = `Keşif başlatılamadı: ${error.message}`;
      }
    }
  );
  document.querySelector('#refreshSheetDiscoveryJob').addEventListener(
    'click',
    async () => {
      await Promise.all([
        refreshSheetDiscoveryJobStatus(),
        refreshSheetDiscoveryOverview()
      ]);
    },
  );
  document.querySelector('#refreshMailDrafts').addEventListener(
    'click',
    refreshScheduledMailDrafts,
  );
  document.querySelector('#refreshMailRequests').addEventListener(
    'click',
    refreshMailRequestHistory,
  );
  document.querySelector('#scanMailNow').addEventListener('click', async event => {
    const button = event.currentTarget;
    const state = document.querySelector('#mailScanStatus');
    button.disabled = true;
    state.textContent = 'Postalar kontrol ediliyor ve bekleyen iletiler işleniyor...';
    try {
      const response = await fetch('/api/v1/gmail/scan', {method: 'POST'});
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.detail || 'Posta kontrolü başlatılamadı.');
      }
      if (result.requestStatus === 'already_running') {
        state.textContent = 'Posta kontrolü zaten sürüyor.';
      } else if (result.requestStatus === 'already_queued') {
        state.textContent = 'Kontrol isteği zaten sırada.';
      } else {
        const queued = result.requestStatus === 'queued'
          ? 'Mevcut iş bitince çalıştı. '
          : '';
        const processing = result.processing || {};
        if (processing.status === 'deferred') {
          state.textContent =
            `${queued}Kontrol tamamlandı; ${processing.deferredCount || 0} ` +
            'talep mesai başlangıcına/bakım bitimine kadar bekletiliyor.';
        } else {
          state.textContent =
            `${queued}Kontrol tamamlandı: ${result.internal || 0} kurum içi, ` +
            `${result.external || 0} kurum dışı yeni ileti bulundu; ` +
            `${processing.handledCount || 0} ileti işlendi, ` +
            `${processing.sentInternalCount || 0} kurum içi yanıt gönderildi, ` +
            `${processing.draftCount || 0} kurum dışı taslak oluşturuldu.`;
        }
      }
      await refreshStatus();
    } catch (error) {
      state.textContent = `Posta kontrolü başarısız: ${error.message}`;
    } finally {
      button.disabled = false;
    }
  });
  document.querySelector('#toggleMaintenance').addEventListener('click', async () => {
    const state = document.querySelector('#maintenanceState');
    try {
      const currentResponse = await fetch('/api/v1/maintenance');
      const current = await currentResponse.json();
      if (!currentResponse.ok) {
        throw new Error(current.detail || 'Bakım durumu alınamadı.');
      }
      const response = await fetch('/api/v1/maintenance/manual', {
        method: 'PUT',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify({
          enabled: !current.manualEnabled,
          message: document.querySelector('#maintenanceMessage').value
        })
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || 'Bakım modu değiştirilemedi.');
      }
      await refreshMaintenanceControls();
      await refreshPublicMaintenanceStatus();
    } catch (error) {
      state.textContent = `Bakım modu değiştirilemedi: ${error.message}`;
    }
  });
  for (const mode of ['discovery', 'idea']) {
    const buttonId = mode === 'discovery'
      ? 'toggleDiscoveryMode'
      : 'toggleIdeaMode';
    document.querySelector(`#${buttonId}`).addEventListener('click', async () => {
      const state = document.querySelector('#maintenanceState');
      try {
        const currentResponse = await fetch('/api/v1/maintenance');
        const current = await currentResponse.json();
        if (!currentResponse.ok) {
          throw new Error(current.detail || 'Mod durumu alınamadı.');
        }
        const key = mode === 'discovery'
          ? 'manualDiscoveryEnabled'
          : 'manualIdeaEnabled';
        const response = await fetch('/api/v1/maintenance/mode', {
          method: 'PUT',
          headers: {'Content-Type':'application/json'},
          body: JSON.stringify({
            mode,
            enabled: !current[key]
          })
        });
        const data = await response.json();
        if (!response.ok) {
          throw new Error(data.detail || 'Mod durumu değiştirilemedi.');
        }
        await refreshMaintenanceControls();
        await refreshPublicMaintenanceStatus();
      } catch (error) {
        state.textContent = `Mod durumu değiştirilemedi: ${error.message}`;
      }
    });
  }

  document.querySelector('#maintenanceScheduleForm').addEventListener(
    'submit',
    async event => {
      event.preventDefault();
      const form = event.currentTarget;
      const state = document.querySelector('#maintenanceState');
      try {
        await withSubmitSpinner(form, async () => {
          const start = new Date(document.querySelector('#maintenanceStart').value);
          const end = new Date(document.querySelector('#maintenanceEnd').value);
          if (
            Number.isNaN(start.getTime()) ||
            Number.isNaN(end.getTime()) ||
            end <= start
          ) {
            throw new Error('Bitiş zamanı başlangıçtan sonra olmalı.');
          }
          const response = await fetch('/api/v1/maintenance/windows', {
            method: 'POST',
            headers: {'Content-Type':'application/json'},
            body: JSON.stringify({
              starts_at: start.toISOString(),
              ends_at: end.toISOString(),
              message: document.querySelector('#maintenanceMessage').value
            })
          });
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.detail || 'Bakım zamanlanamadı.');
          }
          form.reset();
          await refreshMaintenanceControls();
          await refreshPublicMaintenanceStatus();
        });
      } catch (error) {
        state.textContent = `Bakım zamanlanamadı: ${error.message}`;
      }
    }
  );
}

function renderSafeMarkdown(element, source) {
  const text = String(source || '');
  const lines = text.split('\n');
  lines.forEach((line, lineIndex) => {
    if (lineIndex > 0) element.appendChild(document.createElement('br'));
    const parts = line.split(/(\*\*[^*]+\*\*)/g);
    for (const part of parts) {
      if (!part) continue;
      if (part.startsWith('**') && part.endsWith('**')) {
        const bold = document.createElement('strong');
        bold.textContent = part.slice(2, -2);
        element.appendChild(bold);
      } else {
        element.appendChild(document.createTextNode(part));
      }
    }
  });
}

function renderPendingContactChoice(pendingChoice) {
  if (!pendingChoice) return;
  const card = document.createElement('article');
  card.className = 'message email-draft';
  const heading = document.createElement('strong');
  heading.textContent = 'Aynı adla birden fazla kişi bulundu; seçim için numarayı yazın:';
  card.appendChild(heading);
  for (const option of pendingChoice.options) {
    const row = document.createElement('p');
    row.textContent = `${option.number}. ${option.displayName} — ${option.email}`;
    card.appendChild(row);
  }
  messages.appendChild(card);
}

function createProgressMessage() {
  const labels = [
    'İsteğinizi anlamlandırıyorum…',
    'Gerekli bilgileri kontrol ediyorum…',
    'Yanıtınızı hazırlıyorum…'
  ];
  const element = document.createElement('div');
  element.className = 'message agent-progress';
  element.setAttribute('role', 'status');
  element.setAttribute('aria-live', 'polite');
  const history = document.createElement('ol');
  history.className = 'progress-history';
  element.appendChild(history);
  let currentIndex = 0;

  const render = () => {
    history.replaceChildren();
    labels.slice(0, currentIndex + 1).forEach((label, index) => {
      const item = document.createElement('li');
      const marker = document.createElement('span');
      marker.className = 'progress-mark';
      marker.setAttribute('aria-hidden', 'true');
      if (index === currentIndex) {
        item.className = 'is-current';
        const spinner = document.createElement('span');
        spinner.className = 'progress-spinner';
        marker.appendChild(spinner);
      } else {
        marker.textContent = '✓';
      }
      const text = document.createElement('span');
      text.textContent = label;
      item.append(marker, text);
      history.appendChild(item);
    });
  };

  render();
  const timer = window.setInterval(() => {
    if (currentIndex < labels.length - 1) {
      currentIndex += 1;
      render();
      if (!userScrolledUp) scrollToLatestMessage();
    }
  }, 2400);

  return {
    element,
    finish() {
      window.clearInterval(timer);
      const current = history.lastElementChild;
      if (!current) return;
      current.classList.remove('is-current');
      current.classList.add('is-complete');
      current.querySelector('.progress-mark').textContent = '✓';
    }
  };
}

// Enter gönderir, Shift+Enter yeni satır; kutu yazdıkça büyür (en çok ~8 satır).
const INPUT_MAX_HEIGHT = 180;
function resizeInput() {
  input.style.height = 'auto';
  input.style.height = `${Math.min(input.scrollHeight, INPUT_MAX_HEIGHT)}px`;
  input.style.overflowY = input.scrollHeight > INPUT_MAX_HEIGHT ? 'auto' : 'hidden';
}
input.addEventListener('input', resizeInput);
input.addEventListener('keydown', event => {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  // requestSubmit devre dışı düğmeyi görmez: cevap beklenirken Enter mesajı ikinci kez gönderiyordu.
  if (form.querySelector('button').disabled) return;
  form.requestSubmit();
});

form.addEventListener('submit', async event => {
  event.preventDefault();
  const message = input.value.trim();
  if (!message) return;
  input.value = '';
  resizeInput();
  userScrolledUp = false;
  const submit = form.querySelector('button');
  submit.disabled = true;
  const user = document.createElement('div');
  user.className = 'message user';
  user.textContent = message;
  messages.appendChild(user);
  const progress = createProgressMessage();
  messages.appendChild(progress.element);
  scrollToLatestMessage();

  try {
    const response = await fetch('/api/v1/chat', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({message, session_id: sessionId})
    });
    const data = await response.json();
    if (data.maintenance) {
      progress.finish();
      const assistant = document.createElement('div');
      assistant.className = 'message';
      assistant.textContent = data.answer;
      messages.appendChild(assistant);
      handleNewMessage(assistant);
      return;
    }
    if (!response.ok) {
      throw new Error(data.detail || 'İstek tamamlanamadı.');
    }
    progress.finish();
    const assistant = document.createElement('div');
    assistant.className = 'message';
    if (data.answerHtml) {
      // Sunucu beyaz listeyle temizler (html_presenter); başka kaynaktan HTML buraya girmez.
      assistant.classList.add('rich');
      assistant.innerHTML = data.answerHtml;
    } else {
      renderSafeMarkdown(assistant, data.answer || 'Yanıt alınamadı.');
    }
    messages.appendChild(assistant);
    if (data.turnId && !(data.pendingEmails || []).length && !data.pendingChoice) {
      assistant.appendChild(createFeedbackControls(data.turnId));
    }
    renderPendingContactChoice(data.pendingChoice);
    handleNewMessage(messages.lastElementChild);
    if (IS_ADMIN && data.trace) {
      document.querySelector('#trace').textContent = JSON.stringify(data.trace, null, 2);
    }
    refreshEscalations();
  } catch (error) {
    console.error('Chat request failed:', error);
    progress.finish();
    const assistant = document.createElement('div');
    assistant.className = 'message';
    assistant.textContent = 'İsteğinizi şu anda tamamlayamadım. Lütfen yeniden deneyin.';
    messages.appendChild(assistant);
    handleNewMessage(assistant);
  } finally {
    submit.disabled = false;
  }
});

function createFeedbackControls(turnId) {
  const box = document.createElement('div');
  box.className = 'message-feedback';
  const state = document.createElement('span');
  state.className = 'message-feedback-state';
  state.setAttribute('role', 'status');
  const send = async (rating, note = '') => {
    const response = await fetch('/api/v1/chat/feedback', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({turnId, sessionId, rating, note})
    });
    if (!response.ok) throw new Error('Geri bildirim kaydedilemedi.');
  };
  const button = (label, title, rating) => {
    const item = document.createElement('button');
    item.type = 'button';
    item.className = 'feedback-button';
    item.textContent = label;
    item.title = title;
    item.setAttribute('aria-label', title);
    item.addEventListener('click', async () => {
      for (const other of box.querySelectorAll('.feedback-button')) other.setAttribute('aria-pressed', String(other === item));
      try {
        await send(rating);
        state.textContent = rating === 'up' ? 'Teşekkürler.' : '';
        if (rating === 'down' && !box.querySelector('.feedback-note')) box.appendChild(noteForm());
      } catch (error) {
        state.textContent = error.message;
      }
    });
    return item;
  };
  const noteForm = () => {
    const form = document.createElement('form');
    form.className = 'feedback-note';
    const input = document.createElement('input');
    input.maxLength = 300;
    input.placeholder = 'Doğrusu ne? (isteğe bağlı)';
    input.setAttribute('aria-label', 'Doğrusu ne? (isteğe bağlı)');
    const submit = document.createElement('button');
    submit.type = 'submit';
    submit.textContent = 'Gönder';
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      try {
        await send('down', input.value.trim());
        form.remove();
        state.textContent = 'Not alındı, teşekkürler.';
      } catch (error) {
        state.textContent = error.message;
      }
    });
    form.append(input, submit);
    return form;
  };
  box.append(button('👍', 'Cevap doğru ve işe yaradı', 'up'), button('👎', 'Cevap yanlış ya da işe yaramadı', 'down'), state);
  return box;
}

if (IS_ADMIN) {
  refreshStatus();
  refreshIdeaReviewStatus();
  refreshAIProviderSettings();
  refreshEscalations();
  refreshAdminManagement();
  refreshSheetDiscoveryJobStatus();
  refreshSheetDiscoveryOverview();
  refreshOperationActivity();
  for (const filterId of [
    'operationModeFilter',
    'operationRunFilter',
    'operationComponentFilter',
    'operationStatusFilter',
    'operationDateFilter',
  ]) {
    document.querySelector(`#${filterId}`)?.addEventListener(
      'change',
      refreshOperationActivity,
    );
  }
  refreshAiApiRequests();
  refreshSessionActivity();
  window.setInterval(() => {
    if (!document.hidden) {
      refreshOperationActivity();
      refreshSessionActivity();
    }
  }, 5000);
  window.setInterval(() => {
    if (!document.hidden) refreshAiApiRequests();
  }, 5000);
  window.setInterval(() => {
    if (!document.hidden) refreshMailRequestHistory();
  }, 15000);
}
refreshPublicMaintenanceStatus();

// Her sayfa açılışında (tüm kullanıcılar) karşılama: selam + kısa direktifler + tanıtılacak tablo düğmeleri.
// Sunucu yanıt vermezse index.html'deki statik karşılama kalır.
async function renderWelcome() {
  const box = messages.querySelector('.welcome');
  if (!box) return;
  try {
    const response = await fetch('/api/v1/briefing/welcome');
    if (!response.ok) return;
    const data = await response.json();
    const greeting = document.createElement('strong');
    greeting.textContent = data.greeting;
    const steps = document.createElement('ol');
    steps.className = 'welcome-steps';
    for (const text of data.directives) {
      const step = document.createElement('li');
      step.textContent = text;
      steps.appendChild(step);
    }
    box.replaceChildren(greeting, steps);
    if (data.tables && data.tables.length) {
      const chips = document.createElement('div');
      chips.className = 'welcome-tables';
      for (const table of data.tables) {
        const chip = document.createElement('button');
        chip.type = 'button';
        chip.textContent = table.briefings ? `${table.name} · ${table.briefings} not` : table.name;
        chip.addEventListener('click', () => {
          input.value = `${table.name} tablosunu tanıtmak istiyorum`;
          resizeInput();
          form.requestSubmit();
        });
        chips.appendChild(chip);
      }
      box.appendChild(chips);
    }
    renderWelcomeSuggestions(box, data);
  } catch (error) {
    console.error('Welcome could not be loaded:', error);
  }
}

// Örnek sorular: tıklayınca kutuya yazılır, gönderilmez (firma/dönem gibi kısımlar düzenlenebilir).
// Yönetici grubu sunucudan yalnızca admin isteğine gelir.
function renderWelcomeSuggestions(box, data) {
  const groups = Array.isArray(data.suggestions) ? data.suggestions : [];
  if (!groups.length) return;
  const section = document.createElement('div');
  section.className = 'welcome-suggestions';
  const title = document.createElement('strong');
  title.textContent = 'Neler sorabilirim?';
  section.appendChild(title);
  for (const group of groups) {
    const label = document.createElement('div');
    label.className = 'welcome-suggestions-label';
    label.textContent = group.title;
    const chips = document.createElement('div');
    chips.className = 'welcome-suggestion-chips';
    for (const text of group.items || []) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.textContent = text;
      chip.title = 'Kutuya yaz; düzenleyip gönderin';
      chip.addEventListener('click', () => {
        input.value = text;
        resizeInput();
        input.focus();
        input.setSelectionRange(text.length, text.length);
        input.dispatchEvent(new Event('input', {bubbles: true}));
      });
      chips.appendChild(chip);
    }
    section.append(label, chips);
  }
  if (Array.isArray(data.tips) && data.tips.length) {
    const tips = document.createElement('ul');
    tips.className = 'welcome-tips';
    for (const text of data.tips) {
      const tip = document.createElement('li');
      tip.textContent = text;
      tips.appendChild(tip);
    }
    section.appendChild(tips);
  }
  box.appendChild(section);
}
renderWelcome();

for (const id of ['#reviewPlanFeed', '#adminPlans', '#adminIdeas']) {
  const list = document.querySelector(id);
  if (list) makeAccordion(list);
}

// Kartları kolonlara yalnızca düzen değişince (sohbet aç/kapat, yeniden boyutlandırma) bir kez dağıt;
// kart içeriği büyüyünce yer değiştirmesin diye CSS columns kullanılmaz.
const adminGrid = document.querySelector('.admin-grid');
if (adminGrid) {
  const adminCards = [...adminGrid.children];
  let laidOutColumns = 0;
  function adminColumnCount() {
    if (innerWidth <= 560) return 1;
    if (innerWidth <= 980) return 2;
    return document.body.classList.contains('chat-open') ? 2 : 3;
  }
  function layoutAdminGrid() {
    const count = adminColumnCount();
    if (count === laidOutColumns) return;
    laidOutColumns = count;
    const columns = Array.from({length: count}, () => {
      const col = document.createElement('div');
      col.className = 'admin-col';
      return col;
    });
    adminGrid.replaceChildren(...columns);
    // Kartlar DOM sırasıyla (yukarıdan aşağı) yerleşir; 3 kolonda data-col sabit kolonu belirler,
    // daha az kolonda en kısa kolona konur. Kart içeriği büyüyünce yeniden dağıtım yapılmaz.
    for (const card of adminCards) {
      const fixed = count === 3 ? columns[Number(card.dataset.col)] : null;
      const target = fixed || columns.reduce((a, b) => (b.offsetHeight < a.offsetHeight ? b : a));
      target.appendChild(card);
    }
  }
  layoutAdminGrid();
  addEventListener('resize', layoutAdminGrid);
  new MutationObserver(layoutAdminGrid).observe(document.body, {attributes: true, attributeFilter: ['class']});
}
