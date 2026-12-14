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
