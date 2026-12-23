// Landing page (12/23 user): the first screen before "내 공간". Later the way in for login and other tools.
import { h } from './dom';

export function mountLanding(root: HTMLElement, nav: { start: () => void; newRoom: () => void }): void {
  root.replaceChildren(h('div', { class: 'landing' },
    h('section', { class: 'hero' },
      h('p', { class: 'eyebrow' }, 'Room Planner'),
      h('h1', {}, '사진 한 장으로 방을 만들고, 가구를 놓아 보세요'),
      h('p', { class: 'lead' }, '도면도 줄자도 필요 없어요. 360 카메라로 찍으면 방 모양과 크기를 자동으로 만들어요.'),
      h('div', { class: 'actions' },
        h('button', { type: 'button', class: 'btn primary big', onclick: nav.start }, '시작하기 →'),
        h('button', { type: 'button', class: 'btn big', onclick: nav.newRoom }, '새 방 만들기'))),
    h('ol', { class: 'steps' },
      h('li', {}, h('b', {}, '방 만들기'), h('span', {}, '360 카메라로 찍고 노트북에 연결')),
      h('li', {}, h('b', {}, '모양 확인'), h('span', {}, '벽 길이·높이를 확인하고 고치기')),
      h('li', {}, h('b', {}, '가구 놓기'), h('span', {}, '가구 사진 → 3D, 끌어서 배치')))));
}
