// 공통 스크립트
const CSRF = document.querySelector('meta[name="csrf-token"]')?.content;

async function postJSON(url, body) {
  const r = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': CSRF },
    body: JSON.stringify(body || {}),
  });
  let data = {};
  try { data = await r.json(); } catch (e) { data = { ok: false, error: '응답을 해석할 수 없습니다.' }; }
  if (!r.ok && data.ok === undefined) data = { ok: false, error: `요청 실패 (${r.status})` };
  return data;
}

function toast(msg, type) {
  const box = document.getElementById('toast-box');
  if (!box) { alert(msg); return; }
  const el = document.createElement('div');
  el.className = `toast align-items-center text-bg-${type || 'success'} border-0`;
  el.role = 'alert';
  el.innerHTML = `<div class="d-flex"><div class="toast-body"></div><button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button></div>`;
  el.querySelector('.toast-body').textContent = msg;
  box.appendChild(el);
  new bootstrap.Toast(el, { delay: 4000 }).show();
}

document.addEventListener('DOMContentLoaded', () => {
  // flash 메시지 → 토스트
  document.querySelectorAll('[data-flash]').forEach(el => toast(el.dataset.msg, el.dataset.flash));

  // 확인이 필요한 폼 (삭제·승인 등)
  document.querySelectorAll('form[data-confirm]').forEach(f => {
    f.addEventListener('submit', e => {
      if (!confirm(f.dataset.confirm)) e.preventDefault();
    });
  });

  // 사이드바 접기
  const tg = document.getElementById('sidebar-toggle');
  if (localStorage.getItem('sidebar') === 'collapsed') document.body.classList.add('collapsed');
  tg?.addEventListener('click', () => {
    document.body.classList.toggle('collapsed');
    localStorage.setItem('sidebar', document.body.classList.contains('collapsed') ? 'collapsed' : 'open');
  });

  // 해시로 탭 열기 (#tab-xxx)
  if (location.hash.startsWith('#tab-')) {
    const btn = document.querySelector(`[data-bs-target="${location.hash}"]`);
    if (btn) new bootstrap.Tab(btn).show();
  }
  document.querySelectorAll('[data-bs-toggle="tab"]').forEach(b => b.addEventListener('shown.bs.tab', () => {
    history.replaceState(null, '', b.dataset.bsTarget);
  }));

  // 전체 선택 체크박스
  document.querySelectorAll('[data-check-all]').forEach(cb => cb.addEventListener('change', () => {
    document.querySelectorAll(cb.dataset.checkAll).forEach(x => { x.checked = cb.checked; });
  }));

  // 복사 버튼
  document.querySelectorAll('[data-copy]').forEach(b => b.addEventListener('click', async () => {
    const src = document.querySelector(b.dataset.copy);
    const text = src.value !== undefined ? src.value : src.innerText;
    try { await navigator.clipboard.writeText(text); toast('클립보드에 복사했습니다.'); }
    catch (e) { src.select?.(); document.execCommand('copy'); toast('복사했습니다.'); }
  }));
});

// ---------------- 칸반 드래그 앤 드롭
function initKanban() {
  let dragId = null;
  document.querySelectorAll('.kanban .deal').forEach(card => {
    card.addEventListener('dragstart', e => { dragId = card.dataset.id; card.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; });
    card.addEventListener('dragend', () => card.classList.remove('dragging'));
  });
  document.querySelectorAll('.kanban .col').forEach(col => {
    col.addEventListener('dragover', e => { e.preventDefault(); col.classList.add('drag-over'); });
    col.addEventListener('dragleave', () => col.classList.remove('drag-over'));
    col.addEventListener('drop', async e => {
      e.preventDefault();
      col.classList.remove('drag-over');
      const card = document.querySelector(`.kanban .deal[data-id="${dragId}"]`);
      if (!card || card.parentElement === col.querySelector('.cards')) return;
      const stage = col.dataset.stage;
      const body = { stage };
      if (stage === 'LOST') {
        const reason = prompt('실주 사유를 입력하세요.');
        if (!reason) return;
        body.lost_reason = reason;
      }
      if (stage === 'WON' && !confirm('수주 처리하면 승인된 견적으로 계약 초안이 생성됩니다. 진행할까요?')) return;
      const res = await postJSON(`/api/deals/${dragId}/stage`, body);
      if (!res.ok) { toast(res.error || '단계 변경 실패', 'danger'); return; }
      col.querySelector('.cards').prepend(card);
      toast('영업 단계를 변경하고 후속 업무를 생성했습니다.');
      if (res.data.redirect) setTimeout(() => location.href = res.data.redirect, 800);
      else setTimeout(() => location.reload(), 900);
    });
  });
}

// ---------------- 견적 편집기
function initQuoteEditor(modules) {
  const tbody = document.querySelector('#quote-lines tbody');
  const fmt = v => Number(v || 0).toLocaleString('ko-KR');
  const unitLabel = { PER_PERSON: '인당', PER_CASE: '건당', PER_MONTH: '인·월당' };

  function rowHTML(ln) {
    const opts = Object.values(modules).map(m => `<option value="${m.code}" ${m.code === ln.module_code ? 'selected' : ''}>${m.name}</option>`).join('');
    return `<td><select class="form-select form-select-sm f-mod">${opts}</select></td>
      <td><input type="number" class="form-control form-control-sm f-price" value="${ln.unit_price || modules[ln.module_code]?.unit_price || 0}" min="0" step="1000"></td>
      <td class="f-unit small-muted"></td>
      <td><input type="number" class="form-control form-control-sm f-hc" value="${ln.headcount ?? 1}" min="0"></td>
      <td><input type="number" class="form-control form-control-sm f-qty" value="${ln.qty ?? 1}" min="0"></td>
      <td><input type="number" class="form-control form-control-sm f-mon" value="${ln.months ?? 1}" min="1"></td>
      <td class="text-end f-amt fw-semibold"></td>
      <td><button type="button" class="btn btn-sm btn-outline-danger f-del"><i class="bi bi-x"></i></button></td>`;
  }
  function addRow(ln) {
    const tr = document.createElement('tr');
    tr.innerHTML = rowHTML(ln);
    tbody.appendChild(tr);
    tr.querySelector('.f-mod').addEventListener('change', e => { tr.querySelector('.f-price').value = modules[e.target.value].unit_price; recalc(); });
    tr.querySelectorAll('input').forEach(i => i.addEventListener('input', debounce(recalc, 250)));
    tr.querySelector('.f-del').addEventListener('click', () => { tr.remove(); recalc(); });
  }
  function lines() {
    return [...tbody.querySelectorAll('tr')].map(tr => ({
      module_code: tr.querySelector('.f-mod').value,
      unit_price: +tr.querySelector('.f-price').value,
      headcount: +tr.querySelector('.f-hc').value,
      qty: +tr.querySelector('.f-qty').value,
      months: +tr.querySelector('.f-mon').value,
    }));
  }
  async function recalc() {
    const body = { lines: lines(), headcount: +document.getElementById('q-hc').value, months: +document.getElementById('q-months').value, package: document.getElementById('q-pkg').value };
    const res = await postJSON('/api/quotes/calc', body);
    if (!res.ok) return;
    const c = res.data;
    [...tbody.querySelectorAll('tr')].forEach((tr, i) => {
      const ln = c.lines[i];
      const m = modules[tr.querySelector('.f-mod').value];
      tr.querySelector('.f-unit').textContent = unitLabel[m.unit_type];
      tr.querySelector('.f-mon').disabled = m.unit_type !== 'PER_MONTH';
      tr.querySelector('.f-amt').textContent = ln ? fmt(ln.line_amount) : '-';
    });
    document.getElementById('s-sub').textContent = fmt(c.subtotal);
    document.getElementById('s-rate').textContent = `${Math.round(c.discount_rate * 100)}% (볼륨 ${Math.round(c.volume_rate * 100)}% · 패키지 ${Math.round(c.package_rate * 100)}% · 장기 ${Math.round(c.long_rate * 100)}%)`;
    document.getElementById('s-disc').textContent = '-' + fmt(c.subtotal - c.supply_amount);
    document.getElementById('s-supply').textContent = fmt(c.supply_amount);
    document.getElementById('s-vat').textContent = fmt(c.vat);
    document.getElementById('s-total').textContent = fmt(c.total);
    document.getElementById('lines_json').value = JSON.stringify(body.lines);
  }
  function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

  (window.QUOTE_LINES || []).forEach(addRow);
  document.getElementById('add-line').addEventListener('click', () => { addRow({ module_code: Object.keys(modules)[0], headcount: +document.getElementById('q-hc').value, qty: 1, months: 1 }); recalc(); });
  ['q-hc', 'q-months', 'q-pkg'].forEach(id => document.getElementById(id).addEventListener('input', debounce(recalc, 250)));
  document.getElementById('apply-hc').addEventListener('click', () => {
    const hc = document.getElementById('q-hc').value;
    tbody.querySelectorAll('.f-hc').forEach(i => { i.value = hc; });
    const mon = document.getElementById('q-months').value;
    tbody.querySelectorAll('tr').forEach(tr => { if (modules[tr.querySelector('.f-mod').value].unit_type === 'PER_MONTH') tr.querySelector('.f-mon').value = mon; });
    recalc();
  });
  document.getElementById('quote-form').addEventListener('submit', () => { document.getElementById('lines_json').value = JSON.stringify(lines()); });
  recalc();
}
