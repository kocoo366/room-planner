// Tiny DOM helper (no framework, CLAUDE.md section 3).
type Attrs = Record<string, string | number | boolean | ((e: Event) => void) | undefined>;

export function h<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Attrs = {},
  ...children: (Node | string | null | undefined | false)[]
): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === false) continue;
    if (typeof v === 'function') el.addEventListener(k.replace(/^on/, ''), v);
    else if (v === true) el.setAttribute(k, '');
    else el.setAttribute(k, String(v));
  }
  for (const c of children) if (c !== null && c !== undefined && c !== false) el.append(c);
  return el;
}

/** Hidden file input + visible button. `capture` opens the camera directly (one shot per tap on Android). */
export function fileButton(label: string, opts: { multiple?: boolean; capture?: boolean }, onFiles: (files: File[]) => void): HTMLElement {
  const input = h('input', {
    type: 'file',
    accept: 'image/*',
    multiple: !!opts.multiple,
    capture: opts.capture ? 'environment' : undefined,
    style: 'display:none',
  });
  input.addEventListener('change', () => {
    const files = Array.from(input.files ?? []);
    input.value = ''; // allow picking the same file again
    if (files.length) onFiles(files);
  });
  const btn = h('button', { type: 'button', class: 'btn', onclick: () => input.click() }, label);
  return h('span', {}, btn, input);
}

/** Page numbers under a list (12/23 user: lists grow, phones scroll forever). Empty when one page is enough. */
export function pager(total: number, page: number, size: number, onPage: (p: number) => void): HTMLElement | '' {
  const pages = Math.ceil(total / size);
  if (pages <= 1) return '';
  const btn = (label: string, p: number, extra = '') =>
    h('button', { type: 'button', class: `pg${extra}`, disabled: p < 0 || p >= pages, onclick: () => onPage(p), 'aria-label': `${p + 1}쪽` }, label);
  const nums: HTMLElement[] = [];
  for (let p = 0; p < pages; p++) {
    // first, last and the neighbours of the current page; gaps as …
    if (p === 0 || p === pages - 1 || Math.abs(p - page) <= 1) nums.push(btn(String(p + 1), p, p === page ? ' on' : ''));
    else if (nums.length && nums[nums.length - 1].textContent !== '…') nums.push(h('span', { class: 'pg-gap' }, '…'));
  }
  return h('nav', { class: 'pager', 'aria-label': '쪽' }, btn('‹', page - 1), ...nums, btn('›', page + 1));
}

/** Modal sheet (no browser dialogs). Returns close(). */
export function sheet(title: string, body: Node, onClose?: () => void): () => void {
  const close = () => { wrap.remove(); document.removeEventListener('keydown', esc); onClose?.(); };
  const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
  const wrap = h('div', { class: 'sheet-wrap', onclick: (e: Event) => { if (e.target === wrap) close(); } },
    h('div', { class: 'sheet', role: 'dialog', 'aria-label': title },
      h('div', { class: 'sheet-head' }, h('h2', {}, title), h('button', { type: 'button', class: 'icon-btn', 'aria-label': '닫기', onclick: () => close() }, '×')),
      body));
  document.addEventListener('keydown', esc);
  document.body.append(wrap);
  return close;
}
