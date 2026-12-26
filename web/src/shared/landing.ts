// Landing page (12/23 user): the first screen before "내 공간". Later the way in for login and other tools.
import { h } from './dom';
import roomArt from '../assets/landing-room.svg'; // 12/26 user: the landing looked empty -> one illustration

export function mountLanding(root: HTMLElement, nav: { start: () => void; newRoom: () => void }): void {
  root.replaceChildren(h('div', { class: 'landing' },
    h('section', { class: 'hero hero-art' },
      h('div', { class: 'hero-text' },
      h('p', { class: 'eyebrow' }, 'Room Planner'),
      h('h1', {}, '사진과 영상으로 방을 만들고, 가구를 놓아 보세요'),
      h('p', { class: 'lead' }, '도면도 줄자도 필요 없어요. 360 카메라로 찍으면 방 모양과 크기를 자동으로 만들어요.'),
      h('div', { class: 'actions' },
        h('button', { type: 'button', class: 'btn primary big', onclick: nav.start }, '시작하기 →'),
        h('button', { type: 'button', class: 'btn big', onclick: nav.newRoom }, '새 방 만들기'))),
      h('img', { class: 'hero-img', src: roomArt, alt: '360 카메라로 찍은 방에 가구를 놓은 그림', width: 560, height: 440 })),
    h('ol', { class: 'steps' },
      h('li', {}, h('b', {}, '방 만들기'), h('span', {}, '360 카메라로 찍고 PC에 연결')),
      h('li', {}, h('b', {}, '모양 확인'), h('span', {}, '벽 길이·높이를 확인하고 고치기')),
      h('li', {}, h('b', {}, '가구 놓기'), h('span', {}, '가구 사진을 3D모델로. 끌어서 배치')))));
}
