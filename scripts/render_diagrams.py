#!/usr/bin/env python3
"""Render 4 crisp 2x-Retina product diagrams for Autoloop v3 (matching Dingge Gu's quiet paper-and-ink visual language).

Uses Google Chrome headless on local HTML/CSS canvases so Chinese typography, monospace pills,
alignment grids, and Morandi pastel borders render at exact pixel sharpness.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
ASSETS_DIR = Path(__file__).resolve().parents[1] / "docs" / "assets"

BASE_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  background: #FAF9F6;
  color: #1F2328;
  font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, sans-serif;
  -webkit-font-smoothing: antialiased;
  padding: 36px 42px 30px;
}
.page { width: 1516px; }
.header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 22px;
}
.title {
  font-size: 30px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: #161A1E;
  line-height: 1.25;
}
.subtitle {
  margin-top: 6px;
  font-size: 14.5px;
  color: #5C6570;
  line-height: 1.5;
}
.badge {
  background: #FFFFFF;
  border: 1px solid #DFDCD5;
  border-radius: 999px;
  padding: 7px 16px;
  font-size: 13px;
  font-weight: 600;
  color: #4A5562;
  white-space: nowrap;
  margin-top: 4px;
}
.mono {
  font-family: "SF Mono", Menlo, Monaco, Consolas, monospace;
  font-size: 12.5px;
}
.code-pill {
  display: inline-block;
  background: #F1EFE9;
  border: 1px solid #E3DFD6;
  border-radius: 6px;
  padding: 1px 6px;
  font-family: "SF Mono", Menlo, monospace;
  font-size: 12px;
  color: #2B3440;
}
.panel {
  border-radius: 18px;
  padding: 18px 20px;
  border: 1.2px solid #E4E1DA;
  background: #FFFFFF;
}
.panel-blue   { background: #F4F7FB; border-color: #D2DFEE; }
.panel-green  { background: #F3F8F5; border-color: #CCE2D5; }
.panel-purple { background: #F7F4FA; border-color: #DFD3EC; }
.panel-amber  { background: #FBF7F0; border-color: #EADAC2; }
.panel-slate  { background: #F5F6F8; border-color: #DCE0E6; }

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 12px;
}
.panel-title {
  font-size: 16px;
  font-weight: 700;
  color: #1A222C;
}
.panel-meta {
  font-family: "SF Mono", Menlo, monospace;
  font-size: 12px;
  color: #6B7582;
}
.card {
  background: #FFFFFF;
  border: 1px solid #E2E5E9;
  border-radius: 13px;
  padding: 13px 15px;
}
.card-blue   { background: #EEF4FA; border-color: #C7DAEC; }
.card-green  { background: #EDF6F0; border-color: #C4E0CE; }
.card-purple { background: #F4EFF9; border-color: #D8C9EA; }
.card-amber  { background: #FAF3E7; border-color: #E6D1B0; }
.card-rose   { background: #FBF1F1; border-color: #E9CCCC; }

.card-kicker {
  font-size: 11.5px;
  font-weight: 600;
  color: #5D6B7A;
  letter-spacing: 0.02em;
  margin-bottom: 4px;
}
.card-h {
  font-size: 15px;
  font-weight: 700;
  color: #182028;
  margin-bottom: 5px;
}
.card-p {
  font-size: 13px;
  color: #444D58;
  line-height: 1.55;
}
.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.tag {
  font-size: 11.5px;
  font-weight: 600;
  padding: 2px 9px;
  border-radius: 999px;
  border: 1px solid #D5DBE2;
  background: #FFFFFF;
  color: #36414D;
}
.tag-blue   { background: #E7F0FA; border-color: #BBD3EC; color: #214B75; }
.tag-green  { background: #E5F3EA; border-color: #B5D9C3; color: #1E5A38; }
.tag-purple { background: #EFE7F7; border-color: #D0BCE8; color: #4C2C78; }
.tag-amber  { background: #F8ECD8; border-color: #E3C493; color: #7A4B11; }
.tag-rose   { background: #F8E5E5; border-color: #E4B7B7; color: #7D2626; }

.arrow-down {
  text-align: center;
  color: #8A94A0;
  font-size: 18px;
  line-height: 1;
  margin: 10px 0;
  font-weight: 600;
}
.footer {
  margin-top: 18px;
  padding-top: 12px;
  border-top: 1px solid #E7E4DC;
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12.5px;
  color: #77808B;
}
.legend { display: flex; gap: 18px; align-items: center; }
.dot {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 3px;
  margin-right: 6px;
  vertical-align: -1px;
}
"""

DIAGRAMS: dict[str, tuple[int, int, str]] = {
    # ------------------------------------------------------------------
    # 1. Architecture Overview (1600 x 980)
    # ------------------------------------------------------------------
    "autoloop-v3-architecture.png": (
        1600,
        990,
        """
<div class="page">
  <div class="header">
    <div>
      <div class="title">Autoloop v3 系统架构 · 多软件通用原生直连协同总线</div>
      <div class="subtitle">不造第三方套壳 UI、不买中转云 API——以纯本机 Python 标准库 MCP 协议总线直连四大原生 AI 编程软件，并支持 harnesses.json 零代码扩展。</div>
    </div>
    <div class="badge">Universal Local MCP Mesh · Zero Lock-In</div>
  </div>

  <!-- Layer 1: Native Desktop / CLI Hosts -->
  <div class="panel panel-blue">
    <div class="panel-head">
      <div class="panel-title">① 多宿主原生交互层 · 留在你最顺手的原窗口，100% 复用本机已登录订阅</div>
      <div class="panel-meta">N × N Direct Interop · scripts/install_local_mcp.py 一键自动挂载</div>
    </div>
    <div style="display:grid; grid-template-columns: repeat(5, 1fr); gap: 12px;">
      <div class="card">
        <div class="card-kicker">BUILTIN #1 · antigravity</div>
        <div class="card-h">Google Antigravity</div>
        <div class="card-p">原生桌面端 + <span class="code-pill">agy</span> CLI，校验 Apple <span class="code-pill">EQHXZ8M8AV</span> 签名并实时枚举 23 模型。</div>
        <div class="tags"><span class="tag tag-blue">S2 Seatbelt</span><span class="tag">--resume</span></div>
      </div>
      <div class="card">
        <div class="card-kicker">BUILTIN #2 · codex</div>
        <div class="card-h">OpenAI Codex</div>
        <div class="card-p">桌面端 + <span class="code-pill">codex exec</span>，原生只读/限写沙箱，支持 <span class="code-pill">-i</span> 原生截图附件。</div>
        <div class="tags"><span class="tag tag-green">exec resume</span><span class="tag">SQLite WAL</span></div>
      </div>
      <div class="card">
        <div class="card-kicker">BUILTIN #3 · claude_code</div>
        <div class="card-h">Claude Code</div>
        <div class="card-p">终端 CLI + <span class="code-pill">claude -p</span>，<span class="code-pill">--strict-mcp-config</span> 阻断递归与中文目录精确匹配。</div>
        <div class="tags"><span class="tag tag-purple">plan 白名单</span><span class="tag">-r 续聊</span></div>
      </div>
      <div class="card">
        <div class="card-kicker">BUILTIN #4 · deepseek</div>
        <div class="card-h">DeepSeek Harness</div>
        <div class="card-p">桌面端 + <span class="code-pill">dsh --profile headless</span>，原生权限预设与多帧 Zstd 会话解码。</div>
        <div class="tags"><span class="tag tag-amber">--session-id</span><span class="tag">Zstd 解包</span></div>
      </div>
      <div class="card" style="border-style:dashed; border-color:#B7C4D3; background:#FAFBFD;">
        <div class="card-kicker">EXTENSION · harnesses.json</div>
        <div class="card-h">任意未来新 CLI</div>
        <div class="card-p">声明式配置 Gemini CLI / OpenCode / Aider 等命令模板，零改动核心代码即接入总线。</div>
        <div class="tags"><span class="tag tag-rose">强制 Seatbelt</span><span class="tag">零代码扩展</span></div>
      </div>
    </div>
  </div>

  <div class="arrow-down">↕ &nbsp; 标准 MCP JSON-RPC 2.0 stdio（autoloop_bridge.mcp_server --runtime &lt;host&gt;） &nbsp; ↕</div>

  <!-- Layer 2: 11-Tool Unified Interop Bus -->
  <div class="panel panel-green">
    <div class="panel-head">
      <div class="panel-title">② 统一多端协同服务层 · 11 项标准 MCP 原语覆盖「互审 → 续聊 → 会诊 → 共识 → 隔离试改」全链路</div>
      <div class="panel-meta">service.py · mcp_server.py · AUTOLOOP_BRIDGE_DEPTH=1 双重防递归硬锁</div>
    </div>
    <div style="display:grid; grid-template-columns: 1.15fr 1.25fr 1.1fr; gap: 14px;">
      <div class="card card-blue">
        <div class="card-kicker">跨软件深度沟通（项目文件严格只读）</div>
        <div class="card-h">单端互审 × 多轮续聊 × 并发会诊</div>
        <div class="card-p">
          • <span class="code-pill">peer_audit</span>：P0/P1/P2 独立只读审计<br>
          • <span class="code-pill">peer_optimize</span>：不满意时求 1–3 套替代方案<br>
          • <span class="code-pill">peer_reply</span>：按 <span class="code-pill">ex-xxxx</span> 原生续聊多轮复核<br>
          • <span class="code-pill">peer_panel</span>：冻结快照并发召集 1–6 对端盲审
        </div>
      </div>
      <div class="card card-purple">
        <div class="card-kicker">跨全网共享记忆与无缝切换（0600 私有账本）</div>
        <div class="card-h">免 /handoff 同步 × 共识板 × 信箱 × 目录组</div>
        <div class="card-p">
          • <span class="code-pill">peer_sync_context</span>：单端或 <span class="code-pill">all</span> 全网进度 + 漂移预警<br>
          • <span class="code-pill">peer_pin_memory</span>：硬约束最高优先（单次注入 25 条）<br>
          • <span class="code-pill">peer_send_message</span>：定向或 <span class="code-pill">*</span> 广播异步交接信箱<br>
          • <span class="code-pill">peer_link_workspaces</span>：绑定平行目录组，隔离嵌套子仓
        </div>
      </div>
      <div class="card card-amber">
        <div class="card-kicker">健康观测、检索与零污染试改</div>
        <div class="card-h">全网时间线 × 检索 × 隔离 Worktree</div>
        <div class="card-p">
          • <span class="code-pill">bridge_status</span>：四引擎认证/沙箱/模型/时间线对比<br>
          • <span class="code-pill">peer_search_history</span>：跨全网会话 + 共识 + 账本检索<br>
          • <span class="code-pill">peer_try_in_worktree</span>：基于 HEAD 独立 Git 工作树试改并返回 SHA-256 指纹与 Diff
        </div>
      </div>
    </div>
  </div>

  <div class="arrow-down">↓ &nbsp; 全部状态治理、历史直读、沙箱隔离与脱敏围栏均由确定性 Python 3 标准库硬保障 &nbsp; ↓</div>

  <!-- Layer 3: Deterministic Engine Foundation -->
  <div class="panel panel-slate">
    <div class="panel-head">
      <div class="panel-title">③ 确定性工程底座 · 零第三方依赖、跨软件凭据互锁与严格项目边界隔离</div>
      <div class="panel-meta">Python 3 Stdlib · 18/18 离线单测 · 6 轮跨端同会话实机闭环</div>
    </div>
    <div style="display:grid; grid-template-columns: repeat(4, 1fr); gap: 12px;">
      <div class="card">
        <div class="card-kicker">readers.py</div>
        <div class="card-h">多源会话安全直读</div>
        <div class="card-p">SQLite WAL 瞬时拷贝不锁宿主；事件级真实 <span class="code-pill">cwd</span> 匹配中文路径；多帧 Zstd 帧头极速索引。</div>
      </div>
      <div class="card">
        <div class="card-kicker">ledger.py</div>
        <div class="card-h">0600 私有协同账本</div>
        <div class="card-p">原子创建并强验 <span class="code-pill">0600</span> 权限；规范化 Git 根严格鉴权，拒绝未绑定嵌套独立子仓库越权。</div>
      </div>
      <div class="card">
        <div class="card-kicker">drivers.py · config.py</div>
        <div class="card-h">内核沙箱与凭据互锁</div>
        <div class="card-p">macOS S2 Seatbelt 禁写并互相封锁 <span class="code-pill">.codex</span>/<span class="code-pill">.claude</span>/<span class="code-pill">.dsh</span>/<span class="code-pill">.ssh</span>；缺沙箱拒绝启动。</div>
      </div>
      <div class="card">
        <div class="card-kicker">git_truth.py</div>
        <div class="card-h">磁盘客观真相校准</div>
        <div class="card-p">比对 <span class="code-pill">git status / diff / mtime</span> 识别会话后漂移；历史文本强制脱敏并包裹 <span class="code-pill">&lt;peer_context_evidence&gt;</span>。</div>
      </div>
    </div>
  </div>

  <div class="footer">
    <div class="legend">
      <span><i class="dot" style="background:#D2DFEE; border:1px solid #96B8DC;"></i>原生宿主与扩展层</span>
      <span><i class="dot" style="background:#CCE2D5; border:1px solid #8CC2A3;"></i>11 项标准 MCP 协议原语</span>
      <span><i class="dot" style="background:#DFD3EC; border:1px solid #B79FD4;"></i>共享共识、信箱与目录组</span>
      <span><i class="dot" style="background:#EADAC2; border:1px solid #D3AF7A;"></i>隔离 Worktree 与安全护栏</span>
    </div>
    <div>Autoloop v3.0 · Universal Coding-Agent Interop Bus</div>
  </div>
</div>
""",
    ),

    # ------------------------------------------------------------------
    # 2. Multi-Turn Dialogue & Parallel Blind Panel (1600 x 880)
    # ------------------------------------------------------------------
    "autoloop-v3-multiturn-flow.png": (
        1600,
        760,
        """
<div class="page">
  <div class="header">
    <div>
      <div class="title">核心交互机制 · 原会话多轮连续复核（peer_reply）× 冻结快照并发盲审（peer_panel）</div>
      <div class="subtitle">突破传统单回合传话与手工 /handoff——结果原地呈现（Return Here），全量链路落盘（Persist There），支持随时在对方同一上下文里多轮追问或召集多家盲审。</div>
    </div>
    <div class="badge">Live Verified · 6-Round Native Resume</div>
  </div>

  <div style="display:grid; grid-template-columns: 1.08fr 0.92fr; gap: 18px;">
    <!-- Left: 6-Round Continuous Multi-Turn Loop -->
    <div class="panel panel-blue">
      <div class="panel-head">
        <div class="panel-title">A. 跨软件多轮连续对话与改后复核（实机已验证 6 轮闭环）</div>
        <div class="panel-meta">peer_audit → peer_reply (Round 2..N)</div>
      </div>
      <div style="display:flex; flex-direction:column; gap: 11px;">
        <div class="card">
          <div class="card-kicker">ROUND 1 · 发起端原地呼叫（antigravity → codex）</div>
          <div class="card-h">1. 只读独立审计 · 生成账本锚点 <span class="code-pill">ex-704c9b0633ba</span></div>
          <div class="card-p">自动打包置顶硬约束 + 最近对话 + Git Diff，在 Codex 只读沙箱内直读源码，返回结构化 P0/P1/P2 报告并保留真实线程 ID（<span class="code-pill">01a292ce...</span>）。</div>
        </div>
        <div class="arrow-down" style="margin:2px 0;">↓ &nbsp; 留在原窗口按审计建议修改源码并跑通离线单测 &nbsp; ↓</div>
        <div class="card card-green">
          <div class="card-kicker">ROUND 2..5 · 原生会话续聊（native_session_resumed = true）</div>
          <div class="card-h">2. <span class="code-pill">peer_reply</span> 续接同一 <span class="code-pill">session_id</span> 逐轮追问与辩论</div>
          <div class="card-p">调用 <span class="code-pill">codex exec resume</span> / <span class="code-pill">agy --resume</span> / <span class="code-pill">claude -r</span> / <span class="code-pill">dsh --session-id</span> 直接回到对方原上下文，自动附带自上一轮后新变动的磁盘文件数；若反向回问或原会话失效，平滑回退为携带完整围栏历史链的新会话并明示标志位。</div>
        </div>
        <div class="arrow-down" style="margin:2px 0;">↓ &nbsp; 对端重读磁盘最新文件并执行只读内存复现核验 &nbsp; ↓</div>
        <div class="card card-purple">
          <div class="card-kicker">ROUND 6 · 闭环签收（ex-202ae4df1dc1）</div>
          <div class="card-h">3. 结案输出 <span class="code-pill">resolution_status: "resolved"</span></div>
          <div class="card-p">同一线程历时 6 轮持续定位并闭环全部安全与边界问题（<span class="code-pill">remaining_items: []</span>）。任意时刻切去对方桌面端，说一句「接手 <span class="code-pill">ex-xxxx</span>」即可 1 秒无缝接棒。</div>
        </div>
      </div>
    </div>

    <!-- Right: Parallel Blind Panel -->
    <div class="panel panel-amber">
      <div class="panel-head">
        <div class="panel-title">B. 多软件并发盲审会诊（peer_panel）</div>
        <div class="panel-meta">Frozen Snapshot · Fault Isolation · 1~6 Peers</div>
      </div>
      <div style="display:flex; flex-direction:column; gap: 11px;">
        <div class="card">
          <div class="card-kicker">STEP 1 · 启动前冻结唯一上下文快照</div>
          <div class="card-h">严格保障盲审独立性（Zero Cross-Contamination）</div>
          <div class="card-p">会诊前仅构建一次 <span class="code-pill">frozen_handoff</span> 并排除当前宿主自身；即使并发超 4 路，后启动线程也绝不会看到同轮先完成者的账本结论，彻底杜绝跟风盲从。</div>
        </div>

        <div class="arrow-down" style="margin:2px 0;">↓ &nbsp; ThreadPoolExecutor 多线程并发派发只读沙箱 &nbsp; ↓</div>

        <div style="display:grid; grid-template-columns: repeat(3, 1fr); gap: 9px;">
          <div class="card card-blue" style="padding:11px 12px;">
            <div class="card-kicker">PANELIST 1</div>
            <div class="card-h" style="font-size:14px;">Codex</div>
            <div class="card-p" style="font-size:12px;">独立返回 P0/P1 报告<br><span class="tag tag-green" style="margin-top:6px;display:inline-block;">status: ok</span></div>
          </div>
          <div class="card card-purple" style="padding:11px 12px;">
            <div class="card-kicker">PANELIST 2</div>
            <div class="card-h" style="font-size:14px;">Claude Code</div>
            <div class="card-p" style="font-size:12px;">独立指出体验与文案瓶颈<br><span class="tag tag-green" style="margin-top:6px;display:inline-block;">status: ok</span></div>
          </div>
          <div class="card card-rose" style="padding:11px 12px;">
            <div class="card-kicker">PANELIST 3</div>
            <div class="card-h" style="font-size:14px;">DeepSeek</div>
            <div class="card-p" style="font-size:12px;">若上游网关 503/缺凭据<br><span class="tag tag-rose" style="margin-top:6px;display:inline-block;">单端隔离不崩全局</span></div>
          </div>
        </div>

        <div class="arrow-down" style="margin:2px 0;">↓ &nbsp; 确定性交集聚合（每引擎对每文件至多计 1 票） &nbsp; ↓</div>

        <div class="card card-green">
          <div class="card-kicker">STEP 3 · 共识焦点与独立单聊入口</div>
          <div class="card-h">输出 <span class="code-pill">consensus_hotspot_files</span> + 各自 <span class="code-pill">exchange_id</span></div>
          <div class="card-p">自动汇总多方共同锁定的高危文件、各引擎严重度分布与差异建议；你可挑出其中最犀利的一家，直接用它的 <span class="code-pill">exchange_id</span> 发起 <span class="code-pill">peer_reply</span> 深入单聊。</div>
        </div>
      </div>
    </div>
  </div>

  <div class="footer">
    <div class="legend">
      <span>Return Here：结果直接回到你正在看的窗口</span>
      <span>·</span>
      <span>Persist There：全量记录沉淀进 0600 私有账本供随时切端</span>
    </div>
    <div>Autoloop v3.0 · Multi-Turn &amp; Blind Panel Mechanics</div>
  </div>
</div>
""",
    ),

    # ------------------------------------------------------------------
    # 3. Information Presentation, Shared State & Isolation (1600 x 830)
    # ------------------------------------------------------------------
    "autoloop-v3-shared-state.png": (
        1600,
        790,
        """
<div class="page">
  <div class="header">
    <div>
      <div class="title">信息呈现与状态治理 · 为什么随时切换任意软件，进度与硬约束都不会跑偏？</div>
      <div class="subtitle">解决原始聊天滑窗遗忘、平行目录失联、磁盘漂移误导与跨项目串读四大信息失真隐患，所有历史证据经脱敏后包裹在只读数据围栏中呈现。</div>
    </div>
    <div class="badge">Truth Calibration · Strict Project Isolation</div>
  </div>

  <div style="display:grid; grid-template-columns: repeat(2, 1fr); gap: 16px;">
    <div class="panel panel-purple">
      <div class="panel-head">
        <div class="panel-title">1. 跨全网项目置顶共识板（peer_pin_memory）</div>
        <div class="panel-meta">constraint &gt; decision &gt; milestone &gt; note</div>
      </div>
      <div class="card" style="margin-bottom:10px;">
        <div class="card-h">一处钉住硬约束，所有软件自动继承</div>
        <div class="card-p">在任一软件（如 Claude Code）钉住「校版简历模板 178pt 列宽严禁改动」，后续在 Antigravity 或 Codex 同步或发起审计时自动置顶注入，绝不因聊天超过 30 轮被滑窗挤丢。</div>
      </div>
      <div class="card card-purple">
        <div class="card-kicker">防挤占与安全保证</div>
        <div class="card-p">SQL 先按 <span class="code-pill">active = 1</span> 与当前规范化项目组过滤，再按 <span class="code-pill">constraint</span> 最高优先排序（实测其他项目写入 310 条新硬约束时本项目 0 条丢失）；单次最多注入 25 条并明示省略条数。</div>
      </div>
    </div>

    <div class="panel panel-blue">
      <div class="panel-head">
        <div class="panel-title">2. 定向 / 广播异步交接信箱（peer_send_message）</div>
        <div class="panel-meta">to_runtime = "&lt;target&gt;" | "*" · 独立已读状态</div>
      </div>
      <div class="card" style="margin-bottom:10px;">
        <div class="card-h">按接收软件独立维护 <span class="code-pill">read_by_json</span></div>
        <div class="card-p">在 A 软件完成关键阶段后，可定向发便签给 Codex，或用 <span class="code-pill">to_runtime="*"</span> 广播给全体软件。Codex 同步并消费该广播后，Claude Code 切进来时依然能完整看到这条未读提醒。</div>
      </div>
      <div class="card card-blue">
        <div class="card-kicker">透明的副作用边界</div>
        <div class="card-p"><span class="code-pill">peer_sync_context</span> 明确声明 <span class="code-pill">readOnlyHint: false</span>（项目文件绝对零修改，默认 <span class="code-pill">mark_inbox_read=true</span> 仅更新 0600 账本收件箱已读位，也可传 <span class="code-pill">false</span> 纯只读预览）。</div>
      </div>
    </div>

    <div class="panel panel-green">
      <div class="panel-head">
        <div class="panel-title">3. 平行目录项目组绑定 × 嵌套子仓库严格隔离</div>
        <div class="panel-meta">peer_link_workspaces · Canonical Git Root</div>
      </div>
      <div class="card" style="margin-bottom:10px;">
        <div class="card-h">同一项目跨平行目录贯通（如 <span class="code-pill">职业规划</span> ↔ <span class="code-pill">艺术</span>）</div>
        <div class="card-p">一次绑定后，两目录自动结成无向连通项目组——你在 Codex 打开「艺术」、在 AGY 打开「职业规划」，两边自动互通最新会话、置顶共识与信箱，不再每次手贴路径。</div>
      </div>
      <div class="card card-rose">
        <div class="card-kicker">反例防护 · 零跨项目越权</div>
        <div class="card-p">会话读取与账本鉴权统一采用规范化 Git 根判定：未显式绑定的嵌套独立子 Git 仓库（<span class="code-pill">/A/nested_repo</span>）在同步、检索、提示词打包、<span class="code-pill">peer_reply</span> 与 <span class="code-pill">remove_pin</span> 中均被严格拦截；附加磁盘核对路径不扩大会话读取范围。</div>
      </div>
    </div>

    <div class="panel panel-amber">
      <div class="panel-head">
        <div class="panel-title">4. 磁盘客观真相校准 × 脱敏证据围栏</div>
        <div class="panel-meta">git_truth.py · config.py · &lt;peer_context_evidence&gt;</div>
      </div>
      <div class="card" style="margin-bottom:10px;">
        <div class="card-h">不盲信旧聊天，用磁盘真实改动校准时间线</div>
        <div class="card-p">每次同步与呼叫均采集 <span class="code-pill">git status / diff / 文件 mtime</span>，并与对端最后活跃时间戳交叉比对；若会话结束后文件又有新修改，直接标红提示漂移文件清单，避免被旧结论误导。</div>
      </div>
      <div class="card card-amber">
        <div class="card-kicker">防 Prompt 注入与凭据外泄</div>
        <div class="card-p">离开读取器前强制执行 10 类密钥正则脱敏（OpenAI / Anthropic / GitHub / AWS / Bearer / 私钥等），转义恶意闭合标签并统一包裹在 <span class="code-pill">&lt;peer_context_evidence&gt;</span> 只读数据围栏内。</div>
      </div>
    </div>
  </div>

  <div class="footer">
    <div>所有业务账本与历史摘要严格留在本地 ~/.local/share/autoloop-bridge/ledger.sqlite（权限原子核验 0600）</div>
    <div>Autoloop v3.0 · Shared State &amp; Truth Calibration</div>
  </div>
</div>
""",
    ),

    # ------------------------------------------------------------------
    # 4. Technical Framework: AI Model vs Deterministic Code (1600 x 830)
    # ------------------------------------------------------------------
    "autoloop-v3-ai-vs-code.png": (
        1600,
        760,
        """
<div class="page">
  <div class="header">
    <div>
      <div class="title">技术框架与职责边界 · 哪些由确定性代码执行，哪些交给 AI 模型判断？</div>
      <div class="subtitle">拒绝把一切塞给大模型黑盒——把可靠性、隐私隔离、文件解析与并发收敛全部收口进纯 Python 3 标准库代码，让各家顶尖模型只专注高价值语义研判。</div>
    </div>
    <div class="badge">AI Judgment × Deterministic Engineering</div>
  </div>

  <div style="display:grid; grid-template-columns: 1fr 1fr; gap: 18px;">
    <!-- Left: Deterministic Python Code -->
    <div class="panel panel-green">
      <div class="panel-head">
        <div class="panel-title">确定性 Python 3 标准库代码执行（可单测、可复现、零幻觉）</div>
        <div class="panel-meta">100% Stdlib · 18 项离线回归单测</div>
      </div>
      <div style="display:flex; flex-direction:column; gap: 10px;">
        <div class="card">
          <div class="card-h">1. 多源本地存储安全直读与转码</div>
          <div class="card-p">Codex SQLite WAL 瞬时拷贝；Antigravity DB + 实时 <span class="code-pill">transcript.jsonl</span>；Claude Code 事件级中文 <span class="code-pill">cwd</span> 过滤；DeepSeek Harness 多帧 Zstd（<span class="code-pill">0x28B52FFD</span>）自动路由解码。</div>
        </div>
        <div class="card">
          <div class="card-h">2. 内核级沙箱与跨软件凭据互锁</div>
          <div class="card-p">Apple Developer ID <span class="code-pill">EQHXZ8M8AV</span> 代码签名校验；动态生成 macOS S2 Seatbelt 策略，全局禁写、封锁各软件私密凭据目录；非 macOS 或缺失 <span class="code-pill">sandbox-exec</span> 时 fail-closed 拒绝启动。</div>
        </div>
        <div class="card">
          <div class="card-h">3. 协议校验、防递归与规范化项目边界</div>
          <div class="card-p">MCP JSON-RPC 2.0 严格 Schema 校验；<span class="code-pill">AUTOLOOP_BRIDGE_DEPTH=1</span> 服务端硬拦截递归；规范化 Git 根鉴权隔离嵌套独立子仓库；原子 <span class="code-pill">0600</span> SQLite 账本持久化。</div>
        </div>
        <div class="card">
          <div class="card-h">4. 冻结快照调度、隔离 Worktree 与 SHA-256 指纹</div>
          <div class="card-p">会诊前冻结唯一上下文包并隔离单端超时/503；按需拉出 detach <span class="code-pill">git worktree</span> 零污染试改，禁止符号链接逃逸并计算文件级 SHA-256 变更指纹。</div>
        </div>
      </div>
    </div>

    <!-- Right: AI Models -->
    <div class="panel panel-blue">
      <div class="panel-head">
        <div class="panel-title">各端原生 AI 模型处理（高价值语义研判与方案推演）</div>
        <div class="panel-meta">Codex · AGY · Claude · DeepSeek</div>
      </div>
      <div style="display:flex; flex-direction:column; gap: 10px;">
        <div class="card card-blue">
          <div class="card-h">1. 跨引擎独立只读代码与文案审计（peer_audit）</div>
          <div class="card-p">打破“同一模型自写自审”的盲区：亲自读取真实源码、文档与渲染截图，按 P0/P1/P2 定位安全漏洞、逻辑漏洞、事实冲突与边界遗漏，并附读档证据。</div>
        </div>
        <div class="card card-purple">
          <div class="card-h">2. 跳出原思路惯性的替代优化方案（peer_optimize）</div>
          <div class="card-p">当你对当前设计、文案或架构不满意时，结合具体不满点与项目硬约束，先诊断根本病灶，再输出 1–3 套带取舍分析与落地步骤的可执行替代方案。</div>
        </div>
        <div class="card card-amber">
          <div class="card-h">3. 多轮连续技术辩论与增量复核（peer_reply）</div>
          <div class="card-p">在原会话中理解你的约束解释与最新修改，重新核查变动文件甚至运行只读内存复现测试，动态给出 <span class="code-pill">resolved</span> / <span class="code-pill">needs_followup</span> / <span class="code-pill">disagree_with_reason</span>。</div>
        </div>
        <div class="card card-green">
          <div class="card-h">4. 隔离分支实操原型对比（peer_try_in_worktree）</div>
          <div class="card-p">需要直接对比真实代码实现而非纸面方案时，在独立 Git Worktree 中完成编码并运行轻量测试，将完整 Diff 交回人类审阅决策是否合回主干。</div>
        </div>
      </div>
    </div>
  </div>

  <div class="footer">
    <div>验证基线：18/18 离线单测（含 README ↔ MCP 注解自动一致性校验） · 6 轮 AGY ↔ Codex 同会话实机审计闭环 · 反向 2 轮实机验证</div>
    <div>Autoloop v3.0 · Engineering &amp; Model Boundary</div>
  </div>
</div>
""",
    ),
}


def render_all() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="autoloop-diagrams-") as tmp:
        tmp_dir = Path(tmp)
        for filename, (width, height, body_html) in DIAGRAMS.items():
            html_path = tmp_dir / f"{filename}.html"
            out_png = ASSETS_DIR / filename
            html_doc = (
                "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
                f"<style>{BASE_CSS}</style></head><body>{body_html}</body></html>"
            )
            html_path.write_text(html_doc, encoding="utf-8")
            profile_dir = tmp_dir / f"profile-{filename}"
            profile_dir.mkdir(exist_ok=True)
            cmd = [
                CHROME,
                "--headless=new",
                f"--user-data-dir={profile_dir}",
                "--disable-gpu",
                "--no-first-run",
                "--hide-scrollbars",
                "--force-device-scale-factor=2",
                f"--window-size={width},{height}",
                f"--screenshot={out_png}",
                html_path.as_uri(),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
            if res.returncode != 0 or not out_png.is_file():
                raise RuntimeError(f"Failed rendering {filename}: {res.stderr}")
            print(f"Rendered {out_png.name} ({out_png.stat().st_size:,} bytes, {width}x{height}@2x)")


if __name__ == "__main__":
    render_all()
