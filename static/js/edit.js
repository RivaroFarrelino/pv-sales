(() => {
  const { $, $$, esc, icon, api, upload, compress, toast, sheet, confirmSheet, lightbox, rp, fdate, toLocalInput, parseRp, fmtInputRp, debounce, readJSON, flagsHtml } = PV;
  const D = readJSON('data');
  const claim = D.claim;
  const CATS = D.categories;
  const state = new Map();
  const order = [];
  let tmpSeq = 0;
  let pollTimer = null;
  const queue = [];
  let active = 0;
  const MAX_PAR = 3;

  D.receipts.forEach((r) => { state.set(r.id, r); order.push(r.id); });

  const tiles = $('#tiles');
  const addTile = $('#addTile');
  const fileIn = $('#file');

  const SHORT = { dup: 'Duplikat', was_rejected: 'Pernah ditolak', etoll: 'Cek tol', future: 'Tanggal salah', no_amount: 'Isi nominal', no_date: 'Isi tanggal', old: 'Struk lama', not_receipt: 'Bukan struk?', blur: 'Foto buram', handwritten: 'Nota manual', edited_photo: 'Cek editan', fuel_math: 'Cek BBM' };
  const short = (code) => SHORT[code] || SHORT[Object.keys(SHORT).find((k) => code.startsWith(k))] || 'Perlu dicek';
  const busy = (r) => r._local || r.ocr_status === 'pending' || r.ocr_status === 'processing';

  function tileHtml(r) {
    const img = r._preview || r.thumb;
    if (busy(r)) {
      const lbl = r._local ? (r._progress >= 1 ? 'Memproses' : `Mengunggah ${Math.round((r._progress || 0) * 100)}%`) : 'Membaca struk';
      return `<div class="img"><img src="${esc(img)}" alt=""><div class="busy"><span class="lbl">${lbl}</span></div></div><div class="info"><div class="skel skl" style="width:80%"></div><div class="skel skl" style="width:50%;margin-top:6px"></div><div class="skel skl" style="width:40%;margin-top:8px"></div></div>`;
    }
    const top = (r.flags || []).find((f) => f.level === 'block' || f.level === 'warn');
    const flag = top ? `<span class="fl ${top.level}">${icon('alert')}${esc(short(top.code))}</span>` : '';
    const sub = [r.category_label, fdate(r.trx_datetime)].filter(Boolean).join(' · ');
    return `<div class="img"><img src="${esc(img)}" alt="" loading="lazy"></div><div class="info"><b>${esc(r.title || 'Isi detail struk')}</b><small>${esc(sub || 'Tanggal belum diisi')}</small><span class="amt num">${rp(r.amount)}</span>${flag}</div>`;
  }

  function render() {
    const keep = new Set(order.map(String));
    $$('.tile', tiles).forEach((el) => { if (!keep.has(el.dataset.id)) el.remove(); });
    let prev = addTile;
    order.forEach((id) => {
      const r = state.get(id);
      let el = tiles.querySelector(`.tile[data-id="${id}"]`);
      const html = tileHtml(r);
      if (!el) {
        el = document.createElement('div');
        el.className = 'tile fade-in';
        el.dataset.id = id;
        el.addEventListener('click', () => openReceipt(id));
      }
      if (el._html !== html) { el.innerHTML = html; el._html = html; }
      el.classList.toggle('block', !busy(r) && r.flag_level === 'block');
      if (prev.nextSibling !== el) prev.after(el);
      prev = el;
    });
    const list = order.map((id) => state.get(id));
    const total = list.reduce((s, r) => s + (Number(r.amount) || 0), 0);
    $('#total').textContent = rp(total);
    $('#count').textContent = list.length ? `· ${list.length}` : '';
    const nBusy = list.filter(busy).length;
    const nBlock = list.filter((r) => !busy(r) && r.flag_level === 'block').length;
    $('#sumLabel').textContent = nBusy ? `Membaca ${nBusy} struk…` : nBlock ? `${nBlock} struk bermasalah` : `${list.length} struk`;
    $('#sumLabel').className = nBlock && !nBusy ? 't-red' : '';
    const btn = $('#submit');
    btn.disabled = !list.length || nBusy > 0;
    addTile.classList.toggle('hidden', list.length >= D.max);
  }

  function schedulePoll() {
    const need = order.some((id) => { const r = state.get(id); return !r._local && busy(r); });
    clearTimeout(pollTimer);
    if (need) pollTimer = setTimeout(poll, 1300);
  }

  async function poll() {
    try {
      const { receipts } = await api('GET', `/api/claims/${claim.id}/receipts`);
      const server = new Map(receipts.map((r) => [r.id, r]));
      order.forEach((id) => {
        const r = state.get(id);
        if (r._local) return;
        const s = server.get(id);
        if (s) state.set(id, s);
      });
      render();
    } catch (e) { console.warn('[PV] poll', e); }
    schedulePoll();
  }

  function addFiles(files) {
    const imgs = [...files].filter((f) => f.type.startsWith('image/') || /\.(heic|heif|jpe?g|png|webp)$/i.test(f.name));
    if (!imgs.length) return;
    const room = D.max - order.length;
    if (imgs.length > room) toast(`Maksimal ${D.max} struk per klaim.`, 'err');
    imgs.slice(0, Math.max(0, room)).forEach((f) => {
      const tid = `t${++tmpSeq}`;
      state.set(tid, { id: tid, _local: true, _progress: 0, _preview: URL.createObjectURL(f) });
      order.push(tid);
      queue.push({ tid, file: f });
    });
    render();
    pump();
  }

  function pump() {
    while (active < MAX_PAR && queue.length) {
      const job = queue.shift();
      active++;
      runJob(job).finally(() => { active--; pump(); });
    }
  }

  async function runJob({ tid, file }) {
    const t0 = performance.now();
    try {
      const blob = await compress(file);
      const { receipt } = await upload(`/api/claims/${claim.id}/receipts`, blob, (file.name || 'struk').replace(/\.\w+$/, '') + '.jpg', (p) => {
        const r = state.get(tid);
        if (r) { r._progress = p; render(); }
      });
      const idx = order.indexOf(tid);
      const local = state.get(tid);
      state.delete(tid);
      if (idx >= 0) order[idx] = receipt.id;
      receipt._preview = local && local._preview;
      state.set(receipt.id, receipt);
      console.debug('[PV] uploaded', receipt.id, Math.round(performance.now() - t0) + 'ms', Math.round(blob.size / 1024) + 'KB');
      render();
      schedulePoll();
    } catch (e) {
      const idx = order.indexOf(tid);
      if (idx >= 0) order.splice(idx, 1);
      state.delete(tid);
      render();
      toast(e.message || 'Upload gagal.', 'err');
    }
  }

  fileIn.addEventListener('change', () => { addFiles(fileIn.files); fileIn.value = ''; });
  addTile.addEventListener('click', (e) => {
    if (matchMedia('(pointer: coarse)').matches) { e.preventDefault(); location.href = `/foto?claim=${claim.id}`; }
  });
  ['dragenter', 'dragover'].forEach((ev) => document.addEventListener(ev, (e) => { if (e.dataTransfer?.types?.includes('Files')) { e.preventDefault(); addTile.classList.add('drop-hint'); } }));
  ['dragleave', 'drop'].forEach((ev) => document.addEventListener(ev, () => addTile.classList.remove('drop-hint')));
  document.addEventListener('drop', (e) => { if (e.dataTransfer?.files?.length) { e.preventDefault(); addFiles(e.dataTransfer.files); } });
  document.addEventListener('paste', (e) => {
    const fs = [...(e.clipboardData?.items || [])].filter((i) => i.kind === 'file').map((i) => i.getAsFile()).filter(Boolean);
    if (fs.length) addFiles(fs);
  });

  function etollHtml(rows) {
    if (!rows || !rows.length) return '';
    return `<div class="field"><span class="label">Rincian tol</span><div class="etoll">${rows.map((x) => `<div class="etoll-row"><span class="tm">${esc(PV.ftime(x.datetime) || '—')}</span><span class="g">${esc(x.gate || '—')}<small>${esc([x.kind, fdate(x.datetime, false)].filter(Boolean).join(' · '))}</small></span><span class="num">${x.amount != null ? rp(x.amount) : ''}</span></div>`).join('')}</div></div>`;
  }

  function openReceipt(id) {
    const r = state.get(id);
    if (!r) return;
    if (busy(r)) { toast('Struk masih dibaca, sebentar ya.'); return; }
    const chips = Object.entries(CATS).map(([k, v]) => `<button type="button" class="chip ${k === r.category ? 'on' : ''}" data-cat="${k}">${esc(v)}</button>`).join('');
    const s = sheet({
      title: 'Detail struk',
      size: 'lg',
      body: `<div class="sheet-split">
        <div class="sheet-photo" data-zoom><img src="${esc(r.full)}" alt=""></div>
        <div class="stack">
          ${flagsHtml(r.flags, ['block', 'warn'])}
          <div class="field"><span class="label">Kategori</span><div class="chips">${chips}</div></div>
          <div class="field"><label>Judul</label><input class="input" data-k="title" value="${esc(r.title || '')}" maxlength="150"></div>
          <div class="field"><label>Nominal</label><div class="input-wrap"><span class="prefix">Rp</span><input class="input has-prefix num" data-k="amount" inputmode="numeric" value="${r.amount != null ? Math.round(r.amount).toLocaleString('id-ID') : ''}"></div></div>
          <div class="field"><label>Tanggal & jam</label><input class="input" type="datetime-local" data-k="trx_datetime" value="${esc(toLocalInput(r.trx_datetime))}"></div>
          <div class="field"><label>No. struk</label><input class="input" data-k="receipt_no" value="${esc(r.receipt_no || '')}" maxlength="80"></div>
          ${etollHtml(r.etoll)}
          <div class="field"><label>Catatan</label><input class="input" data-k="note" value="${esc(r.note || '')}" maxlength="300"></div>
          ${flagsHtml(r.flags, ['info'])}
        </div></div>`,
      foot: `<button class="btn btn-danger" data-del style="flex:0 0 auto">${icon('trash')}Hapus</button><button class="btn" data-close>Batal</button><button class="btn btn-primary" data-save>Simpan</button>`,
    });
    let cat = r.category;
    $('[data-zoom]', s.el).addEventListener('click', () => lightbox(r.full));
    $$('[data-cat]', s.el).forEach((b) => b.addEventListener('click', () => {
      cat = b.dataset.cat;
      $$('[data-cat]', s.el).forEach((x) => x.classList.toggle('on', x === b));
    }));
    fmtInputRp($('[data-k="amount"]', s.el));
    $('[data-save]', s.el).addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      const v = (k) => $(`[data-k="${k}"]`, s.el).value;
      const body = { title: v('title'), amount: parseRp(v('amount')), trx_datetime: v('trx_datetime'), receipt_no: v('receipt_no'), note: v('note'), category: cat || 'lainnya' };
      if (!body.amount) { $('[data-k="amount"]', s.el).classList.add('err'); toast('Isi nominal.', 'err'); return; }
      if (!body.trx_datetime) { $('[data-k="trx_datetime"]', s.el).classList.add('err'); toast('Isi tanggal.', 'err'); return; }
      btn.classList.add('loading');
      try {
        const { receipt } = await api('PATCH', `/api/receipts/${id}`, body);
        receipt._preview = r._preview;
        state.set(id, receipt);
        render();
        s.close();
        const blk = (receipt.flags || []).find((f) => f.level === 'block');
        toast(blk ? blk.msg : 'Tersimpan', blk ? 'err' : 'ok');
      } catch (e) { toast(e.message, 'err'); btn.classList.remove('loading'); }
    });
    $('[data-del]', s.el).addEventListener('click', async () => {
      const ok = await confirmSheet({ title: 'Hapus struk ini?', ok: 'Hapus', danger: true });
      if (!ok) return;
      try {
        const res = await api('DELETE', `/api/receipts/${id}`);
        order.splice(order.indexOf(id), 1);
        state.delete(id);
        (res.receipts || []).forEach((x) => { if (state.has(x.id)) state.set(x.id, Object.assign(x, { _preview: state.get(x.id)._preview })); });
        render();
        s.close();
      } catch (e) { toast(e.message, 'err'); }
    });
  }

  const saveField = debounce(async (body) => {
    try {
      const { claim: c } = await api('PATCH', `/api/claims/${claim.id}`, body);
      Object.assign(claim, c);
      if (body.project_code !== undefined && c.project_name && !$('#pname').value) $('#pname').value = c.project_name;
    } catch (e) { toast(e.message, 'err'); }
  }, 350);

  $$('[data-f]').forEach((el) => {
    if (el.id === 'pcode') return;
    el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', () => saveField({ [el.dataset.f]: el.value }));
  });

  const pcode = $('#pcode');
  const plist = $('#plist');
  let pItems = [];
  let pIdx = -1;
  const showList = (items) => {
    pItems = items; pIdx = -1;
    if (!items.length) { plist.classList.add('hidden'); return; }
    plist.innerHTML = items.map((p, i) => `<div class="combo-item" data-i="${i}"><b>${esc(p.code)}</b><span>${esc(p.name)}</span></div>`).join('');
    plist.classList.remove('hidden');
  };
  const pick = (p) => {
    pcode.value = p.code;
    $('#pname').value = p.name;
    plist.classList.add('hidden');
    saveField({ project_code: p.code, project_name: p.name });
  };
  const search = debounce(async () => {
    const q = pcode.value.trim();
    if (!D.has_projects) return;
    try {
      const brand = $('#brand')?.value || '';
      const { items } = await api('GET', `/api/master/projects?q=${encodeURIComponent(q)}&brand=${encodeURIComponent(brand)}`);
      if (document.activeElement === pcode) showList(items);
    } catch (e) { console.warn('[PV] project search', e); }
  }, 180);
  pcode.addEventListener('input', () => { search(); if (!D.has_projects) saveField({ project_code: pcode.value }); });
  pcode.addEventListener('focus', search);
  pcode.addEventListener('blur', () => setTimeout(() => {
    plist.classList.add('hidden');
    if (D.has_projects && pcode.value !== (claim.project_code || '')) {
      const exact = pItems.find((p) => p.code.toLowerCase() === pcode.value.trim().toLowerCase());
      if (exact) pick(exact); else saveField({ project_code: pcode.value.trim(), project_name: $('#pname').value });
    }
  }, 160));
  pcode.addEventListener('keydown', (e) => {
    if (plist.classList.contains('hidden')) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      pIdx = Math.max(0, Math.min(pItems.length - 1, pIdx + (e.key === 'ArrowDown' ? 1 : -1)));
      $$('.combo-item', plist).forEach((x, i) => x.classList.toggle('on', i === pIdx));
    } else if (e.key === 'Enter' && pIdx >= 0) { e.preventDefault(); pick(pItems[pIdx]); }
  });
  plist.addEventListener('mousedown', (e) => {
    const it = e.target.closest('.combo-item');
    if (it) { e.preventDefault(); pick(pItems[+it.dataset.i]); }
  });

  $('#submit').addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    const missing = [];
    if (!$('#brand').value) missing.push('#brand');
    if (!pcode.value.trim()) missing.push('#pcode');
    if (!$('#dept').value) missing.push('#dept');
    $$('#form .input, #form .select').forEach((x) => x.classList.remove('err'));
    if (missing.length) {
      missing.forEach((s) => $(s).classList.add('err'));
      $(missing[0]).focus();
      toast('Lengkapi brand, project & dept.', 'err');
      return;
    }
    btn.classList.add('loading');
    try {
      await api('PATCH', `/api/claims/${claim.id}`, { brand_code: $('#brand').value, dept_code: $('#dept').value, project_code: pcode.value.trim(), project_name: $('#pname').value });
      const res = await api('POST', `/api/claims/${claim.id}/submit`);
      location.href = res.redirect + '?ok=sent';
    } catch (e) {
      btn.classList.remove('loading');
      if (e.status === 422 && e.data?.issues?.length) {
        sheet({ title: e.message, body: `<div class="flags">${e.data.issues.map((x) => `<div class="flagline block">${icon('alert')}<span>${esc(x)}</span></div>`).join('')}</div>`, foot: '<button class="btn btn-primary" data-close>Oke</button>' });
        if (e.data.blocked?.length) poll();
      } else toast(e.message, 'err');
    }
  });

  const del = $('#delDraft');
  del && del.addEventListener('click', async () => {
    const ok = await confirmSheet({ title: 'Hapus draft ini?', text: 'Semua foto di draft ini ikut terhapus.', ok: 'Hapus', danger: true });
    if (!ok) return;
    try { await api('DELETE', `/api/claims/${claim.id}`); location.href = '/'; } catch (e) { toast(e.message, 'err'); }
  });

  window.addEventListener('beforeunload', (e) => {
    if (queue.length || active) { e.preventDefault(); e.returnValue = ''; }
  });

  render();
  schedulePoll();
})();