let offset = 0;
let running = false;
let netState = null;

function $(id) { return document.getElementById(id); }

async function api(path, body) {
  const opt = body ? {method: 'POST', headers: {'Content-Type': 'application/json'},
                      body: JSON.stringify(body)} : {};
  try {
    const r = await fetch(path, opt);
    return await r.json();
  } catch (e) {
    // 面板进程被关掉时，别让控制台刷一堆未捕获异常
    return {__down: true, ok: false, msg: '面板进程已断开（黑窗口被关了？）'};
  }
}

// 只有本来就在底部时才自动跟随，用户往上翻看历史时不打扰
function nearBottom(el) {
  return el.scrollHeight - el.scrollTop - el.clientHeight < 48;
}

function appendLog(el, text) {
  el.appendChild(document.createTextNode(text));
}

async function browse(kind) {
  const cur = $(kind).value;
  const r = await api('/api/browse', {initial: cur});
  if (r.path) $(kind).value = r.path;
}

function renderNet(net, busy) {
  const badge = $('netBadge');
  let cls = 'net';
  let text = '未检测';
  if (busy) {
    cls = 'net busy';
    text = '检测中…';
  } else if (net && net.ok) {
    cls = 'net ok';
    text = '日本 ' + (net.ip || '') + ' ✓';
  } else if (net) {
    cls = 'net bad';
    const why = net.country && net.country !== 'JP'
      ? ('出口是 ' + net.country)
      : (net.error || '网络不通');
    text = '检测未通过：' + why;
  }
  badge.className = cls;
  badge.textContent = text;
  badge.title = text;   // 文字太长被省略号截断时，悬停能看全
}

async function netcheck() {
  $('btnNet').disabled = true;
  renderNet(null, true);
  const r = await api('/api/netcheck', {});
  if (!r.ok) { alert(r.msg); $('btnNet').disabled = false; return; }
  // 轮询等结果
  for (let i = 0; i < 120; i++) {
    await new Promise(res => setTimeout(res, 500));
    const st = await api('/api/net');
    if (!st.running) {
      netState = st.net;
      renderNet(netState, false);
      $('btnNet').disabled = false;
      return;
    }
  }
  $('btnNet').disabled = false;
}

async function start() {
  const scan = $('scan').value.trim();
  const output = $('output').value.trim();
  const pattern = $('pattern').value.trim() || '{actress}/[{num}] {title}';
  const workers = parseInt($('workers').value, 10) || 1;
  if (!scan || !output) { alert('请先填写扫描目录和输出根目录'); return; }
  if (!netState || !netState.ok) {
    const tip = netState
      ? '网络检测未通过（' + (netState.country && netState.country !== 'JP'
          ? '出口是 ' + netState.country : (netState.error || '网络不通')) + '）。'
      : '还没有做网络检测。';
    if (!confirm(tip + '\n\n现在开始整理大概率全部失败，仍然继续？')) return;
  }
  offset = 0; $('log').textContent = '';
  const r = await api('/api/start', {scan, output, pattern, workers});
  if (!r.ok) alert(r.msg);
}

async function stop() {
  const r = await api('/api/stop', {});
  if (!r.ok) alert(r.msg);
  else $('statusText').textContent = '正在停止…（当前影片跑完就退出）';
}

async function forceStop() {
  if (!confirm('强制结束会中断正在复制的文件，可能留下残缺文件。\n确定要强制结束吗？')) return;
  const r = await api('/api/force-stop', {});
  if (!r.ok) alert(r.msg);
}

function clearLog() { offset = 0; $('log').textContent = ''; }

// ---------- 验证工具 ----------
let toolOffset = 0;
let toolRunning = false;
let toolActive = false;   // 有工具在跑/刚跑完时才轮询，空闲不打扰
let toolTail = 0;         // 结束后多轮询两次，避免漏掉最后几行输出

async function runTool(name) {
  if (running) { alert('整理任务正在运行，等它结束再跑工具'); return; }
  if (toolRunning) { alert('已有工具在运行'); return; }
  toolOffset = 0;
  toolTail = 0;
  toolActive = true;
  $('toolLog').hidden = false;
  $('toolLog').textContent = '';
  const r = await api('/api/tool/start', {name, root: $('output').value.trim()});
  if (!r.ok) { alert(r.msg); toolActive = false; return; }
  pollTool();
}

async function stopTool() {
  const r = await api('/api/tool/stop', {});
  if (!r.ok) alert(r.msg);
}

async function pollTool() {
  if (!toolActive) return;
  const r = await api('/api/tool/status?offset=' + toolOffset);
  if (r.__down) { toolActive = false; return; }
  const pre = $('toolLog');
  if (r.log) {
    const stick = nearBottom(pre);
    appendLog(pre, r.log);
    toolOffset = r.total;
    if (stick) pre.scrollTop = pre.scrollHeight;
  }
  toolRunning = r.running;
  $('btnToolStop').disabled = !r.running;
  const busy = r.running;
  $('btnQuick').disabled = busy || running;
  $('btnE2e').disabled = busy || running;
  $('btnAudit').disabled = busy || running;
  $('btnFixAll').disabled = busy || running;
  $('btnBackfill').disabled = busy || running;
  $('btnBfStop').disabled = !(r.running && r.name === 'backfill');

  // 补刮削进度
  if (backfillActive || (r.name === 'backfill' && r.running)) {
    $('bfProgress').hidden = false;
    renderBackfillProgress(r.progress);
    if (r.running) {
      $('bfText').textContent = '补刮削中…';
    } else {
      backfillActive = false;
      const p = r.progress || {};
      $('bfText').textContent = '完成：补齐 ' + (p.ok || 0) +
        '，没补到 ' + (p.skip || 0) + '，失败 ' + (p.fail || 0);
      if (!bfRescanned) {
        bfRescanned = true;
        scanHealth();
        bfRescanned = false;
      }
    }
  }

  // 一键修复结束 → 自动重新扫一次，让数字立刻更新
  if (fixingAll && !r.running && r.code !== null && r.code !== undefined) {
    fixingAll = false;
    $('fixText').textContent = '修复完成，正在重新扫描…';
    await scanHealth();
    $('fixText').textContent = '修复完成';
  }
  if (r.running) {
    toolTail = 0;
    $('toolText').textContent = '运行中…';
  } else if (r.code === 0) {
    $('toolText').textContent = '完成（通过）';
  } else if (r.code !== null && r.code !== undefined) {
    $('toolText').textContent = '完成（有失败项，见下方输出）';
  } else {
    $('toolText').textContent = '空闲';
  }
  if (!r.running) {
    // 子进程刚退出时，读取线程可能还有最后一块没落盘，多等两轮再停
    toolTail += 1;
    if (toolTail >= 2) toolActive = false;
  } else {
    toolTail = 0;
  }
}

let reports = [];
let wasRunning = false;

function renderProgress(p, elapsed, eta) {
  const fill = $('pfill'), text = $('pText');
  if (!p || !p.total) { fill.style.width = '0%'; text.textContent = '—'; return; }
  const pct = Math.max(0, Math.min(100, Math.round(p.processed / p.total * 100)));
  fill.style.width = pct + '%';
  let s = p.processed + '/' + p.total + '（' + pct + '%）· 已用 '
        + Math.round((elapsed || 0) / 60) + ' 分';
  if (p.processed >= p.total) s = p.processed + '/' + p.total + '（100%）· 用时 '
        + Math.round((elapsed || 0) / 60) + ' 分';
  else if (eta === null || eta === undefined) s += ' · 剩余时间计算中';
  else s += ' · 预计还剩 ' + Math.max(1, Math.round(eta / 60)) + ' 分';
  if (p.failed) s += ' · 失败 ' + p.failed;
  text.textContent = s;
}

async function loadReports() {
  const r = await api('/api/reports');
  reports = r.reports || [];
  const sel = $('reportSel');
  sel.innerHTML = reports.length
    ? reports.map((x, i) => '<option value="' + i + '">' + x.id.replace('run-', '')
        + ' · ' + x.ok + '/' + x.total + '</option>').join('')
    : '<option>暂无记录</option>';
  showReport();
}

function showReport() {
  const i = parseInt($('reportSel').value || '0', 10);
  const d = reports[i];
  const pre = $('reportLog');
  if (!d) { $('reportText').textContent = '—'; pre.style.display = 'none'; return; }
  $('reportText').textContent = '成功 ' + d.ok + '/' + d.total + '，失败 ' + d.failed
    + '，用时 ' + Math.round((d.duration_sec || 0) / 60) + ' 分';
  pre.style.display = 'block';
  pre.textContent = (d.failures && d.failures.length)
    ? d.failures.map(f => '#' + f.shard + ' ' + f.file + '\n    ' + f.reason).join('\n')
    : '本次没有失败项';
}

// ---------- MetaTube（可选数据源）----------
let mtLast = 0;
let mtBusy = false;

function renderMetatube(r) {
  if (!r || r.__down) return;
  const el = $('mtBadge');
  let cls = 'net', text, tip;
  if (r.alive) {
    cls = 'net ok';
    text = 'MetaTube 运行中' + (r.pid ? '（PID ' + r.pid + '）' : '');
    tip = '服务地址 ' + r.server + (r.managed ? '；由面板启动' : '；不是面板启动的，面板只能看不能停');
  } else if (!r.exe) {
    cls = 'net bad';
    text = 'MetaTube 缺 exe';
    tip = '找不到 ' + (r.dir || 'tools\\metatube') + '\\metatube-server.exe';
  } else {
    text = 'MetaTube 未启动';
    tip = '可选源：点「启动 MetaTube」拉起（约 130MB 内存）；不启动时 JavSP 自动跳过该源';
  }
  el.className = cls;
  el.textContent = text;
  el.title = tip;

  const bS = $('btnMtStart'), bT = $('btnMtStop');
  bS.disabled = r.alive || mtBusy || !r.exe;
  bT.disabled = !r.alive || !r.managed || mtBusy;
  bT.title = (r.alive && !r.managed)
    ? '这个实例不是面板启动的（PID ' + (r.pid || '?') + '），请用它自己的窗口或任务管理器结束'
    : '停止面板启动的 metatube-server';
}

async function pollMetatube(force) {
  // 平时 15 秒查一次就够，别把本地服务打满；刚点过按钮就立刻查
  if (!force && Date.now() - mtLast < 15000) return;
  mtLast = Date.now();
  renderMetatube(await api('/api/metatube'));
}

async function mtStart() {
  mtBusy = true;
  $('btnMtStart').disabled = true;
  $('mtBadge').className = 'net busy';
  $('mtBadge').textContent = 'MetaTube 启动中…';
  const r = await api('/api/metatube/start', {});
  mtBusy = false;
  await pollMetatube(true);
  if (!r.ok) alert(r.msg);
}

async function mtStop() {
  mtBusy = true;
  $('btnMtStop').disabled = true;
  const r = await api('/api/metatube/stop', {});
  mtBusy = false;
  await pollMetatube(true);
  if (!r.ok) alert(r.msg);
}

async function poll() {
  const r = await api('/api/status?offset=' + offset);
  if (r.__down) {
    $('statusText').textContent = '面板连接已断开';
    $('dot').className = 'dot';
    return;
  }
  if (r.log) {
    const pre = $('log');
    const stick = nearBottom(pre);
    appendLog(pre, r.log);
    offset = r.total;
    if (stick) pre.scrollTop = pre.scrollHeight;
  }
  running = r.running;
  $('dot').className = 'dot' + (running ? ' run' : '');
  $('btnStart').disabled = running;
  $('btnStop').disabled = !running;
  if (running && r.stopping) {
    const done = (r.exits || []).filter(x => x !== null && x !== undefined).length;
    const total = (r.exits || []).length || 1;
    $('statusText').textContent = '正在停止…（' + done + '/' + total + ' 个进程已退出，其余跑完当前影片后退出）';
  } else if (running) {
    $('statusText').textContent = '运行中…' + (r.workers > 1 ? ('（' + r.workers + ' 进程）') : '');
  } else if (r.stopping) {
    $('statusText').textContent = r.exit === 0
      ? '已停止（各进程都跑完了当前影片，可再次开始继续）'
      : '已停止（有进程异常退出，请看日志）';
  } else if (r.exit === null) {
    $('statusText').textContent = '空闲';
  } else if (r.exit === 0) {
    $('statusText').textContent = '已完成';
  } else {
    $('statusText').textContent = '已结束（有进程异常退出，看日志）';
  }
  pollMetatube();
  if (r.netRunning) renderNet(null, true);
  else if (r.net) { netState = r.net; renderNet(r.net, false); }
  if (r.cmd && r.cmd.length && !running && r.exit === null) {
    $('statusText').textContent = '就绪';
  }
  renderProgress(r.progress, r.elapsed, r.eta);
  if (wasRunning && !running) loadReports();   // 刚跑完，刷新历史
  wasRunning = running;
  if (r.toolRunning) toolActive = true;  // 刷新页面后也能接上正在跑的工具
  await pollTool();
  $('btnStart').disabled = running || toolRunning;
}

// ---------- 库健康 ----------
// 只读扫描：调用后端 /api/health，后端再去跑 tools 下各脚本的 report 模式
function renderHealth(data) {
  const body = $('healthBody');
  if (!data || data.error) {
    body.hidden = true;
    $('healthAt').textContent = (data && data.error) || '扫描失败';
    return;
  }
  body.hidden = false;
  lastHealth = data;
  $('healthAt').textContent = '扫描于 ' + new Date().toLocaleTimeString();

  const c = data.checks || {};
  const bf = c.backfill || {};
  const movies = bf.movies || 0;
  const fields = bf.fields || {};

  $('hScore').textContent = data.score == null ? '—' : data.score;
  $('hScore').style.color = data.score >= 80 ? '#3ddc84'
                          : data.score >= 60 ? '#f0d38a' : '#ff8f9c';
  $('hHint').textContent = data.score_hint || '';

  const row = (k, v, bad) =>
    '<div class="hrow"><span class="k">' + k + '</span>' +
    '<span class="v ' + (bad ? 'bad' : 'ok') + '">' + v + '</span></div>';
  const sub = t => '<div class="hsub">' + t + '</div>';

  let html = sub('元数据完整度');
  for (const name of ['评分', '简介', '演员', '时长', '厂牌']) {
    const miss = fields[name];
    if (miss === undefined) continue;
    const have = Math.max(0, movies - miss);
    const pct = movies ? Math.round(have / movies * 100) : 0;
    html += row(name, have + '/' + movies + '（' + pct + '%）' + (miss ? '  · 缺 ' + miss : ''),
                miss > 0);
  }

  html += sub('数据问题');
  // 每项说明：做什么、什么时候需要它
  const issues = [
    ['genre 格式', c.genre, 'genre',
     'genre 里有没有被塞进整串逗号（早期 bug 会把「アナル,デジモ,女子校生」当成一个分类）'],
    ['打码标记', c.censor, 'censor',
     'nfo 的「无码/有码」有没有写反（-U 目录却写了有码）；只修明确写反的，不动「打码情况未知」'],
    ['空壳目录', c.stale, 'stale',
     '有封面/剧照但没有视频的残留目录，通常是整理失败留下的'],
    ['外来元数据', c.foreign, 'foreign',
     'nfo 里有没有 IMDb/TMDB 的残留字段（Jellyfin 误匹配好莱坞片时写进去的）'],
  ];
  for (const [label, item, key, tip] of issues) {
    if (!item) continue;
    const bad = item.count > 0;
    const val = bad ? item.count + ' 个待处理' : '正常';
    html += '<div class="hrow" title="' + tip + '">' +
            '<span class="k">' + label + '</span>' +
            '<span class="v ' + (bad ? 'bad' : 'ok') + '">' + val + '</span>' +
            (bad ? '<button class="mini" onclick="fixOne(\'' + key + '\')">修复</button>' : '') +
            '</div>';
    html += '<div class="hnak">' + tip + '</div>';
  }

  $('hRows').innerHTML = html;
}

// 一键修复：把所有「待处理」的项一次跑完（不含补刮削）
async function fixAll() {
  const root = ($('healthRoot').value || '').trim();
  if (!root) return;
  const c = lastHealth && lastHealth.checks || {};
  const targets = ['stale', 'foreign', 'genre', 'censor'].filter(k => c[k] && c[k].count > 0);
  if (!targets.length) {
    alert('没有需要修复的项目');
    return;
  }
  const names = {stale: '空壳目录', foreign: '外来元数据',
                 genre: 'genre 格式', censor: '打码标记'};
  const list = targets.map(t => names[t]).join('、');
  if (!confirm('将按顺序修复：' + list + '\n\n每个 nfo 修改前会自动备份为 .bak。继续吗？')) return;

  const r = await api('/api/fix', {targets: targets, root: root});
  if (!r || !r.ok) {
    alert('启动失败: ' + ((r && r.msg) || '未知错误'));
    return;
  }
  $('toolLog').hidden = false;
  $('toolText').textContent = '修复中…';
  $('fixText').textContent = '已启动 ' + targets.length + ' 项，完成后自动重新扫描';
  fixingAll = true;
}

// ---------- 补刮削（长任务）----------
async function startBackfill() {
  const root = ($('healthRoot').value || '').trim();
  if (!root) return;
  const todo = (lastHealth && lastHealth.checks &&
                lastHealth.checks.backfill && lastHealth.checks.backfill.count) || 0;
  if (!todo) {
    alert('没有需要补刮的影片');
    return;
  }
  const mins = Math.max(1, Math.round(todo * 1.8 / 60));
  if (!confirm('将联网抓取 ' + todo + ' 部影片的缺失信息，预计约 ' + mins + ' 分钟。\n\n' +
               '· 只补空字段，已有值不动\n· 每个 nfo 改前自动备份为 .bak\n· 可随时点「停止补刮削」\n\n继续吗？')) return;

  const r = await api('/api/backfill', {root: root, limit: 0});
  if (!r || !r.ok) {
    alert('启动失败: ' + ((r && r.msg) || '未知错误'));
    return;
  }
  $('toolLog').hidden = false;
  $('bfProgress').hidden = false;
  $('bfText').textContent = '启动中…';
  backfillActive = true;
}

function renderBackfillProgress(p) {
  if (!p || !p.total) return;
  const pct = Math.round(p.done / p.total * 100);
  $('bfFill').style.width = pct + '%';
  $('bfDetail').textContent = p.done + '/' + p.total + '（' + pct + '%）' +
    ' · 补齐 ' + p.ok + ' · 没补到 ' + p.skip + ' · 失败 ' + p.fail;
}

// 执行一项修复：先确认再调用后端
async function fixOne(key) {
  const names = {genre: 'genre 格式', censor: '打码标记',
                 stale: '空壳目录', foreign: '外来元数据'};
  const root = ($('healthRoot').value || '').trim();
  if (!root) return;
  if (!confirm('将修改 ' + root + ' 下的文件（每个 nfo 会自动备份为 .bak）。\n继续吗？')) return;
  const r = await api('/api/fix', {targets: [key], root: root});
  if (!r || !r.ok) {
    alert('启动失败: ' + ((r && r.msg) || '未知错误'));
    return;
  }
  // 复用"验证工具"的日志区显示输出
  $('toolLog').hidden = false;
  $('toolText').textContent = '修复中…（' + (names[key] || key) + '）';
}

let healthBusy = false;
let lastHealth = null;      // 最近一次扫描结果，供一键修复判断哪些项有问题
let fixingAll = false;      // 一键修复进行中，完成后自动重新扫描
let backfillActive = false; // 补刮削进行中
let bfRescanned = false;    // 防止补刮削结束后重复触发扫描
async function scanHealth() {
  if (healthBusy) return;
  const root = ($('healthRoot').value || '').trim();
  if (!root) {
    $('healthAt').textContent = '请先填库目录';
    return;
  }
  healthBusy = true;
  const btn = $('btnHealth');
  btn.disabled = true;
  btn.textContent = '扫描中…';
  $('healthAt').textContent = '正在扫描（约 5-10 秒）';
  try {
    const r = await api('/api/health?root=' + encodeURIComponent(root));
    renderHealth(r);
  } catch (e) {
    $('healthAt').textContent = '扫描失败';
  } finally {
    healthBusy = false;
    btn.disabled = false;
    btn.textContent = '重新扫描';
  }
}

window.addEventListener('load', async () => {
  const cfg = await api('/api/config');
  if (cfg.scan) $('scan').value = cfg.scan;
  if (cfg.output) $('output').value = cfg.output;
  $('pattern').value = cfg.pattern || '{actress}/[{num}] {title}';
  $('workers').value = String(cfg.workers || 3);
  if (cfg.log_file) $('logFile').textContent = cfg.log_file;
  // 库健康默认检查输出根目录（已整理好的库）
  if (cfg.output) $('healthRoot').value = cfg.output;
  poll();
  setInterval(poll, 700);
  loadReports();
  // 打开页面先自动查一次网络，省得忘记
  if (cfg.verify_py) netcheck();
});
