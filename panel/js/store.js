// 各功能区共享的状态。
//
// 只放"跨区要用"的东西：按钮可用性、顶部状态条都要读它们。
// 集中在一处，是为了避免"整理区存一份 running、工具区存一份 toolRunning，
// 两份对不上"这种情况。功能区私有的东西（表单值、日志 offset）留在各自模块里。

export const state = {
  connected: true,     // 面板进程是否连得上
  running: false,      // 整理任务在跑
  stopping: false,     // 已请求优雅停止，等当前影片跑完
  exit: null,          // 整理任务退出码：null = 未开始/运行中
  workers: 1,
  progress: null,      // { total, started, ok, failed, processed }
  elapsed: 0,          // 秒
  eta: null,           // 预计剩余秒数；null = 还在算
  net: null,           // 最近一次网络检测结果
  netRunning: false,
  toolRunning: false,  // 验证工具 / 修复 / 补刮削（后端共用一个槽位）
  toolName: null,
  toolCode: null,
  toolProgress: null,  // 补刮削进度 { done, total, ok, skip, fail }
  health: null,        // 最近一次库健康扫描结果
  healthBusy: false,
  metatube: null,      // /api/metatube 的最近一次结果
  mtBusy: false,       // 正在启动/停止 metatube
};

const listeners = new Set();

/** 注册一个"状态变了就重画"的回调；返回取消函数 */
export function onSync(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** 通知所有订阅者重画。约定：改完 state 就调一次，别指望别人来读 */
export function sync() {
  for (const fn of listeners) fn();
}

// 动作改了服务端状态（开工、停止、启动工具……）之后，界面不该等下一轮轮询
// 才更新 —— 空闲时轮询间隔有 2.5 秒。main.js 注册一个"立刻取一次"的回调，
// 功能区只管调 refresh()，不用知道轮询是怎么组织的。
let refreshHandler = null;

export function onRefresh(fn) {
  refreshHandler = fn;
}

export function refresh() {
  if (refreshHandler) refreshHandler();
}
