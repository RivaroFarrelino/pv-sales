(() => {
  const { $, $$, esc, icon, api, toast, sheet, confirmSheet, lightbox, rp, fdate, fday, ftime, toLocalInput, parseRp, fmtInputRp, readJSON, flagsHtml } = PV;
  const D = readJSON('data');
  const mode = D.mode;
  let claim = D.claim;
  const CATS = D.categories;
  let receipts = D.receipts;
  let filter = 'all';
  const KASIR_OPEN = ['menunggu_kasir', 'siap_kirim', 'gagal_kirim', 'ditolak'];
  const kasirCan = () => mode === 'kasir' && KASIR_OPEN.includes(claim.status);

  const byDate = (a, b) => String(a.trx_datetime || '9999').localeCompare(String(b.trx_datetime || '9999')) || a.id - b.id;
  const issue = (r) => r.flag_level === 'block' || r.flag_level === 'warn';

  function etoll(rows) {
    if (!rows || !rows.length) return '';
    return `<div class="etoll">${rows.map((x) => `<div class="etoll-row"><span class="tm">${esc(ftime(x.datetime) || '—')}</span><span class="g">${esc(x.gate || '—')}<small>${esc([x.kind, x.card_no ? '••' + String(x.card_no).slice(-4) : ''].filter(Boolean).join(' · '))}</small></span><span class="num">${x.amount != null ? rp(x.amount) : ''}</span></div>`).join('')}</div>`;
  }

  function decidedHtml(r) {
    if (r.kasir_status === 'confirmed') return `<span class="state ok" role="status">${icon('check')}Dikonfirmasi</span>`;
    if (r.kasir_status === 'rejected') return `<span class="state no" role="status">${icon('x')}Ditolak</span>`;
    return '';
  }

  function actsHtml(r) {
    const name = esc(r.title || 'struk');
    if (mode === 'kasir') {
      if (!kasirCan()) return decidedHtml(r);
      if (r.kasir_status === 'pending') {
        return `<div class="act-group" role="group" aria-label="Keputusan untuk ${name}">
          <button type="button" class="abtn icon" data-a="edit" aria-label="Ubah ${name}" title="Ubah">${icon('edit')}</button>
          <button type="button" class="abtn no" data-a="no" aria-label="Tolak ${name}">${icon('x')}<span>Tolak</span></button>
          <button type="button" class="abtn ok" data-a="ok" aria-label="Konfirmasi ${name}">${icon('check')}<span>Konfirmasi</span></button>
        </div>`;
      }
      return `<div class="act-group">${decidedHtml(r)}<button type="button" class="abtn ghost" data-a="undo" aria-label="Batalkan keputusan ${name}">${icon('undo')}<span>Batalkan</span></button></div>`;
    }
    if (mode === 'view' && ['terkirim', 'siap_kirim', 'gagal_kirim', 'mengirim', 'ditolak'].includes(claim.status)) return decidedHtml(r);
    return '';
  }

  function itemHtml(r) {
    const meta = [ftime(r.trx_datetime), r.category_label, r.receipt_no ? `No. ${r.receipt_no}` : '', r.merchant && r.merchant !== r.title ? r.merchant : ''].filter(Boolean);
    const lv = mode === 'view' ? ['block', 'warn'] : ['block', 'warn', 'info'];
    const cls = r.kasir_status === 'confirmed' ? 'done-ok' : r.kasir_status === 'rejected' ? 'done-no' : '';
    const acts = actsHtml(r);
    return `<div class="ritem ${cls}" id="r-${r.id}" data-id="${r.id}">
      <div class="th" data-zoom><img src="${esc(r.thumb)}" loading="lazy" alt=""></div>
      <div class="bd">
        <div class="l1"><b>${esc(r.title || 'Tanpa judul')}</b><span class="amt">${rp(r.amount)}</span></div>
        <div class="l2">${meta.map((m) => `<span>${esc(m)}</span>`).join('')}${r.note ? `<span>“${esc(r.note)}”</span>` : ''}</div>
        ${r.kasir_status === 'rejected' && r.kasir_note ? `<div class="flags"><div class="flagline block"><span>Ditolak: ${esc(r.kasir_note)}</span></div></div>` : ''}
        ${mode !== 'view' ? flagsHtml(r.flags, lv) : ''}
        ${r.category === 'etoll' && mode !== 'view' ? etoll(r.etoll) : ''}
      </div>
      ${acts ? `<div class="acts">${acts}</div>` : ''}
    </div>`;
  }

  function render() {
    let list = [...receipts].sort(byDate);
    if (filter === 'pending') list = list.filter((r) => r.kasir_status === 'pending');
    if (filter === 'issue') list = list.filter(issue);
    const groups = new Map();
    list.forEach((r) => {
      const k = r.trx_datetime ? String(r.trx_datetime).slice(0, 10) : '';
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(r);
    });
    const html = [...groups.entries()].map(([k, rs]) => `<div class="day"><div class="day-h">${esc(k ? fday(k) : 'Tanpa tanggal')}<span class="num">${rp(rs.reduce((s, r) => s + (Number(r.amount) || 0), 0))}</span></div><div class="rlist">${rs.map(itemHtml).join('')}</div></div>`).join('');
    $('#list').innerHTML = html || `<div class="empty"><h3>Tidak ada struk</h3><p>Tidak ada yang cocok dengan filter ini.</p></div>`;
    summary();
  }

  function summary() {
    const total = receipts.reduce((s, r) => s + (Number(r.amount) || 0), 0);
    const ok = receipts.filter((r) => r.kasir_status === 'confirmed');
    const okSum = ok.reduce((s, r) => s + (Number(r.amount) || 0), 0);
    const pending = receipts.filter((r) => r.kasir_status === 'pending').length;
    $('#tTotal') && ($('#tTotal').textContent = rp(total));
    $('#tOk') && ($('#tOk').textContent = rp(okSum));
    const st = $('#stLabel');
    if (st) st.innerHTML = `<span class="dot ${claim.tone}"></span>${esc(claim.status_label)}`;
    if (mode !== 'kasir') return;
    const done = receipts.length - pending;
    $('#progLbl').textContent = `${done} dari ${receipts.length} struk dicek`;
    $('#progBar').style.width = receipts.length ? `${(done / receipts.length) * 100}%` : '0';
    $('#nPending').textContent = pending || '';
    $('#nIssue').textContent = receipts.filter(issue).length || '';
    const safe = receipts.filter((r) => r.kasir_status === 'pending' && !issue(r) && Number(r.amount) > 0).length;
    const cs = $('#confirmSafe');
    cs.textContent = safe ? `Konfirmasi ${safe} yang aman` : 'Konfirmasi yang aman';
    cs.disabled = !safe || !kasirCan();
    const bar = $('#kBar');
    const send = $('#kSend');
    const canSend = ['siap_kirim', 'gagal_kirim'].includes(claim.status);
    if (claim.status === 'terkirim') {
      $('#kLbl').textContent = `Terkirim ${fdate(claim.sent_at)}`;
      send.classList.add('hidden');
    } else if (claim.status === 'ditolak') {
      $('#kLbl').textContent = 'Semua struk ditolak';
      send.classList.add('hidden');
    } else {
      send.classList.remove('hidden');
      $('#kLbl').textContent = claim.status === 'gagal_kirim' ? (claim.send_error || 'Gagal kirim, coba lagi') : pending ? `${pending} struk belum dicek` : `${ok.length} struk disetujui`;
      $('#kLbl').className = claim.status === 'gagal_kirim' ? 't-red' : '';
      send.disabled = !canSend;
      send.textContent = claim.status === 'gagal_kirim' ? 'Kirim ulang' : 'Kirim ke DingTalk';
    }
    $('#kAmt').textContent = rp(okSum);
    bar.classList.remove('hidden');
  }

  function replace(r) {
    const i = receipts.findIndex((x) => x.id === r.id);
    if (i >= 0) receipts[i] = Object.assign({}, receipts[i], r, { etoll: r.etoll || receipts[i].etoll });
  }

  const LIVE = { confirmed: 'dikonfirmasi', rejected: 'ditolak', pending: 'dibatalkan' };
  function announce(msg) {
    const lv = $('#live');
    if (!lv) return;
    lv.textContent = '';
    setTimeout(() => { lv.textContent = msg; }, 30);
  }
  function focusNext(id) {
    const items = $$('#list .ritem');
    const i = items.findIndex((x) => +x.dataset.id === id);
    const next = items.slice(i + 1).concat(items.slice(0, i + 1)).find((x) => x.querySelector('[data-a="ok"]'));
    const btn = next ? next.querySelector('[data-a="ok"]') : $(`#r-${id} [data-a="undo"]`);
    btn && btn.focus({ preventScroll: false });
  }

  async function decide(id, status, extra = {}) {
    const el = $(`#r-${id}`);
    el && el.querySelectorAll('button').forEach((b) => (b.disabled = true));
    try {
      const res = await api('POST', `/api/kasir/receipts/${id}/decide`, Object.assign({ status }, extra));
      replace(res.receipt);
      claim = res.claim;
      render();
      announce(`${res.receipt.title || 'Struk'} ${LIVE[status]}`);
      if (status !== 'pending') focusNext(id);
      else { const b = $(`#r-${id} [data-a="ok"]`); b && b.focus(); }
    } catch (e) {
      if (e.data?.need_force) {
        const ok = await confirmSheet({ title: 'Konfirmasi struk bermasalah?', text: e.message, ok: 'Tetap konfirmasi', danger: true });
        if (ok) return decide(id, status, { force: true });
        render();
        return;
      }
      toast(e.message, 'err');
      render();
    }
  }

  function editSheet(id) {
    const r = receipts.find((x) => x.id === id);
    const chips = Object.entries(CATS).map(([k, v]) => `<button type="button" class="chip ${k === r.category ? 'on' : ''}" data-cat="${k}">${esc(v)}</button>`).join('');
    const s = sheet({
      title: 'Ubah struk',
      size: 'lg',
      body: `<div class="sheet-split"><div class="sheet-photo" data-zoom><img src="${esc(r.full)}" alt=""></div><div class="stack">
        <div class="field"><span class="label">Kategori</span><div class="chips">${chips}</div></div>
        <div class="field"><label>Judul</label><input class="input" data-k="title" value="${esc(r.title || '')}"></div>
        <div class="field"><label>Nominal</label><div class="input-wrap"><span class="prefix">Rp</span><input class="input has-prefix num" data-k="amount" inputmode="numeric" value="${r.amount != null ? Math.round(r.amount).toLocaleString('id-ID') : ''}"></div></div>
        <div class="field"><label>Tanggal & jam</label><input class="input" type="datetime-local" data-k="trx_datetime" value="${esc(toLocalInput(r.trx_datetime))}"></div>
        <div class="field"><label>No. struk</label><input class="input" data-k="receipt_no" value="${esc(r.receipt_no || '')}"></div>
        ${flagsHtml(r.flags)}
      </div></div>`,
      foot: `<button class="btn" data-close>Batal</button><button class="btn btn-primary" data-save>Simpan</button>`,
    });
    let cat = r.category;
    $('[data-zoom]', s.el).addEventListener('click', () => lightbox(r.full));
    $$('[data-cat]', s.el).forEach((b) => b.addEventListener('click', () => { cat = b.dataset.cat; $$('[data-cat]', s.el).forEach((x) => x.classList.toggle('on', x === b)); }));
    fmtInputRp($('[data-k="amount"]', s.el));
    $('[data-save]', s.el).addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      const v = (k) => $(`[data-k="${k}"]`, s.el).value;
      btn.classList.add('loading');
      try {
        const res = await api('PATCH', `/api/kasir/receipts/${id}`, { title: v('title'), amount: parseRp(v('amount')), trx_datetime: v('trx_datetime'), receipt_no: v('receipt_no'), category: cat });
        replace(res.receipt);
        claim = res.claim;
        render();
        s.close();
        toast('Tersimpan', 'ok');
      } catch (e) { toast(e.message, 'err'); btn.classList.remove('loading'); }
    });
  }

  $('#list').addEventListener('click', async (e) => {
    const item = e.target.closest('.ritem');
    if (!item) return;
    const id = +item.dataset.id;
    const r = receipts.find((x) => x.id === id);
    if (e.target.closest('[data-zoom]')) return lightbox(r.full);
    const a = e.target.closest('[data-a]')?.dataset.a;
    if (!a) return;
    if (a === 'ok') decide(id, 'confirmed');
    if (a === 'undo') decide(id, 'pending');
    if (a === 'edit') editSheet(id);
    if (a === 'no') {
      const note = await confirmSheet({ title: 'Tolak struk?', ok: 'Tolak', danger: true, input: 'Alasan, misal: duplikat, tidak terbaca' });
      if (note) decide(id, 'rejected', { note });
    }
  });

  $$('#filter [data-f]').forEach((b) => b.addEventListener('click', () => {
    filter = b.dataset.f;
    $$('#filter [data-f]').forEach((x) => x.classList.toggle('on', x === b));
    render();
  }));

  const cs = $('#confirmSafe');
  cs && cs.addEventListener('click', async () => {
    cs.classList.add('loading');
    try {
      const res = await api('POST', `/api/kasir/claims/${claim.id}/confirm-safe`);
      receipts = res.receipts;
      claim = res.claim;
      render();
      toast(`${res.count} struk dikonfirmasi`, 'ok');
    } catch (e) { toast(e.message, 'err'); }
    cs.classList.remove('loading');
  });

  const send = $('#kSend');
  send && send.addEventListener('click', async () => {
    const ok = await confirmSheet({ title: 'Kirim ke DingTalk?', text: `${receipts.filter((r) => r.kasir_status === 'confirmed').length} struk, total ${$('#kAmt').textContent}.`, ok: 'Kirim' });
    if (!ok) return;
    send.classList.add('loading');
    try {
      const res = await api('POST', `/api/kasir/claims/${claim.id}/send`);
      claim = res.claim;
      toast('Terkirim ke DingTalk', 'ok');
      render();
    } catch (e) {
      if (e.data?.claim) claim = e.data.claim;
      toast(e.message, 'err');
      render();
    }
    send.classList.remove('loading');
  });

  async function atasan(action) {
    const isReturn = action === 'return';
    const note = await confirmSheet(isReturn
      ? { title: 'Kembalikan untuk revisi?', ok: 'Kembalikan', danger: true, input: 'Apa yang perlu diperbaiki?' }
      : { title: 'Setujui klaim ini?', text: `${receipts.length} struk, total ${rp(claim.total_amount)}.`, ok: 'Setujui' });
    if (!note) return;
    const btn = $(isReturn ? '#aReturn' : '#aApprove');
    btn.classList.add('loading');
    try {
      const res = await api('POST', `/api/atasan/${claim.id}/${action}`, isReturn ? { note } : {});
      location.href = res.redirect;
    } catch (e) { toast(e.message, 'err'); btn.classList.remove('loading'); }
  }
  $('#aApprove') && $('#aApprove').addEventListener('click', () => atasan('approve'));
  $('#aReturn') && $('#aReturn').addEventListener('click', () => atasan('return'));

  render();
  if (location.hash.startsWith('#r-')) {
    const el = $(location.hash);
    if (el) { el.scrollIntoView({ block: 'center' }); el.classList.add('hl'); setTimeout(() => el.classList.remove('hl'), 2400); }
  }
})();