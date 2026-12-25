// 一点点 DOM 小工具。面板不引任何第三方库，这些够用。

export const $ = (id) => document.getElementById(id);

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

/** 拼 innerHTML 之前先转义：文件名、番号、目录名里都可能出现 < > " */
export function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (c) => ESCAPES[c]);
}

/** 只有本来就在底部时才自动跟随，用户往上翻看历史时不打扰 */
export function nearBottom(el) {
  return el.scrollHeight - el.scrollTop - el.clientHeight < 48;
}

// 日志框最多留这么多字符。浏览器里堆几十万字会明显变卡，
// 而完整日志本来就在 JavSP.log / panel.log 里，这里只保留最近的。
const MAX_LOG_CHARS = 300000;
const TRIM_NOTE = '…（更早的日志已省略，完整内容见日志文件）\n';

// 记下每个日志框当前有多少字，避免每次追加都去读 textContent（那是 O(n)）
const sizes = new WeakMap();

/** 往日志框追加一段文本；用户本来在底部就跟着滚，否则不打扰 */
export function appendLog(el, text) {
  if (!text) return;
  const stick = nearBottom(el);
  el.appendChild(document.createTextNode(text));
  let size = (sizes.get(el) || 0) + text.length;
  if (size > MAX_LOG_CHARS) {
    el.textContent = TRIM_NOTE + el.textContent.slice(-Math.floor(MAX_LOG_CHARS / 2));
    size = el.textContent.length;
  }
  sizes.set(el, size);
  if (stick) el.scrollTop = el.scrollHeight;
}

/** 清空日志框（同时把长度计数归零，别让下次追加误判成超限） */
export function clearLogBox(el) {
  el.textContent = '';
  sizes.delete(el);
}
