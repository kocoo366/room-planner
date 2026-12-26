"""12/26: the copy-editing page for the user (one self-contained HTML): every visible text from copy_sheet.py, grouped
by screen, with screenshots of that screen, an edit box per text (saved in the browser), and an export of the changes
as JSON {id: {new, memo, old, file, line}} that is applied to web/src by hand.

  python scripts/copy_sheet_html.py C:/dev/rp-data/copy/strings.json <shots dir> C:/dev/rp-data/copy/문구_수정.html
"""
import base64
import html
import json
import os
import sys

import cv2
import numpy as np

SHOTS = {  # screen -> screenshots (file stem, caption)
    '첫 화면': [('c_start', '첫 화면')],
    '홈 (내 공간)': [('c_home', '홈'), ('c_modal', '홈 → [선택] → [삭제] 확인 창')],
    '공통: 화면 이동 확인 창': [('c_leave', '저장하지 않고 나갈 때 확인 창')],
    '새 방 만들기': [('c_new', '새 방 만들기 (카메라에서 가져오기 목록 포함)')],
    '새 방 만들기: 카메라에서 가져오기': [('c_new', '새 방 만들기 → 카메라에서 가져오기')],
    '1단계 모양 확인': [('c_shape', '1단계 모양 확인')],
    '2단계 가구 놓기 · 3단계 완성 보기': [('c_place', '2단계 가구 놓기'), ('c_inside', '2단계 → 방 안에서 보기'), ('c_done', '3단계 완성 보기')],
    '2단계: 3D 메시·3DGS 안내': [('c_inside', '방 안에서 보기 (아래 안내 줄)')],
    '가구 추가': [('c_furniture', '가구 추가'), ('c_furndetail', '홈 → 내 가구 카드 → 자세히')],
    '위쪽 [집 PC] 메뉴': [('c_station', '위쪽 [집 PC] 메뉴')],
    '도구: 센서 확인': [('c_tools', '위쪽 ⚙ 도구 메뉴')],
    '공통: 위쪽 막대·메뉴·화면 틀': [('c_tools', '위쪽 막대와 ⚙ 메뉴')],
}


def shot_b64(path):
    im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)  # Korean paths: imread fails
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    rows = np.where(g.max(1) > 40)[0]
    if len(rows):
        im = im[:min(im.shape[0], rows.max() + 40)]
    w = 1000
    im = cv2.resize(im, (w, int(im.shape[0] * w / im.shape[1])), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, 72])
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.tobytes()).decode()


def main():
    items = json.load(open(sys.argv[1], encoding='utf-8'))
    shots_dir, out = sys.argv[2], sys.argv[3]
    cache = {}
    screens = []
    for it in items:
        if not screens or screens[-1][0] != it['screen']:
            screens.append((it['screen'], []))
        screens[-1][1].append(it)
    same = {}
    for it in items:
        same[it['text']] = same.get(it['text'], 0) + 1
    nav, body = [], []
    for k, (name, rows) in enumerate(screens):
        sid = f's{k}'
        nav.append(f'<a href="#{sid}" data-sec="{sid}">{html.escape(name)} <span class="n" data-count="{sid}">{len(rows)}</span></a>')
        pics = []
        for stem, cap in SHOTS.get(name, []):
            p = os.path.join(shots_dir, stem + '.png')
            if not os.path.exists(p):
                continue
            if stem not in cache:
                cache[stem] = shot_b64(p)
            pics.append(f'<figure><img loading="lazy" src="{cache[stem]}" alt=""><figcaption>{html.escape(cap)} (누르면 크게)</figcaption></figure>')
        trs = []
        for it in rows:
            t = it['text']
            shown = html.escape(t).replace('{', '<mark>{').replace('}', '}</mark>').replace('\n', '<br>')
            dup = f'<span class="dup" title="똑같은 문구가 다른 곳에도 있어요">같은 문구 {same[t]}곳</span>' if same[t] > 1 else ''
            trs.append(
                f'<tr data-id="{it["id"]}" data-sec="{sid}">'
                f'<td class="id">{it["id"]}<br><span class="kind">{html.escape(it["kind"])}</span>{dup}</td>'
                f'<td class="old">{shown}<div class="where">{html.escape(it["file"])}:{it["line"]}</div></td>'
                f'<td class="new"><textarea rows="{max(1, min(6, len(t) // 38 + 1))}" data-old="{html.escape(t)}">{html.escape(t)}</textarea>'
                f'<input class="memo" placeholder="메모 (선택): 왜 바꾸는지, 지울지 등"></td></tr>')
        body.append(f'<section id="{sid}"><h2>{html.escape(name)} <small>{len(rows)}개</small></h2>'
                    f'<div class="pics">{"".join(pics) if pics else "<p class=nopic>이 묶음은 상황에 따라 나오는 문구라 따로 캡처하지 않았어요 (오류, 진행 안내 등).</p>"}</div>'
                    f'<table><thead><tr><th>번호·종류</th><th>지금 문구</th><th>고친 문구</th></tr></thead><tbody>{"".join(trs)}</tbody></table></section>')
    data = json.dumps({it['id']: {'old': it['text'], 'file': it['file'], 'line': it['line']} for it in items}, ensure_ascii=False)
    page = TEMPLATE.replace('%NAV%', '\n'.join(nav)).replace('%BODY%', '\n'.join(body)).replace('%DATA%', data) \
        .replace('%TOTAL%', str(len(items)))
    open(out, 'w', encoding='utf-8').write(page)
    print(out, len(items), 'texts', len(screens), 'screens', f'{os.path.getsize(out) / 1e6:.1f} MB')


TEMPLATE = r'''<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Room Planner 화면 문구 수정</title>
<style>
:root { --bg:#f6f6f4; --card:#fff; --ink:#1d1d1f; --muted:#6e6e73; --line:#e3e3e0; --blue:#0a64d8; --chg:#fff6d6; --chgline:#e8b400; }
* { box-sizing: border-box; }
body { margin:0; font: 15px/1.55 -apple-system, "Segoe UI", "Malgun Gothic", sans-serif; color:var(--ink); background:var(--bg); word-break: keep-all; }
header { position:sticky; top:0; z-index:5; display:flex; flex-wrap:wrap; gap:10px 16px; align-items:center; padding:12px 20px; background:rgba(255,255,255,.96); border-bottom:1px solid var(--line); }
header h1 { margin:0; font-size:18px; }
header .stat { color:var(--muted); }
header .stat b { color:var(--ink); }
header input[type=search] { flex:1; min-width:200px; max-width:360px; padding:8px 12px; border:1px solid var(--line); border-radius:10px; font:inherit; }
header label { color:var(--muted); white-space:nowrap; }
button { font:inherit; padding:8px 14px; border-radius:10px; border:1px solid var(--line); background:#fff; cursor:pointer; }
button.primary { background:var(--blue); border-color:var(--blue); color:#fff; font-weight:600; }
.wrap { display:grid; grid-template-columns: 250px minmax(0,1fr); }
nav { position:sticky; top:62px; align-self:start; height:calc(100vh - 62px); overflow:auto; padding:14px 10px; border-right:1px solid var(--line); }
nav a { display:flex; justify-content:space-between; gap:8px; padding:6px 10px; border-radius:8px; color:var(--ink); text-decoration:none; font-size:14px; }
nav a:hover { background:#ececea; }
nav .n { color:var(--muted); font-variant-numeric: tabular-nums; }
nav .n.has { color:#9a6b00; font-weight:700; }
main { padding:16px 24px 80px; }
.intro { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:14px 18px; margin-bottom:20px; }
.intro p { margin:4px 0; }
mark { background:#e6efff; color:#0a3f8a; border-radius:4px; padding:0 2px; }
section { margin:0 0 36px; }
h2 { font-size:20px; margin:24px 0 10px; } h2 small { color:var(--muted); font-weight:400; font-size:14px; }
.pics { display:flex; gap:12px; overflow-x:auto; padding-bottom:6px; }
figure { margin:0; flex:none; width:420px; }
figure img { width:100%; border-radius:10px; border:1px solid var(--line); cursor:zoom-in; display:block; }
figcaption { color:var(--muted); font-size:13px; margin-top:4px; }
.nopic { color:var(--muted); font-size:14px; margin:0; }
table { width:100%; border-collapse:separate; border-spacing:0; background:var(--card); border:1px solid var(--line); border-radius:14px; overflow:hidden; margin-top:10px; }
th { text-align:left; font-size:13px; color:var(--muted); font-weight:600; padding:8px 12px; background:#fafaf8; border-bottom:1px solid var(--line); }
td { vertical-align:top; padding:10px 12px; border-bottom:1px solid var(--line); }
tr:last-child td { border-bottom:0; }
td.id { width:130px; font-family: ui-monospace, Consolas, monospace; font-size:12px; color:var(--muted); }
.kind { display:inline-block; margin-top:4px; padding:1px 8px; border-radius:999px; background:#eef0f3; color:#3a3a3c; font-family:inherit; font-size:12px; }
.dup { display:block; margin-top:4px; color:#9a6b00; font-size:12px; }
td.old { width:42%; }
.where { margin-top:4px; color:#a1a1a6; font-size:12px; font-family: ui-monospace, Consolas, monospace; }
td.new textarea { width:100%; padding:7px 10px; border:1px solid var(--line); border-radius:8px; font:inherit; resize:vertical; background:#fff; }
td.new .memo { width:100%; margin-top:6px; padding:5px 10px; border:1px dashed var(--line); border-radius:8px; font:inherit; font-size:13px; color:var(--muted); }
tr.changed td { background:var(--chg); }
tr.changed td.id { box-shadow: inset 4px 0 0 var(--chgline); }
tr.hide { display:none; }
#zoom { position:fixed; inset:0; background:rgba(0,0,0,.8); display:none; align-items:flex-start; justify-content:center; overflow:auto; z-index:9; padding:30px; cursor:zoom-out; }
#zoom img { max-width:min(1280px, 100%); border-radius:8px; }
@media (max-width: 900px) { .wrap { grid-template-columns:1fr; } nav { display:none; } td.old { width:auto; } }
</style></head><body>
<header>
  <h1>화면 문구 수정</h1>
  <span class="stat">전체 <b>%TOTAL%</b>개 · 고친 것 <b id="nchg">0</b>개</span>
  <input type="search" id="q" placeholder="문구 찾기 (예: 집 PC, 저장)">
  <label><input type="checkbox" id="onlychg"> 고친 것만</label>
  <button class="primary" id="export">수정본 내보내기</button>
</header>
<div class="wrap">
<nav>%NAV%</nav>
<main>
<div class="intro">
  <p><b>쓰는 법</b>: 오른쪽 칸의 문구를 고치면 노랗게 표시되고, 이 브라우저에 자동으로 저장돼요 (창을 닫아도 남아요).</p>
  <p><mark>{…}</mark> 부분은 프로그램이 채워 넣는 값(숫자, 이름, 시간)이에요. 문장 안에서 위치는 옮겨도 되지만 지우지는 말아 주세요. <mark>{요청됨/만드는 중}</mark>처럼 / 로 나뉜 것은 상황에 따라 그중 하나가 들어가요.</p>
  <p>지우고 싶은 문구는 칸을 비우거나 메모에 "삭제"라고 적어 주세요. 다 고치면 위의 <b>[수정본 내보내기]</b>로 파일을 받아 저에게 주세요. 그 파일대로 앱에 반영할게요.</p>
  <p>화면 사진은 12/26 기준이고, 누르면 크게 보여요. 상황에 따라서만 나오는 문구(오류, 진행 중 안내)는 사진에 없을 수 있어요.</p>
</div>
%BODY%
</main></div>
<div id="zoom"><img alt=""></div>
<script>
const DATA = %DATA%;
const KEY = 'rp-copy-edit-v1';
const saved = JSON.parse(localStorage.getItem(KEY) || '{}');
const rows = [...document.querySelectorAll('tr[data-id]')];
function mark(tr) {
  const ta = tr.querySelector('textarea'), memo = tr.querySelector('.memo');
  tr.classList.toggle('changed', ta.value !== ta.dataset.old || memo.value.trim() !== '');
}
function count() {
  const chg = rows.filter(r => r.classList.contains('changed'));
  document.getElementById('nchg').textContent = chg.length;
  document.querySelectorAll('[data-count]').forEach(el => {
    const sec = el.dataset.count, all = rows.filter(r => r.dataset.sec === sec), c = all.filter(r => r.classList.contains('changed')).length;
    el.textContent = c ? `${c}/${all.length}` : all.length; el.classList.toggle('has', c > 0);
  });
}
function store() {
  const out = {};
  for (const tr of rows) {
    const ta = tr.querySelector('textarea'), memo = tr.querySelector('.memo');
    if (ta.value !== ta.dataset.old || memo.value.trim()) out[tr.dataset.id] = { new: ta.value, memo: memo.value };
  }
  localStorage.setItem(KEY, JSON.stringify(out));
}
for (const tr of rows) {
  const s = saved[tr.dataset.id], ta = tr.querySelector('textarea'), memo = tr.querySelector('.memo');
  if (s) { ta.value = s.new; memo.value = s.memo || ''; }
  mark(tr);
  const on = () => { mark(tr); store(); count(); };
  ta.addEventListener('input', on); memo.addEventListener('input', on);
}
count();
function filter() {
  const q = document.getElementById('q').value.trim(), only = document.getElementById('onlychg').checked;
  for (const tr of rows) {
    const ta = tr.querySelector('textarea');
    const hit = !q || ta.dataset.old.includes(q) || ta.value.includes(q) || tr.dataset.id.includes(q.toUpperCase());
    tr.classList.toggle('hide', !hit || (only && !tr.classList.contains('changed')));
  }
  document.querySelectorAll('section').forEach(sec => { sec.style.display = sec.querySelector('tr[data-id]:not(.hide)') ? '' : 'none'; });
}
document.getElementById('q').addEventListener('input', filter);
document.getElementById('onlychg').addEventListener('change', filter);
document.getElementById('export').addEventListener('click', () => {
  const out = {};
  for (const tr of rows) {
    if (!tr.classList.contains('changed')) continue;
    const id = tr.dataset.id, ta = tr.querySelector('textarea'), memo = tr.querySelector('.memo');
    out[id] = { new: ta.value, memo: memo.value, old: DATA[id].old, file: DATA[id].file, line: DATA[id].line };
  }
  const n = Object.keys(out).length;
  if (!n) { alert('아직 고친 문구가 없어요.'); return; }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], { type: 'application/json' }));
  const d = new Date(); a.download = `문구_수정본_${d.getMonth() + 1}${String(d.getDate()).padStart(2, '0')}_${String(d.getHours()).padStart(2, '0')}${String(d.getMinutes()).padStart(2, '0')}.json`;
  a.click();
});
const zoom = document.getElementById('zoom');
document.querySelectorAll('figure img').forEach(img => img.addEventListener('click', () => { zoom.querySelector('img').src = img.src; zoom.style.display = 'flex'; }));
zoom.addEventListener('click', () => { zoom.style.display = 'none'; });
</script>
</body></html>'''

if __name__ == '__main__':
    main()
