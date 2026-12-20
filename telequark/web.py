"""Built-in mobile-first Web UI with Douban trending discovery and multi-user family RBAC."""

from __future__ import annotations

import logging
import os
from functools import wraps
from typing import Any, Callable

from flask import Flask, Response, jsonify, redirect, request, session

from . import __version__
from .discover import CATEGORIES, fetch_poster_bytes, fetch_trending
from .quark_client import QuarkAuthError, QuarkClient, sanitize_folder_name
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
  p { margin:0 0 18px; color:var(--muted); font-size:14px; }
  input { width:100%; padding:12px 14px; border-radius:10px; border:1px solid #334155; background:#0f172a; color:var(--text); font-size:16px; margin-bottom:12px; }
  button { width:100%; padding:12px; border:0; border-radius:10px; background:var(--accent); color:#0f172a; font-size:16px; font-weight:700; cursor:pointer; }
  .err { color:var(--danger); font-size:13px; margin-bottom:12px; }
</style>
</head>
<body>
  <form class="card" method="post" action="/login">
    <h1>🎬 TeleQuark</h1>
    <p>家庭夸克影视点播台 · 请登录</p>
    __ERROR__
    <input type="text" name="username" placeholder="用户名，默认 admin" autocomplete="username">
    <input type="password" name="password" placeholder="密码" autocomplete="current-password" autofocus required>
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
<title>TeleQuark · 家庭夸克点播台</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --card2:#273449; --border:#334155; --text:#f8fafc; --muted:#94a3b8;
          --accent:#38bdf8; --green:#34d399; --amber:#fbbf24; --danger:#f87171; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; padding-bottom:44px; }
  header { position:sticky; top:0; z-index:20; background:rgba(15,23,42,.92); backdrop-filter:blur(10px);
           border-bottom:1px solid var(--border); padding:12px 16px; display:flex; align-items:center; justify-content:space-between; gap:8px; }
  header h1 { margin:0; font-size:17px; display:flex; align-items:center; gap:6px; white-space:nowrap; }
  .hdr-right { display:flex; align-items:center; gap:8px; }
  .pill-badge { font-size:12px; color:var(--text); background:var(--card); border:1px solid var(--border); padding:4px 10px; border-radius:999px; white-space:nowrap; }
  .ver { font-size:11px; color:var(--muted); background:var(--card); padding:2px 7px; border-radius:999px; }
  .wrap { max-width:860px; margin:0 auto; padding:14px 16px; }
  .tabs { display:flex; gap:8px; margin-bottom:14px; overflow-x:auto; -webkit-overflow-scrolling:touch; }
  .tab { flex:1; min-width:96px; padding:10px 8px; border-radius:12px; border:1px solid var(--border); background:var(--card); color:var(--muted);
         font-size:13px; font-weight:600; cursor:pointer; text-align:center; white-space:nowrap; }
  .tab.active { background:var(--accent); color:#0f172a; border-color:var(--accent); }
  .card { background:var(--card); border:1px solid var(--border); border-radius:14px; padding:16px; margin-bottom:14px; }
  .row { display:flex; gap:8px; flex-wrap:wrap; }
  .row > input, .row > select { flex:1; min-width:130px; }
  input, textarea, select { width:100%; padding:10px 12px; border-radius:10px; border:1px solid var(--border);
                    background:#0f172a; color:var(--text); font-size:14px; outline:none; }
  input:focus, textarea:focus, select:focus { border-color:var(--accent); }
  button { padding:9px 13px; border:0; border-radius:10px; font-size:13px; font-weight:600; cursor:pointer; white-space:nowrap; }
  .btn-primary { background:var(--accent); color:#0f172a; }
  .btn-green { background:var(--green); color:#0f172a; }
  .btn-amber { background:var(--amber); color:#0f172a; }
  .btn-danger { background:rgba(248,113,113,.15); color:var(--danger); border:1px solid rgba(248,113,113,.35); }
  .btn-ghost { background:var(--card2); color:var(--text); border:1px solid var(--border); }
  button:disabled { opacity:.55; cursor:not-allowed; }
  .item { background:var(--card2); border-radius:12px; padding:12px; margin-top:10px; }
  .item-title { font-weight:600; font-size:15px; line-height:1.4; word-break:break-word; }
  .meta { color:var(--muted); font-size:12px; margin:5px 0 9px; }
  .actions { display:flex; gap:8px; flex-wrap:wrap; }
  .hint { color:var(--muted); font-size:13px; line-height:1.6; margin-top:8px; }
  .toast { position:fixed; bottom:20px; left:50%; transform:translateX(-50%); background:#020617; color:#fff;
           border:1px solid var(--border); padding:10px 16px; border-radius:999px; font-size:13px; z-index:99;
           box-shadow:0 8px 24px rgba(0,0,0,.45); max-width:92vw; text-align:center; display:none; }
  pre { background:#0b1220; border:1px solid var(--border); border-radius:10px; padding:10px; font-size:12px;
        white-space:pre-wrap; word-break:break-word; color:#cbd5e1; margin:10px 0 0; }
  label { display:block; font-size:13px; color:var(--muted); margin:10px 0 6px; }
  .hidden { display:none !important; }
  .badge { display:inline-block; padding:2px 8px; border-radius:6px; font-size:11px; background:#0f172a; color:var(--accent); margin-right:6px; }
  .badge-muted { background:#0f172a; color:var(--muted); }
  .warn-box { margin-top:10px; padding:10px 12px; border-radius:10px; background:rgba(251,191,36,.1);
              border:1px solid rgba(251,191,36,.35); font-size:12px; }
  .warn-box a { color:var(--accent); text-decoration:none; word-break:break-all; }
  .cand-row { margin-top:8px; padding-top:8px; border-top:1px dashed rgba(251,191,36,.25); }
  /* Discover Trending Grid */
  .cat-bar { display:flex; gap:8px; overflow-x:auto; padding:10px 0 4px; -webkit-overflow-scrolling:touch; }
  .cat-pill { padding:6px 13px; border-radius:999px; background:#0f172a; border:1px solid var(--border); color:var(--muted);
              font-size:13px; font-weight:600; cursor:pointer; white-space:nowrap; }
  .cat-pill.active { background:rgba(56,189,248,.18); color:var(--accent); border-color:var(--accent); }
  .poster-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(105px, 1fr)); gap:12px; margin-top:12px; }
  .poster-card { cursor:pointer; background:var(--card2); border:1px solid transparent; border-radius:10px; overflow:hidden; transition:transform .15s, border-color .15s; }
  .poster-card:hover { transform:translateY(-2px); border-color:var(--accent); }
  .poster-wrap { position:relative; width:100%; aspect-ratio:2/3; background:#0f172a; overflow:hidden; }
  .poster-wrap img { width:100%; height:100%; object-fit:cover; display:block; }
  .rate-tag { position:absolute; top:6px; right:6px; background:rgba(15,23,42,.82); color:var(--amber);
              font-size:11px; font-weight:700; padding:2px 6px; border-radius:6px; backdrop-filter:blur(4px); }
  .poster-title { padding:7px 8px 8px; font-size:12px; font-weight:600; line-height:1.35;
                  display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; min-height:40px; }
</style>
</head>
<body>
<header>
  <h1>🎬 TeleQuark <span class="ver">v__VERSION__</span></h1>
  <div class="hdr-right">
    <span id="userBadge" class="pill-badge">加载中...</span>
    <button id="logoutBtn" class="btn-ghost hidden" style="padding:5px 10px;font-size:12px;" onclick="location.href='/logout'">退出</button>
  </div>
</header>

<div class="wrap">
  <div class="tabs">
    <div class="tab active" data-tab="search" onclick="switchTab('search')">🔍 发现与搜片</div>
    <div class="tab" data-tab="tasks" onclick="switchTab('tasks')">🔁 每日追更</div>
    <div class="tab admin-only hidden" data-tab="users" onclick="switchTab('users')">👨‍👩‍👧 家人账号</div>
    <div class="tab admin-only hidden" data-tab="settings" onclick="switchTab('settings')">⚙️ 配置与源</div>
  </div>

  <!-- Discover & Search Tab -->
  <section id="tab-search">
    <div class="card">
      <div class="row" style="flex-wrap:nowrap;">
        <input id="qInput" type="text" placeholder="输入片名（如：现在就出发 4）或粘贴夸克链接..." onkeydown="if(event.key==='Enter')doSearch()">
        <button id="searchBtn" class="btn-primary" onclick="doSearch()">搜索</button>
      </div>
      <div class="hint">
        点下方热门海报可直接搜片；也可直接粘贴 <code>https://pan.quark.cn/s/...</code> 夸克链接一键转存或加入追更。
      </div>
    </div>
    <div id="searchResults"></div>

    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <strong>🔥 热门影视与综艺推荐</strong>
        <span class="meta" style="margin:0;">点击海报一键搜片</span>
      </div>
      <div class="cat-bar" id="catBar"></div>
      <div id="discoverGrid" class="poster-grid"></div>
    </div>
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
          <button class="btn-primary admin-only hidden" id="runAllBtn" onclick="runAllTasks()">▶ 立即执行全部</button>
          <button class="btn-ghost" onclick="loadTasks()">刷新</button>
        </div>
      </div>
      <div id="runReport"></div>
      <div id="tasksList"></div>
    </div>
  </section>

  <!-- Family Users Tab (Admin Only) -->
  <section id="tab-users" class="hidden">
    <div class="card">
      <strong>➕ 新增家庭成员账号</strong>
      <div class="hint" style="margin-top:4px;">成员账号可看热门榜单、搜片、存夸克、加追更及删除自己添加的追更；无法修改 Cookie、搜索源或他人追更。</div>
      <div class="row" style="margin-top:10px;">
        <input id="newUsername" type="text" placeholder="用户名（如 mama）">
        <input id="newDisplayName" type="text" placeholder="昵称（如 妈妈）">
      </div>
      <div class="row" style="margin-top:8px;">
        <input id="newUserPass" type="password" placeholder="登录密码（至少4位）">
        <select id="newUserRole">
          <option value="member">家庭成员 (member)</option>
          <option value="admin">管理员 (admin)</option>
        </select>
        <button class="btn-primary" onclick="createUser()">创建账号</button>
      </div>
    </div>
    <div class="card">
      <strong>👨‍👩‍👧 已开通账号列表</strong>
      <div id="usersList"></div>
    </div>
  </section>

  <!-- Settings Tab (Admin Only) -->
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
let currentUser = {username: '', display_name: '', role: 'member', auth_enabled: true};
let currentKeyword = "";
let currentItems = [];
let activeCat = "variety";

const CATS = [
  {id:"variety", label:"热门综艺"},
  {id:"cn_tv", label:"国产剧"},
  {id:"tv_hot", label:"热门剧集"},
  {id:"movie_hot", label:"热门电影"},
  {id:"movie_new", label:"最新电影"},
  {id:"anime", label:"热门动漫"}
];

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
  ['search','tasks','users','settings'].forEach(id => document.getElementById('tab-'+id).classList.toggle('hidden', id !== name));
  if (name === 'tasks') loadTasks();
  if (name === 'users') loadUsers();
  if (name === 'settings') { loadStatus(); loadChannels(); }
}

async function api(url, opts={}) {
  const r = await fetch(url, {headers: {'Content-Type':'application/json'}, ...opts});
  if (r.status === 401) { location.href = '/login'; throw new Error('未登录'); }
  return await r.json();
}

async function initUser() {
  try {
    const me = await api('/api/me');
    if (me.ok) {
      currentUser = me.user;
      const icon = currentUser.role === 'admin' ? '👑 ' : '👤 ';
      document.getElementById('userBadge').textContent = icon + (currentUser.display_name || currentUser.username);
      if (currentUser.auth_enabled) {
        document.getElementById('logoutBtn').classList.remove('hidden');
      }
      if (currentUser.role === 'admin') {
        document.querySelectorAll('.admin-only').forEach(el => el.classList.remove('hidden'));
      }
    }
  } catch (e) {}
}

function renderCatBar() {
  document.getElementById('catBar').innerHTML = CATS.map(c =>
    `<div class="cat-pill ${c.id === activeCat ? 'active' : ''}" onclick="loadDiscover('${c.id}')">${esc(c.label)}</div>`
  ).join('');
}

async function loadDiscover(catId) {
  activeCat = catId || activeCat;
  renderCatBar();
  const grid = document.getElementById('discoverGrid');
  grid.innerHTML = '<div class="hint" style="grid-column:1/-1;">🔥 正在拉取榜单...</div>';
  try {
    const res = await api('/api/discover?category=' + encodeURIComponent(activeCat));
    const items = res.items || [];
    if (!items.length) {
      grid.innerHTML = '<div class="hint" style="grid-column:1/-1;">暂无数据，请稍后再试。</div>';
      return;
    }
    grid.innerHTML = items.map(it => {
      const posterSrc = it.cover ? '/api/poster?url=' + encodeURIComponent(it.cover) : '';
      const safeTitle = String(it.title || '').replace(/'/g, "\\'");
      return `
        <div class="poster-card" onclick="pickTitle('${esc(safeTitle)}')">
          <div class="poster-wrap">
            ${posterSrc ? `<img loading="lazy" src="${posterSrc}" alt="${esc(it.title)}">` : ''}
            ${it.rate ? `<div class="rate-tag">⭐ ${esc(it.rate)}</div>` : ''}
          </div>
          <div class="poster-title">${esc(it.title)}</div>
        </div>`;
    }).join('');
  } catch (e) {
    grid.innerHTML = `<div class="hint" style="grid-column:1/-1;">榜单加载失败：${esc(e.message)}</div>`;
  }
}

function pickTitle(title) {
  document.getElementById('qInput').value = title;
  window.scrollTo({top: 0, behavior: 'smooth'});
  doSearch();
}

async function loadStatus() {
  try {
    const st = await api('/api/status');
    document.getElementById('cronMeta').textContent = `定时：${st.cron_schedule} ｜ 下次运行：${st.next_run} ｜ 目录：${st.save_base_dir}`;
    const pIn = document.getElementById('pansouInput');
    const cIn = document.getElementById('customSearchInput');
    if (pIn) pIn.value = st.pansou_url || '';
    if (cIn) cIn.value = st.custom_search_url || '';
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
      box.innerHTML = `<div class="card hint">😕 未找到「${esc(q)}」的可用夸克资源。可换个简称，或直接粘贴夸克分享链接。</div>`;
      return;
    }
    const batchBar = currentItems.length >= 2 ? `
      <div class="item" style="border:1px solid rgba(56,189,248,.35);background:rgba(56,189,248,.08);">
        <div class="item-title">📦 想收齐当季往期？可一键合并本次所有 ${currentItems.length} 个可用源</div>
        <div class="meta" style="margin:4px 0 8px;">自动按文件名去重并过滤广告花絮，并优先选取最佳合集作为追更源</div>
        <div class="actions">
          <button class="btn-green" onclick="doSaveBatch(false, this)">📦 合并转存全部 (${currentItems.length} 源)</button>
          <button class="btn-amber" onclick="doSaveBatch(true, this)">📦 全部转存并追更</button>
        </div>
        <div id="batchOut"></div>
      </div>` : '';
    box.innerHTML = `<div class="card"><div><strong>找到 ${currentItems.length} 个可用夸克资源（已优先排序合集）</strong> <span class="badge">${esc(res.save_path_preview)}</span></div>` +
      batchBar +
      currentItems.map((it, idx) => {
        const cnt = it.video_count || it.item_count || 0;
        const cntLabel = cnt >= 2 ? `🎬 ${cnt} 集（合集）` : (cnt === 1 ? '🎬 1 集（单期）' : '');
        return `
        <div class="item" id="res-${idx}">
          <div class="item-title">${idx+1}. ${esc(it.title)}</div>
          <div class="meta">📅 ${esc(it.date)} · ${esc(it.channel)}${cntLabel ? ' · '+cntLabel : ''}${it.preview ? '（'+esc(it.preview)+'）' : ''}</div>
          <div class="actions">
            <button class="btn-green" onclick="doSave(${idx}, false, this)">⚡ 存一次</button>
            <button class="btn-amber" onclick="doSave(${idx}, true, this)">🔁 存并追更</button>
          </div>
          <div class="save-out"></div>
        </div>`;
      }).join('') + '</div>';
  } catch (e) {
    box.innerHTML = `<div class="card hint">❌ 请求失败：${esc(e.message)}</div>`;
  } finally {
    btn.disabled = false; btn.textContent = '搜索';
  }
}

async function doSaveBatch(subscribe, btn) {
  if (!currentItems.length) return;
  const out = document.getElementById('batchOut');
  btn.disabled = true;
  if (out) out.innerHTML = '<pre>⏳ 正在合并转存全部可用源到夸克网盘（自动去重）...</pre>';
  try {
    const res = await api('/api/save-batch', {
      method: 'POST',
      body: JSON.stringify({
        keyword: currentKeyword,
        share_urls: currentItems.map(it => it.share_url),
        subscribe
      })
    });
    if (res.ok || res.saved_count > 0) {
      toast(subscribe ? '已合并转存并加入每日追更！' : '合并转存完成！');
      if (out) out.innerHTML = `<pre>✅ 目录：${esc(res.save_path)}${res.sub_msg ? '\\n🔁 ' + esc(res.sub_msg) : ''}\\n${esc(res.summary)}</pre>`;
    } else {
      if (out) out.innerHTML = `<pre>❌ ${esc(res.message || res.summary)}</pre>`;
    }
  } catch (e) {
    if (out) out.innerHTML = `<pre>❌ ${esc(e.message)}</pre>`;
  } finally {
    btn.disabled = false;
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
    list.innerHTML = '<div class="hint" style="margin-top:12px;">暂无追更任务，去「发现与搜片」页点「🔁 存并追更」即可添加。</div>';
    return;
  }
  const isAdmin = currentUser.role === 'admin';
  list.innerHTML = tasks.map((t, i) => {
    const owner = t.added_by || 'admin';
    const canDel = isAdmin || (owner.toLowerCase() === (currentUser.username || '').toLowerCase());
    const taskId = t.id || '';
    const pending = t.pending_replacement || {};
    const cands = pending.candidates || [];
    let warnHtml = '';
    if (cands.length) {
      warnHtml = `
        <div class="warn-box">
          <div style="color:var(--amber);font-weight:700;">⚠️ 原分享链接已失效，已找到 ${cands.length} 个可用新源，是否替换？</div>
          ${cands.map((c, ci) => `
            <div class="cand-row">
              <div><strong>${ci+1}. ${esc(c.title)}</strong></div>
              <div class="meta" style="margin:3px 0 6px;">📅 ${esc(c.date)} · ${esc(c.channel)}${c.item_count ? ' · 📦 '+c.item_count+'项' : ''} · <a href="${esc(c.share_url)}" target="_blank" rel="noopener">${esc(c.share_url)}</a></div>
              ${canDel && taskId ? `<button class="btn-amber" style="padding:6px 10px;font-size:12px;" onclick="replaceTask('${esc(taskId)}', ${ci}, this)">✅ 替换为新源 ${ci+1} 并同步</button>` : ''}
            </div>`).join('')}
          ${canDel && taskId ? `<div class="actions" style="margin-top:8px;"><button class="btn-ghost" style="padding:6px 10px;font-size:12px;" onclick="dismissReplacement('${esc(taskId)}', this)">暂不替换</button></div>` : ''}
        </div>`;
    }
    return `
      <div class="item">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;">
          <div>
            <div class="item-title">${i+1}. ${esc(t.name)} <span class="badge badge-muted">添加: ${esc(owner)}</span></div>
            <div class="meta" style="margin:4px 0 0;">📂 ${esc(t.save_path)} · ${esc(t.created_at || '')}</div>
          </div>
          ${canDel ? `<button class="btn-danger" onclick="delTask(${i})">删除</button>` : ''}
        </div>
        ${warnHtml}
      </div>`;
  }).join('');
}

async function replaceTask(taskId, candIdx, btn) {
  if (btn) btn.disabled = true;
  toast('正在替换链接并同步...');
  try {
    const res = await api('/api/tasks/' + encodeURIComponent(taskId) + '/replace', {
      method: 'POST',
      body: JSON.stringify({candidate_index: candIdx, sync_now: true})
    });
    toast(res.message || (res.ok ? '替换完成' : '替换失败'));
    if (res.summary) {
      document.getElementById('runReport').innerHTML = `<pre>${esc(res.message + '\\n' + res.summary)}</pre>`;
    }
    loadTasks();
  } catch (e) {
    toast('❌ ' + e.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function dismissReplacement(taskId, btn) {
  if (btn) btn.disabled = true;
  try {
    const res = await api('/api/tasks/' + encodeURIComponent(taskId) + '/dismiss-replacement', {method: 'POST'});
    toast(res.message || '已忽略');
    loadTasks();
  } finally {
    if (btn) btn.disabled = false;
  }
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
    document.getElementById('runReport').innerHTML = `<pre>${esc(res.report || res.message)}</pre>`;
    toast(res.ok ? '追更执行完毕' : (res.message || '执行失败'));
    loadTasks();
  } finally {
    btn.disabled = false; btn.textContent = '▶ 立即执行全部';
  }
}

async function loadUsers() {
  const res = await api('/api/users');
  const list = document.getElementById('usersList');
  if (!res.ok) { list.innerHTML = `<div class="hint">${esc(res.message)}</div>`; return; }
  const users = res.users || [];
  list.innerHTML = users.map(u => {
    const isSelf = u.username.toLowerCase() === (currentUser.username || '').toLowerCase();
    const roleTag = u.role === 'admin' ? '<span class="badge">管理员</span>' : '<span class="badge badge-muted">家庭成员</span>';
    const stTag = u.enabled ? '<span class="badge" style="color:var(--green);">正常</span>' : '<span class="badge" style="color:var(--danger);">已禁用</span>';
    return `
      <div class="item" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
        <div>
          <div class="item-title">${esc(u.display_name)} <span class="meta">(@${esc(u.username)})</span></div>
          <div style="margin-top:4px;">${roleTag}${stTag}</div>
        </div>
        <div class="actions">
          <button class="btn-ghost" onclick="resetUserPass('${esc(u.username)}')">改密</button>
          ${!isSelf ? `<button class="btn-ghost" onclick="toggleUser('${esc(u.username)}', ${!u.enabled})">${u.enabled ? '禁用' : '启用'}</button>` : ''}
          ${!isSelf ? `<button class="btn-danger" onclick="delUser('${esc(u.username)}')">删除</button>` : ''}
        </div>
      </div>`;
  }).join('');
}

async function createUser() {
  const username = document.getElementById('newUsername').value.trim();
  const display_name = document.getElementById('newDisplayName').value.trim();
  const password = document.getElementById('newUserPass').value;
  const role = document.getElementById('newUserRole').value;
  const res = await api('/api/users', {method:'POST', body: JSON.stringify({username, display_name, password, role})});
  toast(res.message);
  if (res.ok) {
    document.getElementById('newUsername').value = '';
    document.getElementById('newDisplayName').value = '';
    document.getElementById('newUserPass').value = '';
    loadUsers();
  }
}

async function toggleUser(username, enabled) {
  const res = await api('/api/users/' + encodeURIComponent(username), {method:'PATCH', body: JSON.stringify({enabled})});
  toast(res.message);
  loadUsers();
}

async function resetUserPass(username) {
  const pw = prompt('请输入 ' + username + ' 的新密码（至少4位）：');
  if (pw === null) return;
  const res = await api('/api/users/' + encodeURIComponent(username), {method:'PATCH', body: JSON.stringify({password: pw})});
  toast(res.message);
}

async function delUser(username) {
  if (!confirm('确认删除账号 ' + username + ' 吗？')) return;
  const res = await api('/api/users/' + encodeURIComponent(username), {method:'DELETE'});
  toast(res.message);
  loadUsers();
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
  if (!res.ok) return;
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
  }
}

async function delChannel(id) {
  const res = await api('/api/channels/' + encodeURIComponent(id), {method:'DELETE'});
  toast(res.message);
  loadChannels();
}

(async function boot() {
  await initUser();
  loadDiscover('variety');
  loadStatus();
})();
</script>
</body>
</html>
"""


def create_web_app(service: TeleQuarkService) -> Flask:
    app = Flask(__name__)
    app.secret_key = os.environ.get("WEB_SECRET_KEY") or os.urandom(32)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    def get_current_user() -> dict[str, Any] | None:
        if not service.store.has_users():
            return {
                "username": "admin",
                "display_name": "本地管理员",
                "role": "admin",
                "auth_enabled": False,
            }
        uname = session.get("username")
        if not uname:
            return None
        user = service.store.get_user(str(uname))
        if not user or not user.get("enabled", True):
            session.clear()
            return None
        return {
            "username": user["username"],
            "display_name": user["display_name"],
            "role": user["role"],
            "auth_enabled": True,
        }

    def require_auth(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if not get_current_user():
                if request.path.startswith("/api/"):
                    return jsonify({"ok": False, "message": "未登录"}), 401
                return redirect("/login")
            return fn(*args, **kwargs)

        return wrapper

    def require_admin(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            user = get_current_user()
            if not user:
                return jsonify({"ok": False, "message": "未登录"}), 401
            if user["role"] != "admin":
                return jsonify({"ok": False, "message": "需要管理员权限"}), 403
            return fn(*args, **kwargs)

        return wrapper

    @app.route("/login", methods=["GET", "POST"])
    def login() -> Any:
        if not service.store.has_users():
            return redirect("/")
        err_html = ""
        if request.method == "POST":
            uname = str(request.form.get("username", "")).strip()
            given = str(request.form.get("password", ""))
            user = service.store.authenticate_user(uname, given)
            if user:
                session["username"] = user["username"]
                return redirect("/")
            err_html = '<div class="err">用户名或密码不正确，请重试</div>'
        return LOGIN_HTML.replace("__ERROR__", err_html)

    @app.route("/logout")
    def logout() -> Any:
        session.clear()
        return redirect("/login")

    @app.route("/")
    @require_auth
    def index() -> Any:
        return APP_HTML.replace("__VERSION__", __version__)

    @app.route("/api/me")
    @require_auth
    def api_me() -> Any:
        return jsonify({"ok": True, "user": get_current_user()})

    @app.route("/api/status")
    @require_auth
    def api_status() -> Any:
        return jsonify(service.get_status_dict())

    @app.route("/api/discover")
    @require_auth
    def api_discover() -> Any:
        category = str(request.args.get("category", "variety")).strip() or "variety"
        sort = str(request.args.get("sort", "recommend")).strip() or "recommend"
        try:
            limit = int(request.args.get("limit", "24"))
        except ValueError:
            limit = 24
        items = fetch_trending(category, limit=limit, sort=sort)
        return jsonify(
            {
                "ok": True,
                "category": category if category in CATEGORIES else "variety",
                "categories": [{"id": k, "label": v["label"]} for k, v in CATEGORIES.items()],
                "items": items,
            }
        )

    @app.route("/api/poster")
    @require_auth
    def api_poster() -> Any:
        url = str(request.args.get("url", "")).strip()
        if not url:
            return jsonify({"ok": False, "message": "缺少 url"}), 400
        fetched = fetch_poster_bytes(url)
        if not fetched:
            return jsonify({"ok": False, "message": "非法的海报地址或加载失败"}), 400
        content, ctype = fetched
        return Response(
            content,
            mimetype=ctype,
            headers={"Cache-Control": "public, max-age=86400"},
        )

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
                        "message": "当前尚未配置搜索源（为规避版权风险，本项目不内置默认源）。请直接粘贴夸克链接，或由管理员在「配置与源」添加 PanSou / 自定义 API / 搜索频道。",
                    }
                )
            items = service.search(query)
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
        user = get_current_user()
        added_by = user["username"] if user else "admin"
        try:
            save_path, summary, sub_msg = service.save_or_subscribe(
                keyword, share_url, subscribe=subscribe, added_by=added_by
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

    @app.route("/api/save-batch", methods=["POST"])
    @require_auth
    def api_save_batch() -> Any:
        body = request.get_json(silent=True) or {}
        keyword = str(body.get("keyword", "")).strip()
        raw_urls = body.get("share_urls") or []
        share_urls = [str(u).strip() for u in raw_urls if str(u).strip()] if isinstance(raw_urls, list) else []
        subscribe = bool(body.get("subscribe", False))
        if not keyword or not share_urls:
            return jsonify({"ok": False, "message": "缺少片名或分享链接列表"})
        user = get_current_user()
        added_by = user["username"] if user else "admin"
        try:
            save_path, summary, sub_msg = service.save_batch_or_subscribe(
                keyword, share_urls, subscribe=subscribe, added_by=added_by
            )
            return jsonify(
                {
                    "ok": not summary.errors,
                    "saved_count": len(summary.saved_files),
                    "save_path": save_path,
                    "sub_msg": sub_msg,
                    "summary": format_save_summary(summary),
                    "message": "; ".join(summary.errors) if summary.errors else "ok",
                }
            )
        except QuarkAuthError as exc:
            return jsonify({"ok": False, "message": str(exc)})
        except Exception as exc:
            logger.exception("Web batch save failed")
            return jsonify({"ok": False, "message": f"合并转存出错：{exc}"})

    @app.route("/api/tasks", methods=["GET"])
    @require_auth
    def api_tasks() -> Any:
        return jsonify({"ok": True, "tasks": service.store.list_tasks()})

    @app.route("/api/tasks/<int:idx>", methods=["DELETE"])
    @require_auth
    def api_delete_task(idx: int) -> Any:
        user = get_current_user()
        assert user is not None
        ok, msg = service.store.remove_task(
            idx, requester=user["username"], is_admin=(user["role"] == "admin")
        )
        if not ok:
            status = 403 if "仅可删除" in msg else 404
            return jsonify({"ok": False, "message": msg}), status
        return jsonify({"ok": True, "message": f"已删除 {msg}"})

    @app.route("/api/tasks/<task_id>/replace", methods=["POST"])
    @require_auth
    def api_replace_task(task_id: str) -> Any:
        user = get_current_user()
        assert user is not None
        body = request.get_json(silent=True) or {}
        try:
            cand_idx = int(body.get("candidate_index", 0))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "message": "无效的候选编号"}), 400
        sync_now = bool(body.get("sync_now", True))
        ok, msg, summary = service.apply_task_replacement(
            task_id,
            cand_idx,
            requester=user["username"],
            is_admin=(user["role"] == "admin"),
            sync_now=sync_now,
        )
        if not ok:
            if "仅可操作" in msg:
                status = 403
            elif "未找到" in msg:
                status = 404
            else:
                status = 400
            return jsonify({"ok": False, "message": msg}), status
        return jsonify(
            {
                "ok": True,
                "message": msg,
                "summary": format_save_summary(summary) if summary else "",
            }
        )

    @app.route("/api/tasks/<task_id>/dismiss-replacement", methods=["POST"])
    @require_auth
    def api_dismiss_replacement(task_id: str) -> Any:
        user = get_current_user()
        assert user is not None
        ok, msg = service.dismiss_task_replacement(
            task_id,
            requester=user["username"],
            is_admin=(user["role"] == "admin"),
        )
        if not ok:
            status = 403 if "仅可操作" in msg else 404
            return jsonify({"ok": False, "message": msg}), status
        return jsonify({"ok": True, "message": f"已忽略《{msg}》的替换建议"})

    @app.route("/api/run", methods=["POST"])
    @require_admin
    def api_run() -> Any:
        report = service.run_scheduled_sync(manual=True)
        return jsonify({"ok": True, "report": report})

    @app.route("/api/sign", methods=["POST"])
    @require_admin
    def api_sign() -> Any:
        try:
            qk = service.get_quark()
            acct = qk.check_account()
            _, smsg = qk.daily_sign()
            return jsonify({"ok": True, "account": acct, "sign_msg": smsg})
        except Exception as exc:
            return jsonify({"ok": False, "message": str(exc)})

    @app.route("/api/cookie", methods=["POST"])
    @require_admin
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
    @require_admin
    def api_search_sources() -> Any:
        body = request.get_json(silent=True) or {}
        service.store.set_search_urls(
            pansou_url=str(body.get("pansou_url", "")),
            custom_search_url=str(body.get("custom_search_url", "")),
        )
        return jsonify({"ok": True, "message": "搜索接口配置已保存"})

    @app.route("/api/channels", methods=["GET", "POST"])
    @require_admin
    def api_channels() -> Any:
        if request.method == "GET":
            return jsonify({"ok": True, "channels": service.store.list_channels()})
        body = request.get_json(silent=True) or {}
        ok, msg = service.store.add_channel(str(body.get("id", "")), str(body.get("name", "")))
        return jsonify({"ok": ok, "message": msg})

    @app.route("/api/channels/<channel_id>", methods=["DELETE"])
    @require_admin
    def api_del_channel(channel_id: str) -> Any:
        ok, msg = service.store.remove_channel(channel_id)
        return jsonify({"ok": ok, "message": msg})

    # ---------- Multi-user management endpoints (Admin Only) ----------

    @app.route("/api/users", methods=["GET"])
    @require_admin
    def api_list_users() -> Any:
        return jsonify({"ok": True, "users": service.store.list_users()})

    @app.route("/api/users", methods=["POST"])
    @require_admin
    def api_create_user() -> Any:
        body = request.get_json(silent=True) or {}
        ok, msg = service.store.create_user(
            str(body.get("username", "")),
            str(body.get("password", "")),
            display_name=str(body.get("display_name", "")),
            role=str(body.get("role", "member")),
        )
        return jsonify({"ok": ok, "message": msg}), (200 if ok else 400)

    @app.route("/api/users/<username>", methods=["PATCH"])
    @require_admin
    def api_update_user(username: str) -> Any:
        body = request.get_json(silent=True) or {}
        ok, msg = service.store.update_user(
            username,
            password=body.get("password"),
            display_name=body.get("display_name"),
            enabled=body.get("enabled"),
            role=body.get("role"),
        )
        return jsonify({"ok": ok, "message": msg}), (200 if ok else 400)

    @app.route("/api/users/<username>", methods=["DELETE"])
    @require_admin
    def api_delete_user(username: str) -> Any:
        user = get_current_user()
        acting = user["username"] if user else ""
        ok, msg = service.store.delete_user(username, acting_user=acting)
        return jsonify({"ok": ok, "message": msg}), (200 if ok else 400)

    return app


def run_web_server(service: TeleQuarkService) -> None:
    from waitress import serve

    app = create_web_app(service)
    host = service.settings.web_host
    port = service.settings.web_port
    if not service.store.has_users():
        logger.warning("WEB_PASSWORD is empty and no users exist! Set WEB_PASSWORD if exposing Web UI.")
    logger.info("Starting built-in Web UI at http://%s:%d", host, port)
    serve(app, host=host, port=port, threads=6)
