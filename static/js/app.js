const PV = (() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const csrf = () => document.querySelector('meta[name="csrf"]')?.content || '';
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

  const P = {
    plus: '<path d="M12 5v14M5 12h14"/>',
    x: '<path d="M6 6l12 12M18 6 6 18"/>',
    check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    alert: '<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    camera: '<path d="M4 8.5A2.5 2.5 0 0 1 6.5 6h1.3l1.4-2h5.6l1.4 2h1.3A2.5 2.5 0 0 1 20 8.5v9a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 17.5z"/><circle cx="12" cy="13" r="3.5"/>',
    trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    receipt: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6M9 16h3"/>',
    edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
  };
  const icon = (n, cls = '') => `<svg class="${cls}" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${P[n] || ''}</svg>`;

  async function api(method, url, body, opts = {}) {
    const init = { method, headers: { 'X-CSRF-Token': csrf(), Accept: 'application/json' }, credentials: 'same-origin' };
    if (body instanceof FormData) init.body = body;
    else if (body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(body); }
    let res;
    try { res = await fetch(url, init); }
    catch (e) { console.error('[PV] network', method, url, e); throw Object.assign(new Error('Koneksi terputus. Coba lagi.'), { status: 0 }); }
    let data = {};
    try { data = await res.json(); } catch (e) { data = {}; }
    if (!res.ok) {
      console.warn('[PV] api', method, url, res.status, data);
      if (res.status === 401 && !opts.silent) setTimeout(() => location.reload(), 900);
      throw Object.assign(new Error(data.error || 'Terjadi kendala. Coba lagi.'), { status: res.status, data });
    }
    return data;
  }

  function upload(url, blob, name, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const fd = new FormData();
      fd.append('photo', blob, name || 'struk.jpg');
      xhr.open('POST', url);
      xhr.setRequestHeader('X-CSRF-Token', csrf());
      xhr.timeout = 120000;
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress && onProgress(e.loaded / e.total);
      xhr.onload = () => {
        let data = {};
        try { data = JSON.parse(xhr.responseText); } catch (e) {}
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else { console.warn('[PV] upload', xhr.status, data); reject(Object.assign(new Error(data.error || 'Upload gagal.'), { status: xhr.status })); }
      };
      xhr.onerror = () => reject(Object.assign(new Error('Koneksi terputus.'), { status: 0 }));
      xhr.ontimeout = () => reject(Object.assign(new Error('Upload terlalu lama.'), { status: 0 }));
      xhr.send(fd);
    });
  }

  async function compress(file, max = 1600, q = 0.84) {
    try {
      let src;
      if ('createImageBitmap' in window) {
        try { src = await createImageBitmap(file, { imageOrientation: 'from-image' }); } catch (e) { src = null; }
      }
      if (!src) {
        src = await new Promise((res, rej) => {
          const img = new Image();
          img.onload = () => res(img);
          img.onerror = rej;
          img.src = URL.createObjectURL(file);
        });
      }
      const w = src.width, h = src.height;
      const s = Math.min(1, max / Math.max(w, h));
      const c = document.createElement('canvas');
      c.width = Math.round(w * s); c.height = Math.round(h * s);
      c.getContext('2d').drawImage(src, 0, 0, c.width, c.height);
      const blob = await new Promise((r) => c.toBlob(r, 'image/jpeg', q));
      if (blob && blob.size > 0) return blob;
    } catch (e) { console.warn('[PV] compress fallback', file.name, e); }
    return file;
  }

  function toast(msg, type = '') {
    const wrap = $('#toasts');
    if (!wrap) return alert(msg);
    const t = document.createElement('div');
    t.className = `toast ${type}`;
    t.textContent = msg;
    wrap.appendChild(t);
    requestAnimationFrame(() => t.classList.add('on'));
    setTimeout(() => { t.classList.remove('on'); setTimeout(() => t.remove(), 300); }, type === 'err' ? 4200 : 2600);
  }

  function sheet({ title = '', body = '', foot = '', size = '', onClose } = {}) {
    const bg = document.createElement('div');
    bg.className = 'sheet-bg';
    bg.innerHTML = `<div class="sheet ${size}" role="dialog" aria-modal="true"><div class="grip"></div><div class="sheet-head"><h3>${esc(title)}</h3><button class="icon-btn" data-close aria-label="Tutup">${icon('x')}</button></div><div class="sheet-body">${body}</div>${foot ? `<div class="sheet-foot">${foot}</div>` : ''}</div>`;
    document.body.appendChild(bg);
    document.body.style.overflow = 'hidden';
    requestAnimationFrame(() => bg.classList.add('on'));
    const close = () => {
      bg.classList.remove('on');
      document.body.style.overflow = '';
      document.removeEventListener('keydown', onKey);
      setTimeout(() => bg.remove(), 280);
      onClose && onClose();
    };
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    document.addEventListener('keydown', onKey);
    bg.addEventListener('click', (e) => { if (e.target === bg || e.target.closest('[data-close]')) close(); });
    return { el: bg, body: $('.sheet-body', bg), foot: $('.sheet-foot', bg), close };
  }

  function confirmSheet({ title, text = '', ok = 'Ya', danger = false, input = null }) {
    return new Promise((resolve) => {
      let done = false;
      const s = sheet({
        title,
        body: `${text ? `<p class="muted" style="margin-bottom:12px">${esc(text)}</p>` : ''}${input ? `<textarea class="textarea" data-in placeholder="${esc(input)}"></textarea>` : ''}`,
        foot: `<button class="btn" data-close>Batal</button><button class="btn ${danger ? 'btn-danger' : 'btn-primary'}" data-ok>${esc(ok)}</button>`,
        onClose: () => { if (!done) resolve(null); },
      });
      const inp = $('[data-in]', s.el);
      if (inp) setTimeout(() => inp.focus(), 250);
      $('[data-ok]', s.el).addEventListener('click', () => {
        const v = inp ? inp.value.trim() : true;
        if (inp && !v) { inp.classList.add('err'); inp.focus(); return; }
        done = true; s.close(); resolve(v);
      });
    });
  }

  function lightbox(src) {
    const lb = document.createElement('div');
    lb.className = 'lightbox';
    lb.innerHTML = `<img src="${esc(src)}" alt=""><button class="close" aria-label="Tutup">${icon('x')}</button>`;
    document.body.appendChild(lb);
    const img = $('img', lb);
    img.addEventListener('click', (e) => { e.stopPropagation(); img.classList.toggle('zoom'); });
    const close = () => { lb.remove(); document.removeEventListener('keydown', k); };
    const k = (e) => e.key === 'Escape' && close();
    document.addEventListener('keydown', k);
    lb.addEventListener('click', (e) => { if (e.target === lb || e.target.closest('.close')) close(); });
  }

  const rp = (n) => (n === null || n === undefined || n === '') ? '—' : 'Rp ' + Math.round(Number(n)).toLocaleString('id-ID');
  const BULAN = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];
  const HARI = ['Minggu', 'Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu'];
  const parseDt = (s) => {
    if (!s) return null;
    const m = String(s).match(/(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?/);
    return m ? new Date(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0)) : null;
  };
  const hm = (d) => `${String(d.getHours()).padStart(2, '0')}.${String(d.getMinutes()).padStart(2, '0')}`;
  const fdate = (s, time = true) => {
    const d = parseDt(s);
    if (!d) return '';
    let out = `${d.getDate()} ${BULAN[d.getMonth()]} ${d.getFullYear()}`;
    if (time && (d.getHours() || d.getMinutes())) out += `, ${hm(d)}`;
    return out;
  };
  const fday = (s) => {
    const d = parseDt(s);
    return d ? `${HARI[d.getDay()]}, ${d.getDate()} ${BULAN[d.getMonth()]} ${d.getFullYear()}` : 'Tanpa tanggal';
  };
  const ftime = (s) => { const d = parseDt(s); return d && (d.getHours() || d.getMinutes()) ? hm(d) : ''; };
  const toLocalInput = (s) => { const d = parseDt(s); if (!d) return ''; const p = (n) => String(n).padStart(2, '0'); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };
  const parseRp = (s) => { const v = String(s || '').replace(/[^\d]/g, ''); return v ? Number(v) : null; };
  const fmtInputRp = (el) => {
    el.addEventListener('input', () => {
      const n = parseRp(el.value);
      const pos = el.value.length - el.selectionStart;
      el.value = n === null ? '' : n.toLocaleString('id-ID');
      const p = Math.max(0, el.value.length - pos);
      el.setSelectionRange(p, p);
    });
  };
  const debounce = (fn, ms = 300) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
  const readJSON = (id) => { const el = document.getElementById(id); return el ? JSON.parse(el.textContent) : null; };
  const flagIcon = (lvl) => icon(lvl === 'info' ? 'info' : 'alert');
  const flagsHtml = (flags, levels = ['block', 'warn', 'info']) => {
    const f = (flags || []).filter((x) => levels.includes(x.level));
    return f.length ? `<div class="flags">${f.map((x) => `<div class="flagline ${x.level}">${flagIcon(x.level)}<span>${esc(x.msg)}</span></div>`).join('')}</div>` : '';
  };

  document.addEventListener('DOMContentLoaded', () => {
    const q = new URLSearchParams(location.search);
    const msg = { pin: 'PIN tersimpan', sent: 'Klaim terkirim' }[q.get('ok')];
    if (msg) { toast(msg, 'ok'); q.delete('ok'); history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : '') + location.hash); }
  });

  window.addEventListener('error', (e) => console.error('[PV] error', e.message, e.filename, e.lineno));
  window.addEventListener('unhandledrejection', (e) => console.error('[PV] rejection', e.reason));

  return { $, $$, esc, icon, api, upload, compress, toast, sheet, confirmSheet, lightbox, rp, fdate, fday, ftime, parseDt, toLocalInput, parseRp, fmtInputRp, debounce, readJSON, flagsHtml };
})();

(() => {
  const proto = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
  const protoIdx = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'selectedIndex');
  const chev = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 9l6 6 6-6"/></svg>';
  const tick = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>';
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const parts = (t) => { const i = t.indexOf(' · '); return i < 0 ? [t, ''] : [t.slice(0, i), t.slice(i + 3)]; };
  let open = null;

  const close = (focus) => {
    if (!open) return;
    const { pop, btn } = open;
    open = null;
    btn.setAttribute('aria-expanded', 'false');
    btn.classList.remove('on');
    pop.classList.remove('show');
    setTimeout(() => pop.remove(), 150);
    if (focus) btn.focus();
  };

  const place = (btn, pop) => {
    if (window.matchMedia('(max-width:640px)').matches) { pop.classList.add('sheet-mode'); return; }
    const r = btn.getBoundingClientRect();
    const w = Math.max(r.width, 220);
    const below = window.innerHeight - r.bottom - 12;
    const up = below < 240 && r.top > below;
    pop.style.width = w + 'px';
    pop.style.left = Math.min(r.left, window.innerWidth - w - 8) + 'px';
    if (up) { pop.style.bottom = (window.innerHeight - r.top + 6) + 'px'; pop.style.maxHeight = Math.min(340, r.top - 16) + 'px'; }
    else { pop.style.top = (r.bottom + 6) + 'px'; pop.style.maxHeight = Math.min(340, below) + 'px'; }
  };

  const openFor = (sel, btn) => {
    close();
    const opts = [...sel.options].filter((o) => !o.disabled);
    const searchable = opts.length > 8;
    const pop = document.createElement('div');
    pop.className = 'dd-pop';
    pop.innerHTML = `${window.matchMedia('(max-width:640px)').matches ? '<div class="dd-grab"></div>' : ''}${searchable ? '<div class="dd-search"><input type="search" placeholder="Cari" autocomplete="off" spellcheck="false"></div>' : ''}<div class="dd-list" role="listbox"></div>`;
    const list = pop.querySelector('.dd-list');
    const q = pop.querySelector('input');
    let items = [];
    let act = 0;
    const render = () => {
      const k = (q?.value || '').trim().toLowerCase();
      items = opts.filter((o) => !k || o.text.toLowerCase().includes(k));
      act = Math.max(0, items.findIndex((o) => o.value === proto.get.call(sel)));
      list.innerHTML = items.length ? items.map((o, i) => {
        const [a, b] = parts(o.text);
        const on = o.value === proto.get.call(sel);
        return `<div class="dd-opt${on ? ' sel' : ''}${i === act ? ' act' : ''}${o.value === '' ? ' ph' : ''}" role="option" aria-selected="${on}" data-i="${i}"><span class="dd-t">${esc(a)}${b ? `<small>${esc(b)}</small>` : ''}</span>${on ? tick : ''}</div>`;
      }).join('') : '<div class="dd-empty">Tidak ditemukan</div>';
    };
    const setAct = (i) => {
      act = Math.max(0, Math.min(items.length - 1, i));
      list.querySelectorAll('.dd-opt').forEach((n) => n.classList.toggle('act', +n.dataset.i === act));
      list.querySelector('.dd-opt.act')?.scrollIntoView({ block: 'nearest' });
    };
    const choose = (i) => {
      const o = items[i];
      if (!o) return;
      if (o.value !== proto.get.call(sel)) {
        proto.set.call(sel, o.value);
        sync(sel);
        sel.dispatchEvent(new Event('input', { bubbles: true }));
        sel.dispatchEvent(new Event('change', { bubbles: true }));
      }
      close(true);
    };
    render();
    list.addEventListener('mousedown', (e) => e.preventDefault());
    list.addEventListener('click', (e) => { const n = e.target.closest('.dd-opt'); if (n) choose(+n.dataset.i); });
    list.addEventListener('mousemove', (e) => { const n = e.target.closest('.dd-opt'); if (n && +n.dataset.i !== act) setAct(+n.dataset.i); });
    const keys = (e) => {
      if (e.key === 'ArrowDown') { e.preventDefault(); setAct(act + 1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); setAct(act - 1); }
      else if (e.key === 'Enter') { e.preventDefault(); choose(act); }
      else if (e.key === 'Escape') { e.preventDefault(); close(true); }
      else if (e.key === 'Tab') close();
    };
    pop.addEventListener('keydown', keys);
    q?.addEventListener('input', () => { render(); setAct(0); });
    document.body.appendChild(pop);
    place(btn, pop);
    open = { pop, btn, sel, keys };
    btn.setAttribute('aria-expanded', 'true');
    btn.classList.add('on');
    requestAnimationFrame(() => {
      pop.classList.add('show');
      list.querySelector('.dd-opt.sel')?.scrollIntoView({ block: 'center' });
      if (q && !window.matchMedia('(pointer:coarse)').matches) q.focus(); else list.setAttribute('tabindex', '-1'), list.focus({ preventScroll: true });
    });
  };

  const sync = (sel) => {
    const btn = sel._dd;
    if (!btn) return;
    const o = sel.options[protoIdx.get.call(sel)];
    const txt = o ? o.text : '';
    btn.querySelector('.dd-val').textContent = txt;
    btn.classList.toggle('ph', !o || o.value === '');
    btn.classList.toggle('err', sel.classList.contains('err'));
    btn.disabled = sel.disabled;
  };

  const enhance = (sel) => {
    if (sel._dd || sel.multiple) return;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dd-btn';
    btn.setAttribute('aria-haspopup', 'listbox');
    btn.setAttribute('aria-expanded', 'false');
    if (sel.getAttribute('style')) btn.setAttribute('style', sel.getAttribute('style'));
    btn.innerHTML = `<span class="dd-val"></span>${chev}`;
    if (sel.id) {
      document.querySelectorAll(`label[for="${CSS.escape(sel.id)}"]`).forEach((l) => l.addEventListener('click', (e) => { e.preventDefault(); btn.focus(); }));
      btn.setAttribute('aria-label', document.querySelector(`label[for="${CSS.escape(sel.id)}"]`)?.textContent.trim() || '');
    }
    sel._dd = btn;
    sel.classList.add('dd-native');
    sel.tabIndex = -1;
    sel.setAttribute('aria-hidden', 'true');
    sel.after(btn);
    Object.defineProperty(sel, 'value', { configurable: true, get() { return proto.get.call(this); }, set(v) { proto.set.call(this, v); sync(this); } });
    Object.defineProperty(sel, 'selectedIndex', { configurable: true, get() { return protoIdx.get.call(this); }, set(v) { protoIdx.set.call(this, v); sync(this); } });
    sel.focus = () => btn.focus();
    sel.addEventListener('change', () => sync(sel));
    new MutationObserver(() => sync(sel)).observe(sel, { attributes: true, attributeFilter: ['class', 'disabled'], childList: true, subtree: true });
    btn.addEventListener('click', () => (open && open.sel === sel ? close(true) : openFor(sel, btn)));
    btn.addEventListener('keydown', (e) => {
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key) && !(open && open.sel === sel)) { e.preventDefault(); openFor(sel, btn); }
      else if (open && open.sel === sel) open.keys(e);
    });
    sync(sel);
  };

  const scan = (root) => root.querySelectorAll?.('select.select').forEach(enhance);
  document.addEventListener('mousedown', (e) => { if (open && !open.pop.contains(e.target) && !open.btn.contains(e.target)) close(); });
  document.addEventListener('touchstart', (e) => { if (open && !open.pop.contains(e.target) && !open.btn.contains(e.target)) close(); }, { passive: true });
  const floating = () => open && !open.pop.classList.contains('sheet-mode');
  window.addEventListener('resize', () => { if (floating()) close(); });
  document.addEventListener('scroll', (e) => { if (floating() && !open.pop.contains(e.target)) close(); }, true);
  const boot = () => {
    scan(document);
    new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => { if (n.nodeType !== 1) return; if (n.matches?.('select.select')) enhance(n); else scan(n); }))).observe(document.body, { childList: true, subtree: true });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();