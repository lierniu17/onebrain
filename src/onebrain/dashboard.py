"""Self-contained Visual Memory Dashboard UI served at GET / (zero external CDN dependencies)."""

from __future__ import annotations

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="theme-color" content="#0b0f17" />
  <title>OneBrain — Visual Memory Hub</title>
  <style>
    :root {
      --bg: #0b0f17;
      --surface: #131926;
      --surface-2: #192133;
      --border: #253047;
      --text: #e6ecf5;
      --muted: #8b9bb4;
      --accent: #6366f1;
      --accent-soft: rgba(99, 102, 241, 0.16);
      --emerald: #10b981;
      --amber: #f59e0b;
      --rose: #f43f5e;
      --cyan: #06b6d4;
      --radius: 12px;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Hiragino Sans GB", sans-serif;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background: var(--bg);
      color: var(--text);
      font-family: var(--sans);
      line-height: 1.55;
      min-height: 100vh;
    }
    .shell {
      max-width: 1180px;
      margin: 0 auto;
      padding: 20px 18px 60px;
    }
    header {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      padding-bottom: 18px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 20px;
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .logo {
      width: 38px; height: 38px; border-radius: 10px;
      background: linear-gradient(135deg, #6366f1, #06b6d4);
      display: grid; place-items: center; font-weight: 800; font-size: 18px; color: #fff;
      box-shadow: 0 6px 20px rgba(99, 102, 241, 0.35);
    }
    .brand h1 { font-size: 19px; letter-spacing: -0.02em; }
    .brand .sub { font-size: 12px; color: var(--muted); font-family: var(--mono); }
    .header-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

    button, .btn {
      background: var(--surface-2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 7px 13px;
      font-size: 13px;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    button:hover { border-color: var(--accent); background: #1e2840; }
    button.primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 500; }
    button.primary:hover { background: #5558e6; }
    button.danger { color: #fda4af; border-color: rgba(244, 63, 94, 0.35); }
    button.danger:hover { background: rgba(244, 63, 94, 0.16); border-color: var(--rose); }
    button.success { color: #6ee7b7; border-color: rgba(16, 185, 129, 0.35); }
    button.success:hover { background: rgba(16, 185, 129, 0.16); border-color: var(--emerald); }

    input, select, textarea {
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 12px;
      font-size: 13px;
      font-family: inherit;
      outline: none;
    }
    input:focus, select:focus, textarea:focus { border-color: var(--accent); }

    /* Auth Gate */
    .auth-card {
      max-width: 440px;
      margin: 72px auto;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 28px;
    }
    .auth-card h2 { font-size: 18px; margin-bottom: 8px; }
    .auth-card p { font-size: 13px; color: var(--muted); margin-bottom: 16px; }
    .auth-row { display: flex; gap: 8px; }
    .auth-row input { flex: 1; font-family: var(--mono); }
    .error-msg { color: #fda4af; font-size: 12px; margin-top: 10px; min-height: 18px; }

    /* Stats Strip */
    .stats {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
      gap: 12px;
      margin-bottom: 20px;
    }
    .stat {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 14px 16px;
    }
    .stat .label { font-size: 12px; color: var(--muted); }
    .stat .value { font-size: 24px; font-weight: 700; margin-top: 4px; font-variant-numeric: tabular-nums; }
    .stat .value.accent { color: #818cf8; }
    .stat .value.warn { color: var(--amber); }

    /* Tabs */
    .tabs {
      display: flex;
      gap: 6px;
      overflow-x: auto;
      padding-bottom: 6px;
      margin-bottom: 18px;
    }
    .tab {
      background: transparent;
      border: 1px solid transparent;
      color: var(--muted);
      padding: 8px 14px;
      border-radius: 8px;
      font-size: 13px;
      font-weight: 500;
      white-space: nowrap;
    }
    .tab.active {
      background: var(--accent-soft);
      border-color: rgba(99, 102, 241, 0.45);
      color: #c7d2fe;
    }
    .badge-count {
      display: inline-block;
      margin-left: 5px;
      padding: 1px 6px;
      border-radius: 999px;
      font-size: 11px;
      background: var(--surface-2);
      color: var(--muted);
    }
    .tab.active .badge-count { background: rgba(99, 102, 241, 0.35); color: #e0e7ff; }

    /* Toolbar & Chips */
    .toolbar {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 12px;
    }
    .toolbar input[type="search"] { flex: 1; min-width: 210px; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 16px; }
    .chip {
      font-size: 12px;
      padding: 4px 10px;
      border-radius: 999px;
      background: var(--surface);
      border: 1px solid var(--border);
      color: var(--muted);
      cursor: pointer;
    }
    .chip.active { background: var(--accent-soft); border-color: var(--accent); color: #c7d2fe; }

    /* Cards & Lists */
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px;
      margin-bottom: 12px;
    }
    .card-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 8px;
    }
    .meta-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 11px; color: var(--muted); }
    .pill {
      display: inline-flex;
      align-items: center;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-family: var(--mono);
      border: 1px solid var(--border);
      background: var(--surface-2);
    }
    .pill.normal { color: #93c5fd; border-color: rgba(59, 130, 246, 0.35); }
    .pill.private { color: #fcd34d; border-color: rgba(245, 158, 11, 0.35); }
    .pill.confidential { color: #fda4af; border-color: rgba(244, 63, 94, 0.35); }
    .pill.owner { color: #6ee7b7; border-color: rgba(16, 185, 129, 0.35); }
    .pill.agent { color: #a5b4fc; border-color: rgba(99, 102, 241, 0.35); }
    .pill.untrusted { color: #fda4af; border-color: rgba(244, 63, 94, 0.5); }
    .pill.cron { color: #94a3b8; }
    .pill.expired { color: #fda4af; background: rgba(244, 63, 94, 0.12); }

    .mem-content { font-size: 14px; color: var(--text); white-space: pre-wrap; word-break: break-word; margin-bottom: 10px; }

    /* Quick Add Form */
    .quick-add {
      display: grid;
      grid-template-columns: 1fr auto auto auto;
      gap: 8px;
      margin-bottom: 16px;
    }
    @media (max-width: 720px) {
      .quick-add { grid-template-columns: 1fr 1fr; }
      .quick-add input:first-child { grid-column: 1 / -1; }
    }

    /* Core Markdown Grid */
    .md-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; }
    .md-pre {
      background: #0d121d;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px;
      font-family: var(--mono);
      font-size: 12.5px;
      white-space: pre-wrap;
      word-break: break-word;
      max-height: 360px;
      overflow-y: auto;
      color: #cbd5e1;
      margin-top: 10px;
    }
    .bar-track { height: 6px; background: var(--surface-2); border-radius: 999px; overflow: hidden; margin-top: 6px; }
    .bar-fill { height: 100%; background: linear-gradient(90deg, #6366f1, #06b6d4); border-radius: 999px; }
    .bar-fill.warn { background: var(--amber); }
    .bar-fill.danger { background: var(--rose); }

    /* Tables */
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }
    th { color: var(--muted); font-weight: 500; font-size: 12px; }
    .mono { font-family: var(--mono); font-size: 12px; }
    .empty { text-align: center; padding: 36px 16px; color: var(--muted); font-size: 13px; }
    .hidden { display: none !important; }
    .step-list { list-style: none; margin-top: 8px; display: grid; gap: 6px; }
    .step-item {
      display: flex; align-items: center; gap: 8px;
      background: #0e1420; padding: 8px 10px; border-radius: 8px; font-size: 13px;
    }
    .toast {
      position: fixed; right: 20px; bottom: 20px;
      background: #1e293b; border: 1px solid var(--accent); color: var(--text);
      padding: 10px 16px; border-radius: 10px; font-size: 13px;
      box-shadow: 0 10px 30px rgba(0,0,0,0.45); z-index: 99;
    }
    .toggle-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 10px;
      margin-top: 12px;
    }
    .toggle-pill {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      background: #0e1420;
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 8px 11px;
      font-size: 12.5px;
      cursor: pointer;
    }
    .toggle-pill input[type="checkbox"] {
      width: 16px; height: 16px; accent-color: var(--accent); cursor: pointer;
    }
  </style>
</head>
<body>
  <div class="shell">
    <div id="authGate" class="auth-card hidden">
      <div class="brand" style="margin-bottom: 14px;">
        <div class="logo">O</div>
        <div>
          <h1>OneBrain Visual Hub</h1>
          <div class="sub">Bearer Token Required</div>
        </div>
      </div>
      <p>请输入启动 <code>onebrain serve</code> 时设置的 <code>ONEBRAIN_AUTH_TOKEN</code>（本地默认测试为 <code>dev-token</code>）。Token 仅保存在当前浏览器本地。</p>
      <div class="auth-row">
        <input id="tokenInput" type="password" placeholder="输入 Bearer Token..." />
        <button class="primary" id="tokenSubmit">连接</button>
      </div>
      <div id="authError" class="error-msg"></div>
    </div>

    <div id="app" class="hidden">
      <header>
        <div class="brand">
          <div class="logo">O</div>
          <div>
            <h1>OneBrain</h1>
            <div class="sub" id="homePath">Loading...</div>
          </div>
        </div>
        <div class="header-actions">
          <span class="pill" id="modeBadge">pure_kernel</span>
          <button id="btnConsolidate">运行整理</button>
          <button class="primary" id="btnRefresh">刷新</button>
          <button id="btnLogout" title="清除本地 Token">断开</button>
        </div>
      </header>

      <section class="stats" id="statsGrid"></section>

      <nav class="tabs" id="tabBar">
        <button class="tab active" data-tab="memories">记忆库 <span class="badge-count" id="cntMemories">0</span></button>
        <button class="tab" data-tab="plugins">插件管理 <span class="badge-count" id="cntPlugins">0</span></button>
        <button class="tab" data-tab="agents">Agent 权限 <span class="badge-count" id="cntAgents">0</span></button>
        <button class="tab" data-tab="core">核心档案 <span class="badge-count">4</span></button>
        <button class="tab" data-tab="records">场景记录 <span class="badge-count" id="cntRecords">0</span></button>
        <button class="tab" data-tab="intents">提醒状态机 <span class="badge-count" id="cntIntents">0</span></button>
        <button class="tab" data-tab="pending">待审批 <span class="badge-count" id="cntPending">0</span></button>
        <button class="tab" data-tab="ops">收件箱 & 审计</button>
      </nav>

      <!-- Tab 1: Memories -->
      <section id="panel-memories">
        <div class="quick-add">
          <input id="addMemText" placeholder="快速写入一条新记忆（例如：周五晚 7 点上线会，忌辣）..." />
          <input id="addMemTags" placeholder="标签如 work,life" style="width: 150px;" />
          <select id="addMemSens">
            <option value="normal">normal</option>
            <option value="private">private</option>
            <option value="confidential">confidential</option>
          </select>
          <button class="primary" id="btnAddMem">+ 记住</button>
        </div>

        <div class="toolbar">
          <input id="searchInput" type="search" placeholder="FTS5 中英文实时搜索记忆..." />
          <select id="filterSens">
            <option value="">全部隐私级</option>
            <option value="normal">normal</option>
            <option value="private">private</option>
            <option value="confidential">confidential</option>
          </select>
          <select id="filterOrigin">
            <option value="">全部来源</option>
            <option value="owner">owner</option>
            <option value="agent">agent</option>
            <option value="untrusted">untrusted</option>
            <option value="cron">cron</option>
          </select>
          <label style="display:flex;align-items:center;gap:5px;font-size:12px;color:var(--muted);padding:0 6px;">
            <input type="checkbox" id="filterExpired" /> 显示已过期
          </label>
        </div>

        <div class="chips" id="tagChips"></div>
        <div id="memoryList"></div>
      </section>

      <!-- Tab 1.2: Plugins -->
      <section id="panel-plugins" class="hidden">
        <div class="card">
          <div class="card-header">
            <strong>🧩 新建 / 编辑零代码插件 (plugin.yaml · 无需重启任何 Agent，即装即用)</strong>
            <span class="meta-row">所有插件共用固定 MCP 路由，不膨胀工具列表</span>
          </div>
          <div class="chips" style="margin-bottom:10px;">
            <span class="chip" onclick="loadPluginTemplate('reading')">📖 模板: 读书笔记 (reading)</span>
            <span class="chip" onclick="loadPluginTemplate('fitness')">🏋️ 模板: 健身打卡 (fitness)</span>
            <span class="chip" onclick="loadPluginTemplate('travel')">✈️ 模板: 旅行清单 (travel)</span>
          </div>
          <textarea id="pluginYamlInput" rows="10" style="width:100%;font-family:var(--mono);font-size:12px;margin-bottom:10px;" placeholder="粘贴或点上方模板生成 plugin.yaml ..."></textarea>
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
            <span class="meta-row">支持字段类型: string / integer / number / boolean / list / object · 聚合: count / sum / avg / min / max / latest / checklist_progress</span>
            <button class="primary" id="btnSavePlugin">+ 安装 / 更新插件</button>
          </div>
        </div>
        <div id="pluginsList"></div>
      </section>

      <!-- Tab 1.5: Agent Permissions -->
      <section id="panel-agents" class="hidden">
        <div class="card">
          <div class="card-header">
            <strong>按 Agent 控制读写权限（记忆 / 各已启用插件 / 提醒 / 隐私上限）</strong>
            <span class="meta-row">首次通过 MCP 连接的 Agent 会自动出现在下方，也可提前添加规则；禁用的插件不会出现在该 Agent 的冷启动上下文中</span>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
            <input id="newAgentId" placeholder="输入 Agent ID（如 antigravity, kimi, cursor）..." style="flex:1;min-width:200px;" />
            <button class="primary" id="btnAddAgent">+ 添加 Agent 策略</button>
          </div>
          <div class="chips">
            <span class="chip" onclick="quickAddAgent('antigravity')">+ antigravity</span>
            <span class="chip" onclick="quickAddAgent('claude')">+ claude</span>
            <span class="chip" onclick="quickAddAgent('codex')">+ codex</span>
            <span class="chip" onclick="quickAddAgent('cursor')">+ cursor</span>
            <span class="chip" onclick="quickAddAgent('dsh')">+ dsh</span>
            <span class="chip" onclick="quickAddAgent('kimi')">+ kimi</span>
            <span class="chip" onclick="quickAddAgent('openclaw')">+ openclaw</span>
          </div>
        </div>
        <div id="agentsList"></div>
      </section>

      <!-- Tab 2: Core Markdown Files -->
      <section id="panel-core" class="hidden">
        <div class="md-grid" id="coreGrid"></div>
      </section>

      <!-- Tab 3: Scenario Records -->
      <section id="panel-records" class="hidden">
        <div class="chips" id="recordDomainChips"></div>
        <div id="packSummary"></div>
        <div id="recordsList"></div>
      </section>

      <!-- Tab 4: Standing Intents -->
      <section id="panel-intents" class="hidden">
        <div id="intentsList"></div>
      </section>

      <!-- Tab 5: Pending Approvals -->
      <section id="panel-pending" class="hidden">
        <div id="pendingList"></div>
      </section>

      <!-- Tab 6: Inbox, Sessions & Audit -->
      <section id="panel-ops" class="hidden">
        <div class="card">
          <div class="card-header"><strong>快速投递到 Universal Inbox (/inbox)</strong></div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <input id="inboxText" style="flex:1;min-width:220px;" placeholder="模拟手机快捷指令投递一段文字或碎片..." />
            <button class="primary" id="btnInboxSend">投递</button>
          </div>
        </div>
        <div class="card">
          <div class="card-header"><strong>Session 开关控制</strong></div>
          <div id="sessionsList"></div>
        </div>
        <div class="card">
          <div class="card-header"><strong>最近收件箱条目</strong></div>
          <div id="inboxList"></div>
        </div>
        <div class="card">
          <div class="card-header"><strong>审计与熔断日志 (audit_logs)</strong></div>
          <div style="overflow-x:auto;" id="auditTable"></div>
        </div>
      </section>
    </div>
  </div>
  <div id="toast" class="toast hidden"></div>

  <script>
    const TOKEN_KEY = "onebrain_auth_token";
    let state = { overview: null, activeTag: "", activeDomain: "", activeTab: "memories" };

    function esc(s) {
      return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
    }
    function fmtTime(ts) {
      if (!ts) return "-";
      return new Date(ts * 1000).toLocaleString("zh-CN", { hour12: false });
    }
    function toast(msg) {
      const el = document.getElementById("toast");
      el.textContent = msg;
      el.classList.remove("hidden");
      clearTimeout(toast._t);
      toast._t = setTimeout(() => el.classList.add("hidden"), 2600);
    }
    function getToken() { return localStorage.getItem(TOKEN_KEY) || ""; }

    async function api(path, opts = {}) {
      const headers = { ...(opts.headers || {}) };
      const tok = getToken();
      if (tok) headers["Authorization"] = "Bearer " + tok;
      if (opts.json !== undefined) {
        headers["Content-Type"] = "application/json";
        opts.body = JSON.stringify(opts.json);
      }
      const res = await fetch(path, { ...opts, headers });
      if (res.status === 401) {
        showAuth("鉴权失败（401），请检查 Bearer Token");
        throw new Error("Unauthorized");
      }
      if (!res.ok) {
        const txt = await res.text();
        throw new Error(txt || ("HTTP " + res.status));
      }
      return res.json();
    }

    function showAuth(errMsg = "") {
      document.getElementById("app").classList.add("hidden");
      document.getElementById("authGate").classList.remove("hidden");
      document.getElementById("authError").textContent = errMsg;
      document.getElementById("tokenInput").focus();
    }

    function showApp() {
      document.getElementById("authGate").classList.add("hidden");
      document.getElementById("app").classList.remove("hidden");
    }

    async function loadOverview() {
      try {
        const data = await api("/api/overview");
        state.overview = data;
        showApp();
        renderAll();
      } catch (e) {
        if (e.message !== "Unauthorized") toast("加载失败: " + e.message);
      }
    }

    function renderAll() {
      const d = state.overview;
      if (!d) return;
      document.getElementById("homePath").textContent = d.home;
      document.getElementById("modeBadge").textContent = "mode: " + d.model_mode;
      document.getElementById("cntMemories").textContent = d.stats.active_memories;
      document.getElementById("cntPlugins").textContent = `${d.stats.plugins_enabled || 0}/${d.stats.plugins_total || 0}`;
      document.getElementById("cntAgents").textContent = d.stats.agents_count || 0;
      document.getElementById("cntRecords").textContent = d.stats.total_records;
      document.getElementById("cntIntents").textContent = d.stats.armed_intents;
      document.getElementById("cntPending").textContent = d.stats.pending_edits;

      document.getElementById("statsGrid").innerHTML = [
        ["活跃记忆", d.stats.active_memories, "accent"],
        ["已启插件", `${d.stats.plugins_enabled || 0}/${d.stats.plugins_total || 0}`, ""],
        ["已控 Agent", d.stats.agents_count || 0, ""],
        ["场景记录", d.stats.total_records, ""],
        ["有效提醒", d.stats.armed_intents, ""],
        ["待审批项", d.stats.pending_edits, d.stats.pending_edits > 0 ? "warn" : ""],
      ].map(([l, v, cls]) => `<div class="stat"><div class="label">${l}</div><div class="value ${cls}">${v}</div></div>`).join("");

      renderTagChips(d.tags);
      renderMemories(d.memories);
      renderPlugins(d.plugins || []);
      renderAgents(d.agent_policies || [], d.plugins || []);
      renderCoreFiles(d.core_files);
      renderRecords(d.records, d.pack_aggregations, d.plugins || []);
      renderIntents(d.intents);
      renderPending(d.pending);
      renderOps(d);
    }

    function renderTagChips(tags) {
      const entries = Object.entries(tags || {});
      const allActive = state.activeTag === "" ? "active" : "";
      let html = `<span class="chip ${allActive}" data-tag="">全部标签</span>`;
      for (const [t, c] of entries) {
        const act = state.activeTag === t ? "active" : "";
        html += `<span class="chip ${act}" data-tag="${esc(t)}">#${esc(t)} (${c})</span>`;
      }
      const box = document.getElementById("tagChips");
      box.innerHTML = html;
      box.querySelectorAll(".chip").forEach(el => {
        el.onclick = () => {
          state.activeTag = el.dataset.tag || "";
          refreshMemories();
        };
      });
    }

    async function refreshMemories() {
      const q = document.getElementById("searchInput").value.trim();
      const sens = document.getElementById("filterSens").value;
      const origin = document.getElementById("filterOrigin").value;
      const incExp = document.getElementById("filterExpired").checked ? "1" : "0";
      const params = new URLSearchParams({ q, tag: state.activeTag, sensitivity: sens, origin, include_expired: incExp });
      const items = await api("/api/memories?" + params.toString());
      renderTagChips(state.overview?.tags || {});
      renderMemories(items);
    }

    function renderMemories(items) {
      const box = document.getElementById("memoryList");
      if (!items || !items.length) {
        box.innerHTML = `<div class="empty">暂无匹配的记忆条目</div>`;
        return;
      }
      box.innerHTML = items.map(m => `
        <div class="card">
          <div class="card-header">
            <div class="meta-row">
              <span class="pill ${esc(m.origin)}">origin:${esc(m.origin)}</span>
              <span class="pill ${esc(m.sensitivity)}">${esc(m.sensitivity)}</span>
              <span class="pill">imp:${esc(m.importance)}</span>
              ${m.expired ? '<span class="pill expired">EXPIRED</span>' : ''}
              ${(m.tags || []).map(t => `<span class="pill">#${esc(t)}</span>`).join("")}
            </div>
            <button class="danger" onclick="forgetMemory('${esc(m.id)}')">彻底遗忘</button>
          </div>
          <div class="mem-content">${esc(m.content)}</div>
          <div class="meta-row mono">
            <span>${esc(m.id)}</span>
            ${m.created_at ? `<span>· ${fmtTime(m.created_at)}</span>` : ""}
            ${m.recall_count !== undefined ? `<span>· 召回 ${m.recall_count} 次</span>` : ""}
            ${m.score !== undefined ? `<span>· 匹配分 ${m.score}</span>` : ""}
          </div>
        </div>
      `).join("");
    }

    function renderCoreFiles(files) {
      document.getElementById("coreGrid").innerHTML = files.map(f => {
        const pct = f.limit ? Math.min(100, Math.round((f.length / f.limit) * 100)) : 0;
        const barCls = pct >= 90 ? "danger" : pct >= 70 ? "warn" : "";
        const budgetText = f.limit ? `${f.length} / ${f.limit} chars (${pct}%)` : `${f.length} chars (append-only)`;
        return `
          <div class="card">
            <div class="card-header">
              <strong>${esc(f.name)}</strong>
              <span class="mono" style="color:var(--muted)">${budgetText}</span>
            </div>
            ${f.limit ? `<div class="bar-track"><div class="bar-fill ${barCls}" style="width:${pct}%"></div></div>` : ""}
            <pre class="md-pre">${esc(f.content || "(空)")}</pre>
          </div>
        `;
      }).join("");
    }

    function renderRecords(records, aggs, plugins) {
      const pluginMap = Object.fromEntries((plugins || []).map(p => [p.domain, p]));
      const domains = Array.from(new Set((records || []).map(r => r.domain))).sort();
      const chipBox = document.getElementById("recordDomainChips");
      let chipHtml = `<span class="chip ${state.activeDomain === '' ? 'active' : ''}" onclick="setRecordDomain('')">全部场景 (${records.length})</span>`;
      for (const dom of domains) {
        const p = pluginMap[dom];
        const cnt = records.filter(r => r.domain === dom).length;
        const label = p ? `${p.icon || '🧩'} ${p.title} (${cnt})` : `${dom} (${cnt})`;
        chipHtml += `<span class="chip ${state.activeDomain === dom ? 'active' : ''}" onclick="setRecordDomain('${esc(dom)}')">${esc(label)}</span>`;
      }
      chipBox.innerHTML = chipHtml;

      const sumBox = document.getElementById("packSummary");
      const cards = [];
      for (const [dom, agg] of Object.entries(aggs || {})) {
        if (state.activeDomain && state.activeDomain !== dom) continue;
        const p = pluginMap[dom];
        const title = p ? `${p.icon || '🧩'} ${p.title} (${dom})` : dom;
        if (dom === "bill" && agg.net_expense_display !== undefined) {
          const cats = Object.entries(agg.by_category_cents || {})
            .map(([k, v]) => `<span class="pill">${esc(k)}: ${(v/100).toFixed(2)}</span>`).join(" ");
          cards.push(`
            <div class="card">
              <div class="card-header"><strong>${esc(title)} · 整数分精算</strong><span class="pill normal">净支出 ¥${esc(agg.net_expense_display)}</span></div>
              <div class="meta-row">总支出 ¥${(agg.gross_expense_cents/100).toFixed(2)} · 退款回冲 ¥${(agg.refund_cents/100).toFixed(2)} · 内部流转 ¥${(agg.internal_transfer_cents/100).toFixed(2)}</div>
              <div class="meta-row" style="margin-top:8px;">${cats}</div>
            </div>
          `);
        } else if (dom === "meeting" && agg.total_meetings !== undefined) {
          cards.push(`
            <div class="card">
              <div class="card-header"><strong>${esc(title)}</strong><span class="pill agent">未闭环待办 ${agg.open_action_items}</span></div>
              <div class="meta-row">累计会议 ${agg.total_meetings} 场 · 沉淀决策 ${agg.total_decisions} 条</div>
            </div>
          `);
        } else {
          const pills = Object.entries(agg || {}).map(([k, v]) => {
            if (v && typeof v === "object" && "done" in v && "total" in v) {
              return `<span class="pill owner">${esc(k)}: ${v.done}/${v.total} (${v.percent}%)</span>`;
            }
            if (v && typeof v === "object") {
              return `<span class="pill">${esc(k)}: ${esc(JSON.stringify(v))}</span>`;
            }
            return `<span class="pill">${esc(k)}: ${esc(v ?? "-")}</span>`;
          }).join(" ");
          cards.push(`
            <div class="card">
              <div class="card-header"><strong>${esc(title)}</strong><span class="pill">${esc(p?.view || 'cards')}</span></div>
              <div class="meta-row">${pills}</div>
            </div>
          `);
        }
      }
      sumBox.innerHTML = cards.join("");

      const filtered = state.activeDomain ? records.filter(r => r.domain === state.activeDomain) : records;
      const listBox = document.getElementById("recordsList");
      if (!filtered.length) {
        listBox.innerHTML = `<div class="empty">暂无结构化场景记录</div>`;
        return;
      }
      listBox.innerHTML = filtered.map(r => {
        const p = pluginMap[r.domain];
        let extra = "";
        if (Array.isArray(r.payload?.steps)) {
          extra = `<ul class="step-list">` + r.payload.steps.map((s, idx) =>
            `<li class="step-item"><span>${(s.status === "done" || s.done) ? "✅" : "⬜"}</span><span>${esc(s.order ?? (idx + 1))}. ${esc(s.item ?? s.task ?? s)}</span></li>`
          ).join("") + `</ul>`;
        } else if (p?.view === "metrics" && Object.keys(r.metrics || {}).length) {
          const mPills = Object.entries(r.metrics).map(([k, v]) => {
            const unit = p?.fields?.[k]?.unit || "";
            return `<span class="pill normal">${esc(k)}: ${esc(v)}${esc(unit)}</span>`;
          }).join(" ");
          extra = `<div class="meta-row" style="margin:6px 0 8px;">${mPills}</div><pre class="md-pre" style="max-height:140px;">${esc(JSON.stringify(r.payload, null, 2))}</pre>`;
        } else {
          extra = `<pre class="md-pre" style="max-height:180px;">${esc(JSON.stringify(r.payload, null, 2))}</pre>`;
        }
        return `
          <div class="card">
            <div class="card-header">
              <strong>${esc(r.title)}</strong>
              <div class="meta-row">
                <span class="pill agent">${esc(p?.icon || '')} ${esc(r.domain)}</span>
                <span class="pill ${esc(r.sensitivity)}">${esc(r.sensitivity)}</span>
                ${(r.tags || []).map(t => `<span class="pill">#${esc(t)}</span>`).join("")}
              </div>
            </div>
            ${extra}
          </div>
        `;
      }).join("");
    }

    function setRecordDomain(dom) {
      state.activeDomain = dom;
      if (state.overview) {
        renderRecords(state.overview.records, state.overview.pack_aggregations, state.overview.plugins || []);
      }
    }

    function renderIntents(intents) {
      const box = document.getElementById("intentsList");
      if (!intents.length) {
        box.innerHTML = `<div class="empty">暂无 Standing Intents 提醒</div>`;
        return;
      }
      box.innerHTML = intents.map(i => `
        <div class="card">
          <div class="card-header">
            <strong>${esc(i.title)}</strong>
            <div class="meta-row">
              <span class="pill">${esc(i.status)}</span>
              <span class="pill">${esc(i.trigger_type)}</span>
              <span class="pill">触发 ${i.fire_count}/${i.max_fires}</span>
              <span class="pill ${esc(i.sensitivity)}">${esc(i.sensitivity)}</span>
            </div>
          </div>
          <div class="mem-content">${esc(i.content)}</div>
          <div class="meta-row mono">
            关键词: ${(i.keywords || []).map(k => `"${esc(k)}"`).join(", ") || "-"}
            · 冷却: ${Math.round(i.cooldown_seconds / 3600)}h
          </div>
        </div>
      `).join("");
    }

    function renderPending(pending) {
      const box = document.getElementById("pendingList");
      if (!pending.length) {
        box.innerHTML = `<div class="empty">🎉 当前没有待审批的删改提案或外部高危动作</div>`;
        return;
      }
      box.innerHTML = pending.map(p => `
        <div class="card">
          <div class="card-header">
            <div>
              <span class="pill private">${esc(p.kind)}</span>
              <strong style="margin-left:6px;">${esc(p.action)} → ${esc(p.target)}</strong>
            </div>
            <div style="display:flex;gap:8px;">
              <button class="success" onclick="resolvePending('${esc(p.id)}', true)">批准执行</button>
              <button class="danger" onclick="resolvePending('${esc(p.id)}', false)">拒绝</button>
            </div>
          </div>
          ${p.old_text ? `<div class="meta-row">原文：<code>${esc(p.old_text)}</code></div>` : ""}
          ${p.new_content ? `<div class="meta-row">新文：<code>${esc(p.new_content)}</code></div>` : ""}
          <pre class="md-pre" style="max-height:140px;">${esc(JSON.stringify(p.payload, null, 2))}</pre>
        </div>
      `).join("");
    }

    function renderOps(d) {
      const sBox = document.getElementById("sessionsList");
      if (!d.sessions.length) {
        sBox.innerHTML = `<div class="empty" style="padding:14px;">暂无已注册的会话状态</div>`;
      } else {
        sBox.innerHTML = d.sessions.map(s => `
          <div class="card-header" style="padding:8px 0;border-bottom:1px solid var(--border);">
            <div class="meta-row">
              <strong class="mono">${esc(s.session_id)}</strong>
              <span class="pill">mode:${esc(s.mode)}</span>
              <span class="pill ${esc(s.max_sensitivity)}">max:${esc(s.max_sensitivity)}</span>
              <span class="pill ${s.paused ? 'expired' : 'owner'}">${s.paused ? '已静音暂停' : '运行中'}</span>
            </div>
            <button onclick="toggleSession('${esc(s.session_id)}', ${!s.paused})">${s.paused ? '恢复' : '暂停'}</button>
          </div>
        `).join("");
      }

      const iBox = document.getElementById("inboxList");
      if (!d.inbox.length) {
        iBox.innerHTML = `<div class="empty" style="padding:14px;">收件箱为空</div>`;
      } else {
        iBox.innerHTML = d.inbox.map(x => `
          <div style="padding:8px 0;border-bottom:1px solid var(--border);">
            <div class="meta-row"><span class="pill">${esc(x.channel)}</span><span class="pill">${esc(x.status)}</span><span>${fmtTime(x.created_at)}</span></div>
            <div style="font-size:13px;margin-top:4px;">${esc(x.content)}</div>
          </div>
        `).join("");
      }

      const aBox = document.getElementById("auditTable");
      if (!d.audit_logs.length) {
        aBox.innerHTML = `<div class="empty" style="padding:14px;">暂无审计日志</div>`;
      } else {
        aBox.innerHTML = `<table><thead><tr><th>时间</th><th>行为</th><th>目标</th><th>状态</th><th>Token</th></tr></thead><tbody>` +
          d.audit_logs.map(a => `
            <tr>
              <td class="mono">${fmtTime(a.ts)}</td>
              <td class="mono">${esc(a.action)}</td>
              <td class="mono">${esc(a.target || "-")}</td>
              <td><span class="pill">${esc(a.status)}</span></td>
              <td class="mono">${a.tokens_in + a.tokens_out}</td>
            </tr>
          `).join("") + `</tbody></table>`;
      }
    }

    const PLUGIN_TEMPLATES = {
      reading: `name: reading
domain: reading
title: 读书与技术笔记
category: life
icon: "📖"
description: 记录读过的书、核心摘录、评分与阅读进度
triggers: ["读书", "书评", "阅读", "摘录", "reading", "book"]
default_sensitivity: normal
memory_bridge: index_summary
view: metrics
fields:
  author:
    type: string
  rating:
    type: integer
    min: 1
    max: 5
    metric: true
  status:
    type: string
    default: reading
    enum: [reading, finished, paused]
  takeaway:
    type: string
aggregations:
  - name: total_books
    op: count
  - name: avg_rating
    op: avg
    field: rating`,
      fitness: `name: fitness
domain: fitness
title: 健身与运动打卡
category: life
icon: "🏋️"
description: 记录跑步、力量训练时长、消耗卡路里与感受
triggers: ["健身", "运动", "跑步", "力量", "fitness", "workout"]
default_sensitivity: normal
memory_bridge: index_summary
view: metrics
fields:
  activity:
    type: string
    required: true
  duration_min:
    type: integer
    min: 1
    max: 600
    metric: true
    unit: min
  calories:
    type: integer
    min: 0
    metric: true
    unit: kcal
  note:
    type: string
aggregations:
  - name: total_sessions
    op: count
  - name: total_minutes
    op: sum
    field: duration_min
  - name: avg_minutes
    op: avg
    field: duration_min`,
      travel: `name: travel
domain: travel
title: 旅行计划与清单
category: life
icon: "✈️"
description: 管理出行目的地、预算与分步打包清单
triggers: ["旅行", "出差", "机票", "酒店", "travel", "trip"]
default_sensitivity: normal
memory_bridge: index_summary
view: checklist
fields:
  destination:
    type: string
    required: true
  steps:
    type: list
  note:
    type: string
aggregations:
  - name: checklist_progress
    op: checklist_progress
    field: steps`,
    };

    function loadPluginTemplate(key) {
      document.getElementById("pluginYamlInput").value = PLUGIN_TEMPLATES[key] || "";
      toast("已加载模板: " + key);
    }

    function editPluginYaml(domain) {
      const p = (state.overview?.plugins || []).find(x => x.domain === domain);
      if (p && p.raw_yaml) {
        document.getElementById("pluginYamlInput").value = p.raw_yaml;
        window.scrollTo({ top: 0, behavior: "smooth" });
        toast("已载入 " + domain + " 的 plugin.yaml");
      }
    }

    function renderPlugins(plugins) {
      const box = document.getElementById("pluginsList");
      if (!plugins || !plugins.length) {
        box.innerHTML = `<div class="empty">暂无已安装插件</div>`;
        return;
      }
      box.innerHTML = plugins.map(p => {
        const dom = esc(p.domain);
        const needTrust = p.has_python_code && p.source === "user" && !p.trusted;
        const fieldList = Object.entries(p.fields || {}).map(([k, v]) => `${k}:${v.type || 'any'}`).join(", ") || "自由字段";
        return `
          <div class="card">
            <div class="card-header">
              <div class="meta-row">
                <strong style="font-size:15px;color:var(--text);">${esc(p.icon || '🧩')} ${esc(p.title)}</strong>
                <span class="pill agent">${dom}</span>
                <span class="pill">${p.kind === 'python' ? 'Python 扩展' : 'YAML 零代码'}</span>
                <span class="pill">${p.source === 'builtin' ? '内置' : '用户自定义'}</span>
                <span class="pill ${p.memory_bridge === 'index_summary' ? 'owner' : ''}">${p.memory_bridge === 'index_summary' ? '同步入记忆检索' : '仅结构化表'}</span>
                <span class="pill ${p.enabled ? 'owner' : 'expired'}">${p.enabled ? '已启用' : '已停用'}</span>
                ${needTrust ? '<span class="pill confidential">⚠️ 未信任 Python 代码</span>' : ''}
              </div>
              <div style="display:flex;gap:8px;flex-wrap:wrap;">
                ${needTrust ? `<button class="success" onclick="updatePlugin('${dom}', {trusted: true})">信任扩展</button>` : ''}
                ${p.raw_yaml ? `<button onclick="editPluginYaml('${dom}')">编辑 YAML</button>` : ''}
                ${p.source === 'user' ? `<button class="danger" onclick="deletePlugin('${dom}')">卸载</button>` : ''}
              </div>
            </div>
            <div style="font-size:13px;color:var(--muted);margin-bottom:8px;">${esc(p.description)}</div>
            <div class="meta-row mono" style="margin-bottom:10px;">
              <span>字段: ${esc(fieldList)}</span>
              <span>· 视图: ${esc(p.view)}</span>
              <span>· 触发词: ${(p.triggers || []).join(", ") || "-"}</span>
            </div>
            <div class="toggle-grid">
              <label class="toggle-pill">
                <span>启用插件</span>
                <input type="checkbox" ${p.enabled ? 'checked' : ''} onchange="updatePlugin('${dom}', {enabled: this.checked})" />
              </label>
              <label class="toggle-pill">
                <span>置顶到冷启动目录</span>
                <input type="checkbox" ${p.pinned ? 'checked' : ''} onchange="updatePlugin('${dom}', {pinned: this.checked})" />
              </label>
            </div>
          </div>
        `;
      }).join("");
    }

    async function updatePlugin(domain, patch) {
      await api("/api/plugins/" + encodeURIComponent(domain), { method: "PUT", json: patch });
      toast("已更新插件: " + domain);
      await loadOverview();
    }

    async function deletePlugin(domain) {
      if (!confirm("确认卸载插件 " + domain + "？（历史记录会完整保留在数据库中）")) return;
      await api("/api/plugins/" + encodeURIComponent(domain), { method: "DELETE" });
      toast("已卸载插件 " + domain + "（历史记录已保留）");
      await loadOverview();
    }

    function renderAgents(agents, plugins) {
      const box = document.getElementById("agentsList");
      if (!agents || !agents.length) {
        box.innerHTML = `<div class="empty">暂未配置 Agent 策略，点上方快捷按钮（如 + antigravity / + kimi）立即添加并精细开关权限。</div>`;
        return;
      }
      const activePlugins = (plugins || []).filter(p => p.enabled);
      box.innerHTML = agents.map(a => {
        const blocked = new Set(a.blocked_domains || []);
        const aid = esc(a.agent_id);
        const pluginToggles = activePlugins.map(p => {
          const dom = esc(p.domain);
          const allowed = a.can_write_records && !blocked.has(p.domain);
          return `
            <label class="toggle-pill">
              <span>${esc(p.icon || '🧩')} 允许写入 ${esc(p.title)} (${dom})</span>
              <input type="checkbox" ${allowed ? 'checked' : ''} onchange="toggleAgentDomain('${aid}', '${dom}', this.checked)" />
            </label>
          `;
        }).join("");
        return `
          <div class="card">
            <div class="card-header">
              <div class="meta-row">
                <strong class="mono" style="font-size:15px;color:var(--text);">${aid}</strong>
                <span class="pill ${a.enabled ? 'owner' : 'expired'}">${a.enabled ? '已启用' : '已禁用'}</span>
                <span class="pill ${esc(a.max_sensitivity)}">最高隐私: ${esc(a.max_sensitivity)}</span>
              </div>
              <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                <select onchange="updateAgent('${aid}', {max_sensitivity: this.value})">
                  <option value="normal" ${a.max_sensitivity === 'normal' ? 'selected' : ''}>隐私上限: normal</option>
                  <option value="private" ${a.max_sensitivity === 'private' ? 'selected' : ''}>隐私上限: private</option>
                  <option value="confidential" ${a.max_sensitivity === 'confidential' ? 'selected' : ''}>隐私上限: confidential</option>
                </select>
                <button class="danger" onclick="deleteAgent('${aid}')">移除</button>
              </div>
            </div>
            <div class="toggle-grid">
              <label class="toggle-pill">
                <span>总开关 (启用接入)</span>
                <input type="checkbox" ${a.enabled ? 'checked' : ''} onchange="updateAgent('${aid}', {enabled: this.checked})" />
              </label>
              <label class="toggle-pill">
                <span>读取记忆与快照</span>
                <input type="checkbox" ${a.can_read ? 'checked' : ''} onchange="updateAgent('${aid}', {can_read: this.checked})" />
              </label>
              <label class="toggle-pill">
                <span>添加 / 修改记忆</span>
                <input type="checkbox" ${a.can_write_memory ? 'checked' : ''} onchange="updateAgent('${aid}', {can_write_memory: this.checked})" />
              </label>
              <label class="toggle-pill">
                <span>添加场景记录 (总)</span>
                <input type="checkbox" ${a.can_write_records ? 'checked' : ''} onchange="updateAgent('${aid}', {can_write_records: this.checked})" />
              </label>
              <label class="toggle-pill">
                <span>管理提醒状态机</span>
                <input type="checkbox" ${a.can_manage_intents ? 'checked' : ''} onchange="updateAgent('${aid}', {can_manage_intents: this.checked})" />
              </label>
              ${pluginToggles}
            </div>
          </div>
        `;
      }).join("");
    }

    async function quickAddAgent(agentId) {
      await api("/api/agents", { method: "POST", json: { agent_id: agentId } });
      toast("已添加 Agent 策略: " + agentId);
      await loadOverview();
    }

    async function updateAgent(agentId, patch) {
      await api("/api/agents/" + encodeURIComponent(agentId), { method: "PUT", json: patch });
      toast("已更新 " + agentId + " 权限");
      await loadOverview();
    }

    async function toggleAgentDomain(agentId, domain, allow) {
      const current = (state.overview?.agent_policies || []).find(a => a.agent_id === agentId);
      const blocked = new Set(current?.blocked_domains || []);
      if (allow) blocked.delete(domain); else blocked.add(domain);
      const patch = { blocked_domains: Array.from(blocked) };
      if (allow && current && !current.can_write_records) patch.can_write_records = true;
      await updateAgent(agentId, patch);
    }

    async function deleteAgent(agentId) {
      if (!confirm("确认移除 " + agentId + " 的策略？")) return;
      await api("/api/agents/" + encodeURIComponent(agentId), { method: "DELETE" });
      toast("已移除 " + agentId);
      await loadOverview();
    }

    async function forgetMemory(id) {
      if (!confirm("确认彻底遗忘这条记忆？将同步清除 SQLite、FTS5 与 Markdown 对应内容。")) return;
      await api("/api/memories/" + encodeURIComponent(id), { method: "DELETE" });
      toast("已彻底遗忘 " + id);
      await loadOverview();
    }

    async function resolvePending(id, approve) {
      await api(`/api/pending/${encodeURIComponent(id)}/${approve ? "approve" : "reject"}`, { method: "POST" });
      toast(approve ? "已批准并落盘" : "已拒绝提案");
      await loadOverview();
    }

    async function toggleSession(sid, paused) {
      await api(`/api/sessions/${encodeURIComponent(sid)}/toggle`, { method: "POST", json: { paused } });
      toast(paused ? "会话已静音暂停" : "会话已恢复");
      await loadOverview();
    }

    // Bind UI events
    document.getElementById("tokenSubmit").onclick = () => {
      const val = document.getElementById("tokenInput").value.trim();
      localStorage.setItem(TOKEN_KEY, val);
      loadOverview();
    };
    document.getElementById("tokenInput").addEventListener("keydown", e => {
      if (e.key === "Enter") document.getElementById("tokenSubmit").click();
    });
    document.getElementById("btnLogout").onclick = () => {
      localStorage.removeItem(TOKEN_KEY);
      showAuth("已清除本地 Token");
    };
    document.getElementById("btnRefresh").onclick = loadOverview;
    document.getElementById("btnConsolidate").onclick = async () => {
      const r = await api("/api/consolidate", { method: "POST" });
      toast(`整理完成 (${r.mode}): 归档过期 ${r.archived_expired || 0} 条`);
      await loadOverview();
    };
    document.getElementById("btnAddAgent").onclick = async () => {
      const aid = document.getElementById("newAgentId").value.trim();
      if (!aid) return;
      document.getElementById("newAgentId").value = "";
      await quickAddAgent(aid);
    };
    document.getElementById("btnSavePlugin").onclick = async () => {
      const yaml = document.getElementById("pluginYamlInput").value.trim();
      if (!yaml) { toast("请先输入或选择 plugin.yaml 模板"); return; }
      try {
        const res = await api("/api/plugins", { method: "POST", json: { yaml } });
        toast("已安装/更新插件: " + res.domain + "（无需重启 Agent，即刻生效）");
        await loadOverview();
      } catch (e) {
        toast("插件安装失败: " + e.message);
      }
    };

    document.getElementById("btnAddMem").onclick = async () => {
      const content = document.getElementById("addMemText").value.trim();
      if (!content) return;
      const tags = document.getElementById("addMemTags").value.split(/[,，\s]+/).map(s => s.trim()).filter(Boolean);
      const sensitivity = document.getElementById("addMemSens").value;
      await api("/api/memories", { method: "POST", json: { content, tags, sensitivity } });
      document.getElementById("addMemText").value = "";
      toast("已存入 OneBrain");
      await loadOverview();
    };
    document.getElementById("btnInboxSend").onclick = async () => {
      const content = document.getElementById("inboxText").value.trim();
      if (!content) return;
      await api("/inbox", { method: "POST", json: { content, channel: "web_dashboard" } });
      document.getElementById("inboxText").value = "";
      toast("已投递到 /inbox");
      await loadOverview();
    };

    let searchTimer = null;
    ["searchInput", "filterSens", "filterOrigin", "filterExpired"].forEach(id => {
      document.getElementById(id).addEventListener("input", () => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(refreshMemories, 180);
      });
    });

    document.querySelectorAll(".tab").forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        const target = btn.dataset.tab;
        ["memories", "plugins", "agents", "core", "records", "intents", "pending", "ops"].forEach(name => {
          document.getElementById("panel-" + name).classList.toggle("hidden", name !== target);
        });
      };
    });

    loadOverview();
  </script>
</body>
</html>
"""
