(() => {
  const { $, esc, api, upload, compress, toast, lightbox, rp, fdate, toLocalInput, parseRp, fmtInputRp, readJSON, flagsHtml } = PV;
  const D = readJSON('data');
  const CATS = D.categories;
  const cam = $('#cam');
  const video = $('#video');
  const frozen = $('#frozen');
  const scanline = $('#scanline');
  const prog = $('#prog');
  const result = $('#result');
  const items = new Map();
  const order = [];
  let stream = null;
  let track = null;
  let torchOn = false;
  let focusId = null;
  let shownId = null;
  let seq = 0;
  let pollTimer = null;
  let uploading = 0;
  let editMode = false;

  D.receipts.forEach((r) => {
    items.set(r.id, { id: r.id, receipt: r, preview: r.thumb, status: r.ocr_status === 'done' || r.ocr_status === 'failed' ? 'done' : 'scanning', progress: 1 });
    order.push(r.id);
  });

  const isBusy = (it) => it.status === 'uploading' || it.status === 'scanning';

  async function startCamera() {
    $('#fallback').classList.add('hidden');
    if (!navigator.mediaDevices?.getUserMedia) return fallback('Browser ini tidak mendukung kamera langsung.');
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1440 } },
      });
      video.srcObject = stream;
      await video.play().catch(() => {});
      track = stream.getVideoTracks()[0];
      const caps = track.getCapabilities ? track.getCapabilities() : {};
      $('#torch').disabled = !caps.torch;
      console.debug('[PV cam] started', track.getSettings ? track.getSettings() : {});
    } catch (e) {
      console.warn('[PV cam] getUserMedia failed', e.name, e.message);
      fallback(e.name === 'NotAllowedError' ? 'Akses kamera ditolak. Izinkan kamera di pengaturan browser, atau foto pakai kamera HP.' : 'Kamera tidak tersedia. Foto pakai kamera HP atau pilih dari galeri.');
    }
  }

  function stopCamera() {
    if (stream) stream.getTracks().forEach((t) => t.stop());
    stream = null;
    track = null;
    torchOn = false;
    $('#torch').classList.remove('on');
  }

  function fallback(msg) {
    stopCamera();
    $('#fbMsg').textContent = msg;
    $('#fallback').classList.remove('hidden');
  }

  $('#retry').addEventListener('click', startCamera);
  $('#torch').addEventListener('click', async () => {
    if (!track) return;
    try {
      torchOn = !torchOn;
      await track.applyConstraints({ advanced: [{ torch: torchOn }] });
      $('#torch').classList.toggle('on', torchOn);
    } catch (e) { console.warn('[PV cam] torch', e); }
  });

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stopCamera();
    else if ($('#fallback').classList.contains('hidden')) startCamera();
  });

  function grab() {
    const w = video.videoWidth, h = video.videoHeight;
    if (!w || !h) return Promise.resolve(null);
    const s = Math.min(1, 1600 / Math.max(w, h));
    const c = document.createElement('canvas');
    c.width = Math.round(w * s);
    c.height = Math.round(h * s);
    c.getContext('2d').drawImage(video, 0, 0, c.width, c.height);
    return new Promise((r) => c.toBlob(r, 'image/jpeg', 0.86));
  }

  function flash() {
    const f = $('#flash');
    f.classList.remove('go');
    void f.offsetWidth;
    f.classList.add('go');
    if (navigator.vibrate) navigator.vibrate(15);
  }

  $('#shutter').addEventListener('click', async () => {
    if (!stream) return $('#nativeCam').click();
    if (order.length >= D.max) return toast(`Maksimal ${D.max} struk per klaim.`, 'err');
    flash();
    const blob = await grab();
    if (!blob) return toast('Kamera belum siap, coba lagi.', 'err');
    addBlob(blob, 'kamera.jpg');
  });

  const onFiles = (input) => {
    const files = [...input.files].filter((f) => f.type.startsWith('image/') || /\.(heic|heif|jpe?g|png|webp)$/i.test(f.name));
    input.value = '';
    const room = D.max - order.length;
    if (files.length > room) toast(`Maksimal ${D.max} struk per klaim.`, 'err');
    files.slice(0, Math.max(0, room)).forEach((f, i) => addFile(f, i === files.length - 1));
  };
  $('#gallery').addEventListener('change', (e) => onFiles(e.target));
  $('#nativeCam').addEventListener('change', (e) => onFiles(e.target));

  async function addFile(file, focus) {
    const blob = await compress(file);
    addBlob(blob, (file.name || 'struk').replace(/\.\w+$/, '') + '.jpg', focus);
  }

  function addBlob(blob, name, focus = true) {
    const id = `t${++seq}`;
    const it = { id, status: 'uploading', progress: 0, preview: URL.createObjectURL(blob), started: performance.now() };
    items.set(id, it);
    order.push(id);
    if (focus) setFocus(id);
    render();
    uploading++;
    upload(`/api/claims/${D.cid}/receipts`, blob, name, (p) => { it.progress = Math.min(0.3, p * 0.3); paint(); })
      .then(({ receipt }) => {
        items.delete(id);
        const nit = Object.assign(it, { id: receipt.id, receipt, status: receipt.ocr_status === 'done' || receipt.ocr_status === 'failed' ? 'done' : 'scanning', progress: 0.3, upAt: performance.now() });
        items.set(receipt.id, nit);
        order[order.indexOf(id)] = receipt.id;
        if (focusId === id) focusId = receipt.id;
        if (shownId === id) shownId = receipt.id;
        console.debug('[PV cam] uploaded', receipt.id, Math.round(performance.now() - it.started) + 'ms', Math.round(blob.size / 1024) + 'KB');
        render();
        schedulePoll();
      })
      .catch((e) => {
        items.delete(id);
        order.splice(order.indexOf(id), 1);
        if (focusId === id) clearFocus();
        render();
        toast(e.message || 'Upload gagal.', 'err');
      })
      .finally(() => { uploading--; });
  }

  function setFocus(id) {
    focusId = id;
    const it = items.get(id);
    frozen.src = it.preview;
    frozen.classList.remove('hidden');
    cam.classList.add('scanning');
    scanline.classList.remove('hidden');
    prog.classList.add('show');
    paint();
  }

  function clearFocus() {
    focusId = null;
    frozen.classList.add('hidden');
    cam.classList.remove('scanning');
    scanline.classList.add('hidden');
    prog.classList.remove('show');
  }

  function paint() {
    if (!focusId) return;
    const it = items.get(focusId);
    if (!it) return;
    let p = it.progress || 0;
    if (it.status === 'scanning') {
      const t = (performance.now() - (it.upAt || performance.now())) / 1000;
      p = 0.3 + 0.65 * (1 - Math.exp(-t / 3.2));
    }
    if (it.status === 'done') p = 1;
    const pct = Math.round(p * 100);
    $('#progBar').style.width = pct + '%';
    prog.classList.toggle('done', it.status === 'done');
    $('#progTxt').textContent = it.status === 'uploading' ? `Mengunggah ${pct}%` : it.status === 'done' ? 'Selesai 100%' : `Memindai ${pct}%`;
  }

  setInterval(() => { if (focusId && isBusy(items.get(focusId) || {})) paint(); }, 200);

  function thumbState(it) {
    if (isBusy(it)) return '<div class="st"><span class="spin"></span></div>';
    const lv = it.receipt?.flag_level;
    return `<div class="st ${lv === 'block' ? 'block' : lv === 'warn' ? 'warn' : 'ok'}"></div>`;
  }

  function render() {
    $('#thumbs').innerHTML = order.map((id) => {
      const it = items.get(id);
      return `<button class="tcap" data-id="${id}"><img src="${esc(it.preview)}" alt="">${thumbState(it)}</button>`;
    }).join('');
    $('#thumbs').scrollLeft = 99999;
    const n = order.length;
    $('#count').textContent = n;
    $('#count').classList.toggle('hidden', !n);
    $('#done').classList.toggle('ready', n > 0);
    const last = order.length ? items.get(order[order.length - 1]) : null;
    const gt = $('#galThumb');
    if (last) gt.style.backgroundImage = `url("${last.preview}")`;
    if (shownId && items.has(shownId) && !editMode) drawResult();
  }

  $('#thumbs').addEventListener('click', (e) => {
    const b = e.target.closest('.tcap');
    if (!b) return;
    const id = /^\d+$/.test(b.dataset.id) ? +b.dataset.id : b.dataset.id;
    openResult(id);
  });

  function schedulePoll() {
    clearTimeout(pollTimer);
    const need = order.some((id) => items.get(id).status === 'scanning');
    if (need) pollTimer = setTimeout(poll, 1000);
  }

  async function poll() {
    try {
      const { receipts } = await api('GET', `/api/claims/${D.cid}/receipts`);
      receipts.forEach((r) => {
        const it = items.get(r.id);
        if (!it) return;
        const wasBusy = it.status === 'scanning';
        it.receipt = r;
        if (r.ocr_status === 'done' || r.ocr_status === 'failed') it.status = 'done';
        if (wasBusy && it.status === 'done') {
          console.debug('[PV cam] scanned', r.id, Math.round(performance.now() - it.started) + 'ms total');
          if (focusId === r.id) {
            paint();
            setTimeout(() => { if (focusId === r.id) openResult(r.id); }, 350);
          }
        }
      });
      render();
    } catch (e) { console.warn('[PV cam] poll', e); }
    schedulePoll();
  }

  function row(label, value, cls = '') {
    const empty = value === null || value === undefined || value === '';
    return `<div class="rs-row ${cls}"><span>${label}</span><b class="${empty ? 'na' : ''}">${empty ? '—' : esc(value)}</b></div>`;
  }

  function drawResult() {
    const it = items.get(shownId);
    if (!it) return closeResult();
    const r = it.receipt;
    const photo = `<div class="rs-photo" data-zoom><img src="${esc(r ? r.full : it.preview)}" alt=""></div>`;
    if (!r || isBusy(it)) {
      $('#rsBody').innerHTML = `${photo}<div class="rs-wait"><span class="spin"></span>Membaca struk…</div>`;
      $('#rsFoot').innerHTML = `<button class="btn btn-primary" data-act="next">Foto lagi</button>`;
      return;
    }
    if (editMode) return;
    $('#rsBody').innerHTML = `${photo}
      <div class="rs-rows">
        ${row('Judul', r.title)}
        ${row('Merchant', r.merchant)}
        ${row('Kategori', r.category_label)}
        ${row('Tanggal', fdate(r.trx_datetime))}
        ${row('No. struk', r.receipt_no)}
        ${row('Catatan', r.note)}
        ${row('Nominal', r.amount != null ? rp(r.amount) : '', 'big')}
      </div>
      ${r.ocr_status === 'failed' ? `<div class="rs-flags">${flagsHtml([{ level: 'warn', msg: r.ocr_error || 'Struk tidak terbaca, isi manual.' }])}</div>` : ''}
      <div class="rs-flags">${flagsHtml(r.flags, ['block', 'warn'])}</div>`;
    $('#rsFoot').innerHTML = `<button class="btn" data-act="edit"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg>Edit</button><button class="btn btn-primary" data-act="next"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 8.5A2.5 2.5 0 0 1 6.5 6h1.3l1.4-2h5.6l1.4 2h1.3A2.5 2.5 0 0 1 20 8.5v9a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 17.5z"/><circle cx="12" cy="13" r="3.5"/></svg>Foto lagi</button>`;
  }

  function drawEdit() {
    const it = items.get(shownId);
    const r = it.receipt;
    editMode = true;
    $('#rsBody').innerHTML = `<div class="rs-form">
      <div class="field"><label>Kategori</label><select class="select" data-k="category">${Object.entries(CATS).map(([k, v]) => `<option value="${k}" ${k === r.category ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div>
      <div class="field"><label>Judul</label><input class="input" data-k="title" value="${esc(r.title || '')}" maxlength="150"></div>
      <div class="field"><label>Merchant</label><input class="input" data-k="merchant" value="${esc(r.merchant || '')}" maxlength="150"></div>
      <div class="field"><label>Nominal</label><div class="input-wrap"><span class="prefix">Rp</span><input class="input num" data-k="amount" inputmode="numeric" value="${r.amount != null ? Math.round(r.amount).toLocaleString('id-ID') : ''}"></div></div>
      <div class="field"><label>Tanggal & jam</label><input class="input" type="datetime-local" data-k="trx_datetime" value="${esc(toLocalInput(r.trx_datetime))}"></div>
      <div class="field"><label>No. struk</label><input class="input" data-k="receipt_no" value="${esc(r.receipt_no || '')}" maxlength="80"></div>
      <div class="field"><label>Catatan</label><input class="input" data-k="note" value="${esc(r.note || '')}" maxlength="300"></div>
    </div>`;
    fmtInputRp($('[data-k="amount"]', result));
    $('#rsFoot').innerHTML = `<button class="btn btn-danger" data-act="del" style="flex:0 0 auto" aria-label="Hapus"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg></button><button class="btn" data-act="cancel">Batal</button><button class="btn btn-primary" data-act="save">Simpan</button>`;
  }

  async function save(btn) {
    const v = (k) => $(`[data-k="${k}"]`, result).value;
    const body = { category: v('category'), title: v('title'), merchant: v('merchant'), amount: parseRp(v('amount')), trx_datetime: v('trx_datetime'), receipt_no: v('receipt_no'), note: v('note') };
    if (!body.amount) { $('[data-k="amount"]', result).classList.add('err'); return toast('Isi nominal.', 'err'); }
    if (!body.trx_datetime) { $('[data-k="trx_datetime"]', result).classList.add('err'); return toast('Isi tanggal.', 'err'); }
    btn.classList.add('loading');
    try {
      const { receipt } = await api('PATCH', `/api/receipts/${shownId}`, body);
      items.get(shownId).receipt = receipt;
      editMode = false;
      render();
      drawResult();
      toast('Tersimpan', 'ok');
    } catch (e) { toast(e.message, 'err'); btn.classList.remove('loading'); }
  }

  async function del() {
    if (!confirm('Hapus struk ini?')) return;
    try {
      await api('DELETE', `/api/receipts/${shownId}`);
      const id = shownId;
      items.delete(id);
      order.splice(order.indexOf(id), 1);
      editMode = false;
      closeResult();
      if (focusId === id) clearFocus();
      render();
      toast('Struk dihapus');
    } catch (e) { toast(e.message, 'err'); }
  }

  function openResult(id) {
    shownId = id;
    editMode = false;
    drawResult();
    result.classList.add('on');
    result.setAttribute('aria-hidden', 'false');
  }

  function closeResult() {
    shownId = null;
    editMode = false;
    result.classList.remove('on');
    result.setAttribute('aria-hidden', 'true');
  }

  function nextShot() {
    closeResult();
    clearFocus();
  }

  result.addEventListener('click', (e) => {
    if (e.target === result) return editMode ? null : nextShot();
    if (e.target.closest('[data-zoom]')) {
      const it = items.get(shownId);
      return lightbox(it.receipt ? it.receipt.full : it.preview);
    }
    const act = e.target.closest('[data-act]')?.dataset.act;
    if (act === 'next') nextShot();
    if (act === 'edit') drawEdit();
    if (act === 'cancel') { editMode = false; drawResult(); }
    if (act === 'save') save(e.target.closest('[data-act]'));
    if (act === 'del') del();
  });
  $('#rsBack').addEventListener('click', () => { if (editMode) { editMode = false; drawResult(); } else nextShot(); });
  $('#rsDone').addEventListener('click', finish);
  $('#done').addEventListener('click', finish);

  async function finish() {
    if (!order.length) return toast('Foto struk dulu.');
    const btn = $('#done');
    btn.disabled = true;
    const t0 = Date.now();
    while (uploading > 0 && Date.now() - t0 < 60000) await new Promise((r) => setTimeout(r, 200));
    stopCamera();
    location.href = D.edit_url;
  }

  window.addEventListener('beforeunload', (e) => { if (uploading > 0) { e.preventDefault(); e.returnValue = ''; } });

  render();
  schedulePoll();
  startCamera();
})();
