// 12/26 (user: "press again within a few seconds" is not a confirmation; show a modal): one confirm dialog for
// deletes and for leaving unsaved changes. Native <dialog> (focus trap, Esc = cancel), styled like the app.
import { h } from './dom';

export interface ConfirmOpts { title: string; body?: string; ok: string; cancel?: string; danger?: boolean }

export function confirmModal(o: ConfirmOpts): Promise<boolean> {
  return new Promise((resolve) => {
    const cancel = h('button', { type: 'button', class: 'btn' }, o.cancel ?? '취소');
    const ok = h('button', { type: 'button', class: o.danger ? 'btn danger' : 'btn primary' }, o.ok);
    const dlg = h('dialog', { class: 'modal' },
      h('h3', {}, o.title),
      o.body ? h('p', { class: 'hint' }, o.body) : null,
      h('div', { class: 'modal-actions' }, cancel, ok));
    let done = false;
    const close = (v: boolean) => {
      if (done) return;
      done = true;
      window.removeEventListener('hashchange', onHash);
      dlg.close();
      dlg.remove();
      resolve(v);
    };
    cancel.addEventListener('click', () => close(false));
    ok.addEventListener('click', () => close(true));
    dlg.addEventListener('cancel', (e) => { e.preventDefault(); close(false); }); // Esc
    dlg.addEventListener('click', (e) => { if (e.target === dlg) close(false); }); // tap outside the box
    const onHash = () => close(false); // the page changed underneath (browser back): never leave the box open
    window.addEventListener('hashchange', onHash, { once: true });
    document.body.append(dlg);
    dlg.showModal();
    cancel.focus(); // a stray Enter does not delete
  });
}
