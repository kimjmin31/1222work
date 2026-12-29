const $ = id => document.getElementById(id);
const STATUS = { WAITING_APPROVAL: '승인 대기', SUCCEEDED: '처리 완료', REJECTED: '거절됨', FAILED: '실패', COMPENSATED: '되돌림', MANUAL_REQUIRED: '직접 처리 필요' };

async function call(url, options = {}) {
  let response;
  try {
    response = await fetch(url, { ...options, headers: { 'Content-Type': 'application/json', ...options.headers } });
  } catch { throw new Error('서버에 연결하지 못했습니다. 서버가 켜져 있는지 확인하세요.'); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof data.detail === 'string' ? data.detail : `요청을 처리하지 못했습니다 (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return data;
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

// 목록을 다시 그려도 펼쳐 둔 신청 번호는 그대로 둡니다.
const opened = new Set();

function requestNumber(id) {
  const box = el('details'), line = el('div'), copy = el('button', '복사');
  box.open = opened.has(id);
  box.ontoggle = () => box.open ? opened.add(id) : opened.delete(id);
  copy.type = 'button';
  copy.onclick = () => navigator.clipboard.writeText(id).then(() => { copy.textContent = '복사됨'; }, () => { copy.textContent = '복사 실패'; });
  line.append(el('code', id), copy);
  box.append(el('summary', '신청 번호'), line);
  return box;
}

// 각 그룹은 [이름, 값, 강조 스타일(선택)] 목록입니다. 값이 없는 줄은 표시하지 않습니다.
function card(r, label, ...groups) {
  const box = el('article', null, r.status), top = el('div', null, 'top');
  const title = el('h3', r.employee || '이름 없음');
  if (r.kind) title.append(el('span', r.kind, 'kind'));
  top.append(title, el('span', label, 'status'));
  const details = el('div', null, 'details');
  for (const rows of groups) {
    const list = el('dl');
    for (const [name, value, style] of rows) {
      if (!value) continue;
      const row = el('div', null, style);
      row.append(el('dt', name), el('dd', value));
      list.append(row);
    }
    if (list.childElementCount) details.append(list);
  }
  const footer = el('footer');
  footer.append(requestNumber(r.run_id));
  box.append(top);
  if (r.text) box.append(el('p', r.text, 'text'));
  if (details.childElementCount) box.append(details);
  box.append(footer);
  return box;
}

const period = (r, hours) => r.start && (r.start === r.end ? r.start : `${r.start} ~ ${r.end}`) + (hours ? ` ${hours.join('~')}` : '');

async function showMode() {
  const { real } = await call('/web/mode');
  if (real) $('mode').querySelector('use').setAttribute('href', '/static/icons.svg#connected');
  $('mode').append(real ? '실제 서비스 연결됨' : '연습용 (가짜 도구)');
  $('mode').className = real ? 'real' : '';
  $('mode').hidden = false;
  return real;
}
