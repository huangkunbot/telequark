"""Built-in mobile-first Web UI for domestic direct access (no Telegram or proxy needed)."""

from __future__ import annotations

import hmac
import logging
import os
from functools import wraps
from typing import Any, Callable

from flask import Flask, jsonify, redirect, request, session

from . import __version__
from .quark_client import QuarkAuthError, QuarkClient
from .service import TeleQuarkService, format_save_summary

logger = logging.getLogger("telequark.web")

LOGIN_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>TeleQuark 登录</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --text:#f8fafc; --muted:#94a3b8; --accent:#38bdf8; --danger:#f87171; }
  * { box-sizing:border-box; }
  body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; padding:20px; }
  .card { width:100%; max-width:360px; background:var(--card); border-radius:16px; padding:28px; box-shadow:0 12px 32px rgba(0,0,0,.35); }
  h1 { margin:0 0 8px; font-size:22px; }
  p { margin:0 0 20px; color:var(--muted); font-size:14px; }
  input { width:100%; padding:12px 14px; border-radius:10px; border:1px solid #334155; background:#0f172a; color:var(--text); font-size:16px; margin-bottom:14px; }
  button { width:100%; padding:12px; border:0; border-radius:10px; background:var(--accent); color:#0f172a; font-size:16px; font-weight:700; cursor:pointer; }
  .err { color:var(--danger); font-size:13px; margin-bottom:12px; }
</style>
</head>
<body>
  <form class="card" method="post" action="/login">
    <h1>🎬 TeleQuark</h1>
    <p>请输入访问密码（WEB_PASSWORD）</p>
    __ERROR__
    <input type="password" name="password" placeholder="管理密码" autofocus required>
    <button type="submit">登录</button>
  </form>
</body>
</html>
"""

APP_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>TeleQuark · 夸克追剧助手</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --card2:#273449; --border:#334155; --text:#f8fafc; --muted:#94a3b8;
          --accent:#38bdf8; --green:#34d399; --amber:#fbbf24; --danger:#f87171; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; padding-bottom:40px; }
  header { position:sticky; top:0; z-index:10; background:rgba(15,23,42,.92); backdrop-filter:blur(10px);
           border-bottom:1px solid var(--border); padding:14px 16px; display:flex; align-items:center; justify-content:space-between; }
  header h1 { margin:0; font-size:18px; display:flex; align-items:center; gap:8px; }
  header .ver { font-size:11px; color:var(--muted); background:var(--card); padding:2px 8px; border-radius:999px; }
  .wrap { max-width:760px; margin:0 auto; padding:16px; }
  .tabs { display:grid; grid-template-columns:repeat(3,1fr); gap:8px; margin-bottom:16px; }
  .tab { padding:10px; border-radius:12px; border:1px solid var(--border); background:var(--card); color:var(--muted);
         font-size:14px; font-weight:600; cursor:pointer; text-align:center; }
  .tab.active { background:var(--accent); color:#0f172a; border-color:var(--accent); }
  .card { background:var(--card); border:1px solid var(--border); border-radius:14px; padding:16px; margin-bottom:14px; }
  .row { display:flex; gap:8px; }
  input, textarea { width:100%; padding:11px 13px; border-radius:10px; border:1px solid var(--border);
                    background:#0f172a; color:var(--text); font-size:15px; outline:none; }
  input:focus, textarea:focus { border-color:var(--accent); }
  button { padding:10px 14px; border:0; border-radius:10px; font-size:14px; font-weight:600; cursor:pointer; white-space:nowrap; }
  .btn-primary { background:var(--accent); color:#0f172a; }
  .btn-green { background:var(--green); color:#0f172a; }
  .btn-amber { background:var(--amber); color:#0f172a; }
  .btn-danger { background:rgba(248,113,113,.15); color:var(--danger); border:1px solid rgba(248,113,113,.35); }
  .btn-ghost { background:var(--card2); color:var(--text); border:1px solid var(--border); }
  button:disabled { opacity:.55; cursor:not-allowed; }
  .item { background:var(--card2); border-radius:12px; padding:12px; margin-top:10px; }
  .item-title { font-weight:600; font-size:15px; line-height:1.4; word-break:break-word; }
  .meta { color:var(--muted); font-size:12px; margin:6px 0 10px; }
  .actions { display:flex; gap:8px; flex-wrap:wrap; }
  .hint { color:var(--muted); font-size:13px; line-height:1.6; margin-top:8px; }
  .toast { position:fixed; bottom:20px; left:50%; transform:translateX(-50%); background:#020617; color:#fff;
           border:1px solid var(--border); padding:10px 16px; border-radius:999px; font-size:13px; z-index:99;
           box-shadow:0 8px 24px rgba(0,0,0,.45); max-width:92vw; text-align:center; display:none; }
  pre { background:#0b1220; border:1px solid var(--border); border-radius:10px; padding:10px; font-size:12px;
        white-space:pre-wrap; word-break:break-word; color:#cbd5e1; margin:10px 0 0; }
  label { display:block; font-size:13px; color:var(--muted); margin:10px 0 6px; }
  .hidden { display:none; }
  .badge { display:inline-block; padding:2px 8px; border-radius:6px; font-size:12px; background:#0f172a; color:var(--accent); margin-right:6px; }
</style>
</head>
<body>
<header>
  <h1>🎬 TeleQuark <span class="ver">v__VERSION__</span></h1>
  <div id="hdrStatus" class="ver">加载中...</div>
</header>

<div class="wrap">
  <div class="tabs">
    <div class="tab active" data-tab="search" onclick="switchTab('search')">🔍 搜片 / 链接</div>
    <div class="tab" data-tab="tasks" onclick="switchTab('tasks')">🔁 每日追更</div>
    <div class="tab" data-tab="settings" onclick="switchTab('settings')">⚙️ 配置与源</div>
  </div>

  <!-- Search / Direct Link Tab -->
  <section id="tab-search">
    <div class="card">
      <div class="row">
        <input id="qInput" type="text" placeholder="输入片名（如：现在就出发 4）或粘贴夸克链接..." onkeydown="if(event.key==='Enter')doSearch()">
        <button id="searchBtn" class="btn-primary" onclick="doSearch()">搜索</button>
      </div>
      <div class="hint">
        支持直接搜索已配置的搜索源，或直接粘贴 <code>https://pan.quark.cn/s/...</code> 夸克分享链接（含提取码）一键转存 / 加追更。
      </div>
    </div>
    <div id="searchResults"></div>
  </section>

  <!-- Tasks Tab -->
  <section id="tab-tasks" class="hidden">
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
        <div>
          <strong id="taskTitle">每日追更列表</strong>
          <div class="meta" id="cronMeta" style="margin:4px 0 0;"></div>
        </div>
        <div class="actions">
          <button class="btn-primary" id="runAllBtn" onclick="runAllTasks()">▶ 立即执行全部</button>
          <button class="btn-ghost" onclick="loadTasks()">刷新</button>
        </div>
      </div>
      <div id="runReport"></div>
      <div id="tasksList"></div>
    </div>
  </section>

  <!-- Settings Tab -->
  <section id="tab-settings" class="hidden">
    <div class="card">
      <strong>👤 夸克网盘账号与 Cookie</strong>
      <div class="meta" id="acctInfo">点击「检测账号与签到」查看当前状态</div>
      <div class="actions" style="margin-bottom:10px;">
        <button class="btn-green" onclick="checkSign()">检测账号 & 今日签到</button>
      </div>
      <label>更新夸克 Cookie（F12 → 网络 → 搜 sort → 复制请求头 Cookie）</label>
      <textarea id="cookieInput" rows="3" placeholder="粘贴完整夸克 Cookie（需含 __puus=）"></textarea>
      <div class="actions" style="margin-top:8px;">
        <button class="btn-primary" onclick="saveCookie()">验证并保存 Cookie</button>
      </div>
    </div>

    <div class="card">
      <strong>📡 自定义搜索源（BYO，零内置版权源）</strong>
      <label>PanSou 服务地址（如 http://192.168.1.2:8888，可选）</label>
      <input id="pansouInput" type="text" placeholder="留空表示不使用 PanSou">
      <label>自定义 JSON 搜索 API（支持 {keyword} 占位符，可选）</label>
      <input id="customSearchInput" type="text" placeholder="例如 http://my-api/search?q={keyword}">
      <div class="actions" style="margin-top:10px;">
        <button class="btn-primary" onclick="saveSearchSources()">保存搜索接口</button>
      </div>
    </div>

    <div class="card">
      <strong>📢 自定义 Telegram 公开频道（可选，需网络可访问 TG）</strong>
      <div class="row" style="margin-top:10px;">
        <input id="chIdInput" type="text" placeholder="频道 ID（如 my_channel）">
        <input id="chNameInput" type="text" placeholder="显示名称（可选）">
        <button class="btn-primary" onclick="addChannel()">添加</button>
      </div>
      <div id="channelsList"></div>
    </div>
  </section>
</div>

<div id="toast" class="toast"></div>

<script>
let currentKeyword = "";
let currentItems = [];

function toast(msg, ms=3200) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.style.display = 'block';
  clearTimeout(window._tTimer);
  window._tTimer = setTimeout(() => el.style.display = 'none', ms);
}

function esc(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function switchTab(name) {
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.tab === name));
  ['search','tasks','settings'].forEach(id => document.getElementById('tab-'+id).classList.toggle('hidden', id !== name));
  if (name === 'tasks') loadTasks();
  if (name === 'settings') { loadStatus(); loadChannels(); }
}

async function api(url, opts={}) {
  const r = await fetch(url, {headers: {'Content-Type':'application/json'}, ...opts});
  if (r.status === 401) { location.href = '/login'; throw new Error('未登录'); }
  return await r.json();
}

async function loadStatus() {
  try {
    const st = await api('/api/status');
    document.getElementById('hdrStatus').textContent = (st.has_cookie ? '🟢 夸克已配置' : '🟡 未配Cookie') + ' · 追更 ' + st.task_count;
    document.getElementById('cronMeta').textContent = `定时：${st.cron_schedule} ｜ 下次运行：${st.next_run} ｜ 目录：${st.save_base_dir}`;
    document.getElementById('pansouInput').value = st.pansou_url || '';
    document.getElementById('customSearchInput').value = st.custom_search_url || '';
  } catch (e) {}
}

async function doSearch() {
  const q = document.getElementById('qInput').value.trim();
  if (!q) return toast('请输入片名或夸克分享链接');
  const btn = document.getElementById('searchBtn');
  btn.disabled = true; btn.textContent = '搜索中...';
  const box = document.getElementById('searchResults');
  box.innerHTML = '<div class="card hint">🔍 正在检索并实时验证夸克链接有效性，请稍候...</div>';
  try {
    const res = await api('/api/search', {method:'POST', body: JSON.stringify({query: q})});
    if (!res.ok) {
      box.innerHTML = `<div class="card hint">${esc(res.message)}</div>`;
      return;
    }
    currentKeyword = res.keyword || q;
    currentItems = res.items || [];
    if (!currentItems.length) {
      box.innerHTML = `<div class="card hint">😕 未找到可用夸克资源。可换个简称，或在「配置与源」添加搜索源，或直接粘贴夸克链接。</div>`;
      return;
    }
    box.innerHTML = `<div class="card"><div><strong>找到 ${currentItems.length} 个可用夸克资源</strong> <span class="badge">${esc(res.save_path_preview)}</span></div>` +
      currentItems.map((it, idx) => `
        <div class="item" id="res-${idx}">
          <div class="item-title">${idx+1}. ${esc(it.title)}</div>
          <div class="meta">📅 ${esc(it.date)} · ${esc(it.channel)}${it.item_count ? ' · 📦 '+it.item_count+'项' : ''}${it.preview ? '（'+esc(it.preview)+'）' : ''}</div>
          <div class="actions">
            <button class="btn-green" onclick="doSave(${idx}, false, this)">⚡ 存一次</button>
            <button class="btn-amber" onclick="doSave(${idx}, true, this)">🔁 存并追更</button>
          </div>
          <div class="save-out"></div>
        </div>`).join('') + '</div>';
  } catch (e) {
    box.innerHTML = `<div class="card hint">❌ 请求失败：${esc(e.message)}</div>`;
  } finally {
    btn.disabled = false; btn.textContent = '搜索';
  }
}

async function doSave(idx, subscribe, btn) {
  const it = currentItems[idx];
  const card = document.getElementById('res-' + idx);
  const out = card.querySelector('.save-out');
  btn.disabled = true;
  out.innerHTML = '<pre>⏳ 正在转存到夸克网盘...</pre>';
  try {
    const res = await api('/api/save', {
      method: 'POST',
      body: JSON.stringify({keyword: currentKeyword, share_url: it.share_url, subscribe})
    });
    if (res.ok) {
      toast(subscribe ? '已转存并加入每日追更！' : '转存成功！');
      out.innerHTML = `<pre>✅ 目录：${esc(res.save_path)}${res.sub_msg ? '\\n🔁 ' + esc(res.sub_msg) : ''}\\n${esc(res.summary)}</pre>`;
      loadStatus();
    } else {
      out.innerHTML = `<pre>❌ ${esc(res.message)}</pre>`;
    }
  } catch (e) {
    out.innerHTML = `<pre>❌ ${esc(e.message)}</pre>`;
  } finally {
    btn.disabled = false;
  }
}

async function loadTasks() {
  loadStatus();
  const res = await api('/api/tasks');
  const tasks = res.tasks || [];
  document.getElementById('taskTitle').textContent = `每日追更列表（${tasks.length}）`;
  const list = document.getElementById('tasksList');
  if (!tasks.length) {
    list.innerHTML = '<div class="hint" style="margin-top:12px;">暂无追更任务，去「搜片 / 链接」页点「🔁 存并追更」即可添加。</div>';
    return;
  }
  list.innerHTML = tasks.map((t, i) => `
    <div class="item" style="display:flex;justify-content:space-between;align-items:center;gap:10px;">
      <div>
        <div class="item-title">${i+1}. ${esc(t.name)}</div>
        <div class="meta" style="margin:4px 0 0;">📂 ${esc(t.save_path)} · ${esc(t.created_at || '')}</div>
      </div>
      <button class="btn-danger" onclick="delTask(${i})">删除</button>
    </div>`).join('');
}

async function delTask(idx) {
  const res = await api('/api/tasks/' + idx, {method:'DELETE'});
  toast(res.message || '已删除');
  loadTasks();
}

async function runAllTasks() {
  const btn = document.getElementById('runAllBtn');
  btn.disabled = true; btn.textContent = '执行中...';
  try {
    const res = await api('/api/run', {method:'POST'});
    document.getElementById('runReport').innerHTML = `<pre>${esc(res.report)}</pre>`;
    toast('追更执行完毕');
  } finally {
    btn.disabled = false; btn.textContent = '▶ 立即执行全部';
  }
}

async function checkSign() {
  const info = document.getElementById('acctInfo');
  info.textContent = '⏳ 正在连接夸克...';
  const res = await api('/api/sign', {method:'POST'});
  if (res.ok) {
    info.textContent = `👤 ${res.account.nickname} (${res.account.vip}) ｜ 容量 ${res.account.used_gb}/${res.account.total_gb} GB ｜ ${res.sign_msg}`;
    toast('账号状态正常');
  } else {
    info.textContent = '⚠️ ' + res.message;
  }
}

async function saveCookie() {
  const ck = document.getElementById('cookieInput').value.trim();
  if (!ck) return toast('请先粘贴夸克 Cookie');
  const res = await api('/api/cookie', {method:'POST', body: JSON.stringify({cookie: ck})});
  toast(res.message);
  if (res.ok) {
    document.getElementById('cookieInput').value = '';
    loadStatus();
    checkSign();
  }
}

async function saveSearchSources() {
  const pansou_url = document.getElementById('pansouInput').value.trim();
  const custom_search_url = document.getElementById('customSearchInput').value.trim();
  const res = await api('/api/search-sources', {method:'POST', body: JSON.stringify({pansou_url, custom_search_url})});
  toast(res.message || '已保存');
  loadStatus();
}

async function loadChannels() {
  const res = await api('/api/channels');
  const list = document.getElementById('channelsList');
  const chs = res.channels || [];
  if (!chs.length) {
    list.innerHTML = '<div class="hint">当前未添加任何 Telegram 搜索频道。</div>';
    return;
  }
  list.innerHTML = chs.map(c => `
    <div class="item" style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
      <div><strong>${esc(c.name)}</strong> <span class="badge">${esc(c.id)}</span></div>
      <button class="btn-danger" onclick="delChannel('${esc(c.id)}')">移除</button>
    </div>`).join('');
}

async function addChannel() {
  const id = document.getElementById('chIdInput').value.trim();
  const name = document.getElementById('chNameInput').value.trim();
  if (!id) return toast('请输入频道 ID');
  const res = await api('/api/channels', {method:'POST', body: JSON.stringify({id, name})});
  toast(res.message);
  if (res.ok) {
    document.getElementById('chIdInput').value = '';
    document.getElementById('chNameInput').value = '';
    loadChannels();
    loadStatus();
  }
}

async function delChannel(id) {
  const res = await api('/api/channels/' + encodeURIComponent(id), {method:'DELETE'});
  toast(res.message);
  loadChannels();
  loadStatus();
}

loadStatus();
</script>
</body>
</html>
"""


def create_web_app(service: TeleQuarkService) -> Flask:
    app = Flask(__name__)
    app.secret_key = os.environ.get("WEB_SECRET_KEY") or os.urandom(32)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    def require_auth(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            pw = service.settings.web_password
            if pw and not session.get("authed"):
                if request.path.startswith("/api/"):
                    return jsonify({"ok": False, "message": "未登录"}), 401
                return redirect("/login")
            return fn(*args, **kwargs)

        return wrapper

    @app.route("/login", methods=["GET", "POST"])
    def login() -> Any:
        pw = service.settings.web_password
        if not pw:
            return redirect("/")
        err_html = ""
        if request.method == "POST":
            given = str(request.form.get("password", ""))
            if hmac.compare_digest(given, pw):
                session["authed"] = True
                return redirect("/")
            err_html = '<div class="err">密码不正确，请重试</div>'
        return LOGIN_HTML.replace("__ERROR__", err_html)

    @app.route("/logout")
    def logout() -> Any:
        session.clear()
        return redirect("/login")

    @app.route("/")
    @require_auth
    def index() -> Any:
        return APP_HTML.replace("__VERSION__", __version__)

    @app.route("/api/status")
    @require_auth
    def api_status() -> Any:
        return jsonify(service.get_status_dict())

    @app.route("/api/search", methods=["POST"])
    @require_auth
    def api_search() -> Any:
        body = request.get_json(silent=True) or {}
        query = str(body.get("query", "")).strip()
        if not query:
            return jsonify({"ok": False, "message": "请输入片名或夸克分享链接"})
        try:
            if "pan.quark.cn/s/" in query:
                res = service.inspect_direct_link(query)
                if not res:
                    return jsonify({"ok": False, "message": "该夸克分享链接已失效或缺少提取码"})
                return jsonify(
                    {
                        "ok": True,
                        "keyword": res.title,
                        "save_path_preview": f"{service.settings.save_base_dir}/{res.title}",
                        "items": [res.to_dict()],
                    }
                )
            if not service.has_search_sources():
                return jsonify(
                    {
                        "ok": False,
                        "message": "当前尚未配置搜索源（为规避版权风险，本项目不内置默认源）。请直接粘贴夸克链接，或在「配置与源」添加你自己的 PanSou / 自定义 API / 搜索频道。",
                    }
                )
            items = service.search(query)
            from .quark_client import sanitize_folder_name

            folder = sanitize_folder_name(query)
            return jsonify(
                {
                    "ok": True,
                    "keyword": query,
                    "save_path_preview": f"{service.settings.save_base_dir}/{folder}",
                    "items": [it.to_dict() for it in items],
                }
            )
        except QuarkAuthError as exc:
            return jsonify({"ok": False, "message": str(exc)})
        except Exception as exc:
            logger.exception("Web search failed")
            return jsonify({"ok": False, "message": f"搜索出错：{exc}"})

    @app.route("/api/save", methods=["POST"])
    @require_auth
    def api_save() -> Any:
        body = request.get_json(silent=True) or {}
        keyword = str(body.get("keyword", "")).strip()
        share_url = str(body.get("share_url", "")).strip()
        subscribe = bool(body.get("subscribe", False))
        if not keyword or not share_url:
            return jsonify({"ok": False, "message": "缺少片名或分享链接"})
        try:
            save_path, summary, sub_msg = service.save_or_subscribe(
                keyword, share_url, subscribe=subscribe
            )
            return jsonify(
                {
                    "ok": not summary.errors,
                    "save_path": save_path,
                    "sub_msg": sub_msg,
                    "summary": format_save_summary(summary),
                    "message": "; ".join(summary.errors) if summary.errors else "ok",
                }
            )
        except QuarkAuthError as exc:
            return jsonify({"ok": False, "message": str(exc)})
        except Exception as exc:
            logger.exception("Web save failed")
            return jsonify({"ok": False, "message": f"转存出错：{exc}"})

    @app.route("/api/tasks", methods=["GET"])
    @require_auth
    def api_tasks() -> Any:
        return jsonify({"ok": True, "tasks": service.store.list_tasks()})

    @app.route("/api/tasks/<int:idx>", methods=["DELETE"])
    @require_auth
    def api_delete_task(idx: int) -> Any:
        ok, name = service.store.remove_task(idx)
        return jsonify({"ok": ok, "message": f"已删除 {name}" if ok else "未找到该任务"})

    @app.route("/api/run", methods=["POST"])
    @require_auth
    def api_run() -> Any:
        report = service.run_scheduled_sync(manual=True)
        return jsonify({"ok": True, "report": report})

    @app.route("/api/sign", methods=["POST"])
    @require_auth
    def api_sign() -> Any:
        try:
            qk = service.get_quark()
            acct = qk.check_account()
            _, smsg = qk.daily_sign()
            return jsonify({"ok": True, "account": acct, "sign_msg": smsg})
        except Exception as exc:
            return jsonify({"ok": False, "message": str(exc)})

    @app.route("/api/cookie", methods=["POST"])
    @require_auth
    def api_cookie() -> Any:
        body = request.get_json(silent=True) or {}
        ck = str(body.get("cookie", "")).strip()
        if ck.lower().startswith("cookie:"):
            ck = ck[7:].strip()
        try:
            acct = QuarkClient(ck).check_account()
            service.store.set_cookie(ck)
            return jsonify({"ok": True, "message": f"Cookie 已验证并保存（账号：{acct['nickname']}）"})
        except Exception as exc:
            return jsonify({"ok": False, "message": f"Cookie 验证失败：{exc}"})

    @app.route("/api/search-sources", methods=["POST"])
    @require_auth
    def api_search_sources() -> Any:
        body = request.get_json(silent=True) or {}
        service.store.set_search_urls(
            pansou_url=str(body.get("pansou_url", "")),
            custom_search_url=str(body.get("custom_search_url", "")),
        )
        return jsonify({"ok": True, "message": "搜索接口配置已保存"})

    @app.route("/api/channels", methods=["GET", "POST"])
    @require_auth
    def api_channels() -> Any:
        if request.method == "GET":
            return jsonify({"ok": True, "channels": service.store.list_channels()})
        body = request.get_json(silent=True) or {}
        ok, msg = service.store.add_channel(str(body.get("id", "")), str(body.get("name", "")))
        return jsonify({"ok": ok, "message": msg})

    @app.route("/api/channels/<channel_id>", methods=["DELETE"])
    @require_auth
    def api_del_channel(channel_id: str) -> Any:
        ok, msg = service.store.remove_channel(channel_id)
        return jsonify({"ok": ok, "message": msg})

    return app


def run_web_server(service: TeleQuarkService) -> None:
    from waitress import serve

    app = create_web_app(service)
    host = service.settings.web_host
    port = service.settings.web_port
    if not service.settings.web_password:
        logger.warning("WEB_PASSWORD is empty! Set WEB_PASSWORD if exposing Web UI remotely.")
    logger.info("Starting built-in Web UI at http://%s:%d", host, port)
    serve(app, host=host, port=port, threads=6)
