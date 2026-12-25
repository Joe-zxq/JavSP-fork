// 面板后端的统一出口：所有请求都走这里。
//
// 失败有两种：面板进程没了（fetch 直接抛错），和接口返回了非 200。
// 两种都统一成 { ok: false, msg }，调用方不用各自 try/catch，
// 也不用在每个功能区里判断"是不是黑窗口被关了"。

/** 面板进程连不上时返回的固定结构；__down 让轮询能认出"断线"而不是"业务失败" */
const DOWN = { ok: false, __down: true, msg: '面板进程已断开（黑窗口被关了？）' };

/**
 * @param {string} path 接口路径，例如 '/api/status?offset=0'
 * @param {object} [body] 传了就用 POST + JSON，不传就是 GET
 * @returns {Promise<object>} 后端 JSON，或 { ok:false, msg, __down? }
 */
export async function api(path, body) {
  const opt = body === undefined
    ? {}
    : {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      };
  try {
    const r = await fetch(path, opt);
    if (!r.ok) return { ok: false, msg: `接口 ${path} 返回 ${r.status}` };
    return await r.json();
  } catch (e) {
    // fetch 抛错只有两种情况：面板进程没了，或者返回的不是 JSON。
    // 两种都不该让控制台刷一堆未捕获异常。
    return { ...DOWN };
  }
}
