// Kök planların admin kartları: kullanıcılar (01), şema (11), paylaşılanlar + ilişkiler (02), karar kartları (09),
// bilgi kaynakları + bağlantılar + abonelikler (06/03/07). app.js'teki adminRequest ve renderMetricTable kullanılır.
(function () {
  if (typeof IS_ADMIN === 'undefined' || !IS_ADMIN) return;
  const api = (path, method, body) => adminRequest(`/api/v1/admin${path}`, method, body);
  const box = (id) => document.querySelector(id);
  const fmt = (ts) => (ts ? new Date(ts * 1000).toLocaleString() : '-');
  const button = (label, onClick) => {
    const element = document.createElement('button');
    element.type = 'button';
    element.textContent = label;
    element.addEventListener('click', onClick);
    return element;
  };
  const say = (target, text) => { if (target) target.textContent = text; };

  async function loadPeople() {
    const target = box('#peopleList');
    const data = await api('/people');
    target.replaceChildren();
    renderMetricTable(target, 'Kişiler', ['Ad', 'Unvan', 'Durum', 'Cihaz', 'Kapsam', 'Notlar', 'Son'],
      data.people.map((p) => [p.name, p.title || '-', p.status, p.devices.join(', ') || '-',
        p.scopes.map((s) => `${s.type}:${s.label || s.value}`).join(', ') || 'pilot (tümü)',
        String(p.notes.length), fmt(p.lastSeenAt)]),
      'Henüz kişi yok.');
    renderMetricTable(target, 'Son değişiklikler', ['Grup', 'İşlem', 'Zaman', 'Durum'],
      data.audit.map((a) => [a.batchId, a.action, fmt(a.at), a.undone ? 'geri alındı' : 'uygulandı']), 'Değişiklik yok.');
    const undoable = [...new Set(data.audit.filter((a) => !a.undone && !a.batchId.startsWith('undo-')).map((a) => a.batchId))];
    for (const batchId of undoable.slice(0, 5)) {
      target.appendChild(button(`Geri al ${batchId}`, async () => {
        await api('/people/undo', 'POST', {batchId});
        loadPeople();
      }));
    }
    if (data.pilotEndMissing.length) {
      const note = document.createElement('p');
      note.className = 'usage-note';
      note.textContent = `Pilot sonu için eksik: ${data.pilotEndMissing.join('; ')}`;
      target.appendChild(note);
    }
  }

  async function loadSchema() {
    const target = box('#schemaInfo');
    const data = await api('/schema');
    target.replaceChildren();
    const latest = data.latest;
    const info = document.createElement('p');
    info.className = 'usage-note';
    info.textContent = latest
      ? `Sürüm #${latest.version} · ${latest.nodeCount} düğüm, ${latest.edgeCount} kenar · ${fmt(latest.receivedAt)} · ${latest.source}`
      : 'Şema yok.';
    target.appendChild(info);
    const wrapper = document.createElement('div');
    wrapper.className = 'usage-table-wrap';
    const table = document.createElement('table');
    table.className = 'usage-table';
    table.innerHTML = '<thead><tr><th>Kaynak</th><th>Düğüm</th><th>Durum</th><th></th></tr></thead>';
    const body = document.createElement('tbody');
    for (const binding of data.bindings) {
      const row = document.createElement('tr');
      const select = document.createElement('select');
      select.appendChild(new Option('şema dışı', ''));
      for (const node of data.nodes) select.appendChild(new Option(node.label, node.id, false, node.id === binding.nodeId));
      const cells = [binding.sourceName, null, binding.status, null];
      cells.forEach((value, index) => {
        const cell = document.createElement('td');
        if (index === 1) cell.appendChild(select);
        else if (index === 3) {
          cell.appendChild(button('Onayla', async () => {
            await api('/schema/bindings', 'POST', {spreadsheetId: binding.spreadsheetId, nodeId: select.value || null, status: 'approved'});
            loadSchema();
          }));
          cell.appendChild(button('Reddet', async () => {
            await api('/schema/bindings', 'POST', {spreadsheetId: binding.spreadsheetId, nodeId: binding.nodeId, status: 'rejected'});
            loadSchema();
          }));
        } else cell.textContent = value;
        row.appendChild(cell);
      });
      body.appendChild(row);
    }
    table.appendChild(body);
    wrapper.appendChild(table);
    target.appendChild(wrapper);
    renderMetricTable(target, 'Şema kenarlarından hipotezler', ['Tür', 'Kenar', 'Durum', 'Örtüşme'],
      data.hypotheses.map((h) => [h.kind, `${h.fromNode} → ${h.toNode} (${h.label})`, h.status,
        h.bestOverlap == null ? '-' : `%${Math.round(h.bestOverlap * 100)}`]), 'Hipotez yok.');
  }

  async function loadShared() {
    const target = box('#sharedFiles');
    const data = await api('/shared-files');
    target.replaceChildren();
    const budget = document.createElement('p');
    budget.className = 'usage-note';
    budget.textContent = `GAS bütçesi (24 sa): ${data.gasBudget.calls}/${data.gasBudget.callLimit} çağrı, `
      + `${data.gasBudget.seconds}/${data.gasBudget.secondsLimit} sn (%${Math.round(data.gasBudget.ratio * 100)}).`;
    target.appendChild(budget);
    const fresh = data.files.filter((f) => f.status === 'new');
    renderMetricTable(target, 'Yeni paylaşılanlar', ['Ad', 'Tür', 'Sahip alanı', 'Son değişiklik'],
      fresh.map((f) => [f.name, f.kind, f.ownerDomain || '-', f.lastUpdated || '-']), 'Yeni paylaşılan dosya yok (liste gece yenilenir).');
    for (const file of fresh.slice(0, 20)) {
      const line = document.createElement('div');
      line.className = 'maintenance-controls';
      const label = document.createElement('span');
      label.textContent = file.name;
      line.append(label,
        button(file.kind === 'doc' ? 'Bilgi kaynağı yap' : 'Kaydet ve tanı', async () => {
          const result = await api(`/shared-files/${file.id}/register`, 'POST', {});
          say(label, `${file.name}: ${result.onboardingJobId ? 'tanıma işi kuyrukta' : 'bilgi kaynağı eklendi'}`);
        }),
        button('Yok say', async () => { await api(`/shared-files/${file.id}/ignore`, 'POST'); loadShared(); }));
      target.appendChild(line);
    }
    renderMetricTable(target, 'Kaynak tanındı', ['Kaynak', 'Şema düğümü', 'Sekme türleri', 'İlişkiler', 'Zaman'],
      data.onboarding.map((run) => [run.displayName, run.summary.schemaNode || '-',
        Object.entries(run.summary.tabKinds || {}).map(([tab, kind]) => `${tab}: ${kind}`).join(', ') || '-',
        (run.summary.relatedSources || []).join('; ') || '-', fmt(run.createdAt)]), 'Henüz tanıma işi yok.');
    const relationsBox = box('#relationList');
    const relations = await api('/relations');
    relationsBox.replaceChildren();
    renderMetricTable(relationsBox, 'Ölçülen ilişkiler (değer dönmez)', ['A', 'B', 'Örtüşme', 'Tür', 'Köken'],
      relations.relations.slice(0, 40).map((r) => [`${r.aName}/${r.aTab} · ${r.aCol}`, `${r.bName}/${r.bTab} · ${r.bCol}`,
        r.overlapA == null ? '-' : `%${Math.round(r.overlapA * 100)} / %${Math.round(r.overlapB * 100)}`, r.kind, r.origin]),
      'Henüz ölçüm yok.');
    const proposed = relations.checks.filter((c) => c.status === 'proposed');
    for (const check of proposed.slice(0, 15)) {
      const line = document.createElement('div');
      line.className = 'maintenance-controls';
      const label = document.createElement('span');
      label.textContent = `${check.title} (örtüşme %${Math.round((check.overlap || 0) * 100)})`;
      line.append(label,
        button('Onayla', async () => { await api(`/relations/checks/${check.id}`, 'POST', {approve: true}); loadShared(); }),
        button('Reddet', async () => { await api(`/relations/checks/${check.id}`, 'POST', {approve: false}); loadShared(); }));
      relationsBox.appendChild(line);
    }
  }

  async function loadCards() {
    const target = box('#cardList');
    const data = await api('/cards');
    target.replaceChildren();
    const auto = Object.entries(data.summary.autoClosed || {}).map(([k, v]) => `${k}: ${v}`).join(', ') || 'yok';
    const note = document.createElement('p');
    note.className = 'usage-note';
    note.textContent = `Son 24 saatte kendiliğinden kapanan: ${auto}. Açık kart: ${data.summary.openCards}.`;
    target.appendChild(note);
    const recipes = (await api('/recipes')).recipes;
    const counts = recipes.reduce((acc, r) => ({...acc, [r.status]: (acc[r.status] || 0) + 1}), {});
    renderMetricTable(target, `Sorgu tarifleri (Kök 12) · doğrulanmış ${counts.verified || 0}, boş ${counts.empty || 0}, `
      + `başarısız ${counts.failed || 0}, bayat ${counts.stale || 0}`, ['Kaynak / sekme', 'Soru', 'Durum'],
      recipes.slice(0, 60).map((r) => [`${r.sourceName} / ${r.sheetName}`, r.question,
        r.status + (r.matchedRows != null ? ` · ${r.matchedRows} satır` : '')]), 'Henüz tarif yok (gece üretilir).');
    for (const card of data.cards) {
      const item = document.createElement('div');
      item.className = 'management-form';
      const title = document.createElement('p');
      title.textContent = `${card.title} — ${card.kind} · ${card.rootPlan || '-'} · sinyal ${card.signalCount}`;
      const summary = document.createElement('p');
      summary.className = 'usage-note';
      summary.textContent = card.summary;
      const actions = document.createElement('div');
      actions.className = 'maintenance-controls';
      for (const [label, decision] of [['Notu güncelle', 'update_note'], ['Denetime ekle', 'add_check'],
        ['Beklenen davranış', 'expected'], ['Yok say', 'ignore'], ['Tamamlandı', 'done']]) {
        actions.appendChild(button(label, async () => { await api(`/cards/${card.cardId}`, 'POST', {decision}); loadCards(); }));
      }
      item.append(title, summary, actions);
      target.appendChild(item);
    }
  }

  async function loadKnowledge() {
    const target = box('#knowledgeInfo');
    const [kb, links, subs] = await Promise.all([api('/kb/sources'), api('/catalog/links'), api('/subscriptions')]);
    target.replaceChildren();
    renderMetricTable(target, 'Bilgi kaynakları', ['Kaynak', 'Tür', 'Güven', 'Parça', 'İndeks'],
      kb.sources.map((s) => [`${s.title}${s.sheetName ? ' / ' + s.sheetName : ''}`, s.kind,
        s.trust === 'legacy' ? 'eski olabilir' : 'güncel', String(s.chunks), fmt(s.indexedAt)]), 'Bilgi kaynağı yok.');
    for (const source of kb.sources.filter((s) => s.trust === 'legacy').slice(0, 10)) {
      target.appendChild(button(`Güncel işaretle: ${source.sheetName || source.title}`, async () => {
        await api(`/kb/sources/${source.id}/trust`, 'POST', {trust: 'current'});
        loadKnowledge();
      }));
    }
    renderMetricTable(target, 'Toplantı karar ve eylemleri', ['Toplantı', 'Tür', 'Metin', 'Sorumlu', 'Termin', 'Durum'],
      kb.meetings.map((m) => [m.tab, m.kind, m.text, m.owner, m.due || '-', m.status]), 'Henüz çıkarılmadı.');
    renderMetricTable(target, 'Bağlantılar', ['Başlık', 'Tür', 'Ön doldurma'],
      links.links.map((l) => [l.title, l.kind, Object.keys(l.prefillFields).join(', ') || '-']), 'Bağlantı yok.');
    renderMetricTable(target, 'Abonelikler', ['E-posta', 'Denetim', 'Proje', 'Sıklık', 'Köken'],
      subs.subscriptions.map((s) => [s.email, s.checkId, s.project || 'tümü', s.cadence, s.origin]), 'Abonelik yok.');
  }

  const loaders = {people: loadPeople, schema: loadSchema, shared: loadShared, cards: loadCards, knowledge: loadKnowledge};
  document.querySelectorAll('.root-disclosure').forEach((element) => {
    element.addEventListener('toggle', () => {
      if (!element.open) return;
      loaders[element.dataset.loader]().catch((error) => {
        const target = element.querySelector('[id$="List"], [id$="Info"], [id$="Files"]');
        say(target, `Yüklenemedi: ${error.message}`);
      });
    });
  });

  box('#peopleNlForm')?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const state = box('#peopleNlState');
    say(state, 'Uygulanıyor…');
    try {
      const result = await api('/people/nl', 'POST', {text: box('#peopleNlText').value});
      say(state, result.answer || 'Tamam');
      loadPeople();
    } catch (error) { say(state, error.message); }
  });
  box('#schemaForm')?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const state = box('#schemaState');
    try {
      const result = await api('/schema', 'POST', {schema: box('#schemaJson').value});
      const diff = result.diff || {};
      say(state, result.created
        ? `Yeni sürüm #${result.version}: +${(diff.addedNodes || []).length}/−${(diff.removedNodes || []).length} düğüm, `
          + `+${(diff.addedEdges || []).length}/−${(diff.removedEdges || []).length} kenar.`
        : 'Şema aynı; yeni sürüm açılmadı.');
      loadSchema();
    } catch (error) { say(state, error.message); }
  });
  box('#linkForm')?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const fields = {};
    for (const pair of box('#linkFields').value.split(',').map((p) => p.trim()).filter(Boolean)) {
      const [name, entry] = pair.split('=').map((p) => p.trim());
      if (name && entry) fields[name] = entry;
    }
    try {
      await api('/catalog/links', 'POST', {title: box('#linkTitle').value, url: box('#linkUrl').value,
        kind: box('#linkUrl').value.includes('/forms/') ? 'form' : 'screen', prefillFields: fields});
      say(box('#linkState'), 'Eklendi.');
      loadKnowledge();
    } catch (error) { say(box('#linkState'), error.message); }
  });
  box('#subscriptionForm')?.addEventListener('submit', async (event) => {
    event.preventDefault();
    try {
      await api('/subscriptions', 'POST', {email: box('#subEmail').value, checkId: box('#subCheck').value,
        project: box('#subProject').value});
      say(box('#subState'), 'Eklendi.');
      loadKnowledge();
    } catch (error) { say(box('#subState'), error.message); }
  });
})();
