// 界面反馈：提示条 + 按钮防重复点击。

import { refresh, sync } from './store.js';

/**
 * 右下角提示条。错误、警告、普通通知都走这里，不再用 alert 打断操作。
 * 点击提示条可以立刻关掉；错误留得久一点，方便看清。
 *
 * @param {string} msg
 * @param {'info'|'warn'|'error'} [kind]
 */
export function toast(msg, kind = 'info') {
  const box = document.getElementById('toasts');
  if (!box || !msg) return;
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.setAttribute('role', kind === 'error' ? 'alert' : 'status');
  el.textContent = msg;
  el.addEventListener('click', () => el.remove());
  box.appendChild(el);
  // 最多同时留 4 条，别让一串失败把屏幕盖住
  while (box.children.length > 4) box.firstElementChild.remove();
  setTimeout(() => el.remove(), kind === 'error' ? 8000 : 4000);
}

/**
 * 给按钮加"忙"标记：正在处理时不让重复点，结束后触发一次全局重画，
 * 由 main.js 按当前状态恢复 disabled —— 所以这里不自己还原 disabled，
 * 否则会和"任务其实已经开始了"这类状态打架。
 *
 * @param {HTMLElement} btn
 * @param {() => any} fn
 */
export async function withBusy(btn, fn) {
  if (!btn || btn.dataset.busy === '1') return;
  btn.dataset.busy = '1';
  btn.disabled = true;
  try {
    return await fn();
  } finally {
    delete btn.dataset.busy;
    sync();
    // 多数按钮背后是一次会改服务端状态的动作：立刻取一次状态，
    // 别让界面停在"点完了但还没变"的半秒里
    refresh();
  }
}
