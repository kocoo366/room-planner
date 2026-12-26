"""12/26 (user: review and rewrite every text a user can see): extract every Hangul string literal from web/src
(*.ts) and web/index.html -> one JSON list {id, file, line, screen, kind, text, context}. scripts/copy_sheet_html.py
turns it into the editing page. The user's edits come back as a JSON file {id: new text} and are applied by hand.

  python scripts/copy_sheet.py > C:/dev/rp-data/copy/strings.json
"""
import json
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'web')
HANGUL = re.compile('[\uac00-\ud7a3]')

SCREENS = [  # (file prefix, screen name, order)
    ('index.html', '공통: 위쪽 막대·메뉴·화면 틀', 0),
    ('src/main.ts', '공통: 화면 이동 확인 창', 1),
    ('src/shared/modal.ts', '공통: 확인 창 기본 버튼', 2),
    ('src/shared/landing.ts', '첫 화면', 3),
    ('src/shared/home.ts', '홈 (내 공간)', 4),
    ('src/shared/sent-captures.ts', '홈·최근 작업: 집 PC로 보냄', 5),
    ('src/shared/jobs-panel.ts', '최근 작업 목록', 6),
    ('src/capture/room.ts', '새 방 만들기', 7),
    ('src/capture/camera-import.ts', '새 방 만들기: 카메라에서 가져오기', 8),
    ('src/capture/auto.ts', '새 방 만들기: 태블릿 자동 촬영', 9),
    ('src/room/editor.ts', '1단계 모양 확인', 10),
    ('src/room/merge-ui.ts', '1단계: 지점 합치기', 11),
    ('src/room/', '1단계: 방 모양 (기타)', 12),
    ('src/editor/layout.ts', '2단계 가구 놓기 · 3단계 완성 보기', 13),
    ('src/editor/', '2단계: 내보내기·검사 (기타)', 14),
    ('src/shared/video.ts', '2단계: 3D 메시·3DGS 안내', 15),
    ('src/furniture/', '가구 추가', 16),
    ('src/shared/furniture-defaults.ts', '가구 종류 이름', 17),
    ('src/shared/station-badge.ts', '위쪽 [집 PC] 메뉴', 18),
    ('src/shared/sensor-check.ts', '도구: 센서 확인', 19),
    ('src/shared/', '공통 (기타)', 20),
    ('src/api/', '오류 메시지 (서버)', 21),
    ('src/', '기타', 22),
]


def screen_of(rel):
    for pre, name, order in SCREENS:
        if rel.startswith(pre):
            return name, order
    return '기타', 99


def kind_of(line, before):
    s = line + ' ' + before
    if 'throw new Error' in s or '실패' in line and 'Error' in s:
        return '오류'
    if 'confirmModal' in before or re.search(r"\b(title|body|ok|cancel):\s*['`]", line) and 'confirm' in before:
        return '확인 창'
    if re.search(r"\btitle:\s*['`\"]", line) or "'aria-label'" in line:
        return '마우스 올리면 나오는 설명'
    if 'placeholder' in line:
        return '입력 칸 안내'
    if "h('button'" in line or 'class: \'btn' in line or 'Btn' in line.split('=')[0]:
        return '버튼'
    if re.search(r"h\('h[1-3]'", line) or 'summary' in line:
        return '제목'
    if 'status.textContent' in line or 'say(' in line or 'status' in before[-80:]:
        return '안내 줄 (진행·결과)'
    if "class: 'hint" in line or 'hint' in line:
        return '도움말'
    return '화면 문구'


def strings_ts(src):
    """(start offset, text) of string literals; template ${...} shown as {…}. Skips comments."""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith('//', i):
            i = src.find('\n', i)
            i = n if i < 0 else i
            continue
        if src.startswith('/*', i):
            j = src.find('*/', i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in '\'"':
            j, buf = i + 1, []
            while j < n and src[j] != c:
                if src[j] == '\\' and j + 1 < n:
                    buf.append({'n': '\n', 't': '\t'}.get(src[j + 1], src[j + 1]))
                    j += 2
                    continue
                if src[j] == '\n':
                    break
                buf.append(src[j])
                j += 1
            out.append((i, ''.join(buf)))
            i = j + 1
            continue
        if c == '`':
            j, buf = i + 1, []
            while j < n and src[j] != '`':
                if src[j] == '\\' and j + 1 < n:
                    buf.append(src[j + 1])
                    j += 2
                    continue
                if src.startswith('${', j):
                    depth, k = 1, j + 2
                    while k < n and depth:
                        depth += {'{': 1, '}': -1}.get(src[k], 0)
                        k += 1
                    expr = src[j + 2:k - 1]
                    # a nested literal with Hangul inside ${...} (e.g. cond ? '요청됨' : '만드는 중') stays readable
                    inner = [t for _, t in strings_ts(expr) if HANGUL.search(t)]
                    buf.append('{' + ('/'.join(inner) if inner else '…') + '}')
                    j = k
                    continue
                buf.append(src[j])
                j += 1
            out.append((i, ''.join(buf)))
            i = j + 1
            continue
        i += 1
    return out


def main():
    items = []
    for dp, _, fs in os.walk(os.path.join(ROOT, 'src')):
        for f in sorted(fs):
            if not f.endswith('.ts'):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, ROOT).replace('\\', '/')
            src = open(p, encoding='utf-8').read()
            seen = set()
            for off, text in strings_ts(src):
                if not HANGUL.search(text):
                    continue
                line_no = src.count('\n', 0, off) + 1
                ls = src.rfind('\n', 0, off) + 1
                le = src.find('\n', off)
                line = src[ls:le if le >= 0 else None].strip()
                before = src[max(0, off - 400):off]
                key = (line_no, text)
                if key in seen:
                    continue
                seen.add(key)
                scr, order = screen_of(rel)
                items.append({'file': rel, 'line': line_no, 'screen': scr, 'order': order, 'kind': kind_of(line, before),
                              'text': text, 'context': line[:220]})
    html = open(os.path.join(ROOT, 'index.html'), encoding='utf-8').read()
    for m in re.finditer(r'>([^<>]*[\uac00-\ud7a3][^<>]*)<|(?:title|aria-label|placeholder)="([^"]*[\uac00-\ud7a3][^"]*)"', html):
        text = (m.group(1) or m.group(2)).strip()
        line_no = html.count('\n', 0, m.start()) + 1
        items.append({'file': 'index.html', 'line': line_no, 'screen': SCREENS[0][1], 'order': 0,
                      'kind': '화면 문구' if m.group(1) else '마우스 올리면 나오는 설명', 'text': text,
                      'context': html.splitlines()[line_no - 1].strip()[:220]})
    items.sort(key=lambda x: (x['order'], x['file'], x['line']))
    for k, it in enumerate(items, 1):
        it['id'] = f"T{k:04d}"
    json.dump(items, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
