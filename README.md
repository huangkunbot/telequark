# TeleQuark 🎬

> **在 Telegram 发一个片名，一路全自动搜片、夸克验活转存与每日追更，直接在 NAS 影视墙观看。**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Docker Multi-Arch](https://img.shields.io/badge/Docker-amd64%20%7C%20arm64-2496ED.svg)](https://github.com/huangkunbot/telequark/pkgs/container/telequark)
[![CI](https://github.com/huangkunbot/telequark/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/huangkunbot/telequark/actions/workflows/docker-publish.yml)

专为**国内追国产剧、热播综艺、无 PT 账号的 NAS 玩家**打造的极简一体化单容器方案——无需部署繁琐的 `*arr` 套件（Sonarr/Radarr/Prowlarr），也无需来回切换多个 Web 面板。

---

## ✨ 工作流一览

```text
你在 Telegram 给自己的机器人发一句片名（如「现在就出发」）
        ↓
TeleQuark 单容器（并发搜夸克频道 → 相关性排序 → 夸克 API 实时剔除死链）
        ↓
你在聊天框点 1 下按钮：
  • ⚡ 存一次（电影 / 完结剧）
  • 🔁 加追更（连载综艺 / 热播剧：立刻转存 + 每天定时自动查更新）
        ↓
自动过滤广告/花絮并转存进夸克网盘 /夸克转存/片名（更新或 Cookie 过期自动推送 Bark/TG）
        ↓
NAS 挂载夸克网盘（极空间极影视 / 绿联影视中心 / 飞牛影视 / 群晖 + OpenList）直接看海报墙！
```

---

## 🚀 核心特性

- **真正一体化单容器**：内置频道搜索、夸克网盘转存、定时追更调度、每日签到与消息推送，**零外部容器依赖**，同时提供 `linux/amd64` 与 `linux/arm64` 双架构镜像（极空间 Z2S 等 ARM 机型开箱即用）。
- **免公网 IP 远程追剧**：基于 Telegram Long Polling 长轮询，出门在外在手机上发片名就能给家里的 NAS 加片。
- **搜索结果实时验活 + 智能去噪**：自动兼容「数字 / 第X季」搜索（如搜 `现在就出发 4` 自动命中 `现在就出发 第四季`），剔除失效死链与无关分词噪点，并展示文件数量与名称预览；支持可选接入 **PanSou API** 进一步扩充全网源。
- **国产综艺特化过滤**：默认过滤 `.jpg/.txt` 推广广告与 `纯享/花絮/预告/先导` 等杂项文件（可通过环境变量自由增删）。
- **零网页维护**：支持在 Telegram 内通过 `/setcookie` 远程更新夸克 Cookie（发完自动撤回原消息保护隐私），支持 `/tasks`、`/channels`、`/run`、`/sign` 一站式管理。
- **双通道通知 & 代理友好**：支持 **Bark（iPhone）** + **Telegram** 通知，支持 `PROXY_URL` 代理、自定义 `TG_API_BASE` 反代，以及默认开启 `FORCE_IPV4=true` 规避 Docker Bridge IPv6 不可达问题。

---

## ⚡ 30 秒一键部署

### 方式一：Docker Compose（推荐，适用于绿联 / 群晖 / 飞牛 fnOS / Linux）

1. 创建目录并准备配置文件：

```bash
mkdir -p telequark && cd telequark
curl -fsSLO https://raw.githubusercontent.com/huangkunbot/telequark/main/docker-compose.yml
curl -fsSLO https://raw.githubusercontent.com/huangkunbot/telequark/main/.env.example
cp .env.example .env
```

2. 编辑 `.env`，填入 **3 个必填项**（`TG_BOT_TOKEN`、`TG_CHAT_ID`、`QUARK_COOKIE`）：

```env
TG_BOT_TOKEN=1234567890:你的机器人Token
TG_CHAT_ID=你的数字ChatID
QUARK_COOKIE=你的夸克Cookie
SAVE_BASE_DIR=/夸克转存
BARK_URL=https://api.day.app/你的BarkKey   # 可选
```

3. 一键启动：

```bash
docker compose up -d
```

### 方式二：Docker Run（适用于极空间 Z2S 等无 `docker compose` 的机型）

```bash
docker run -d \
  --name telequark \
  --restart unless-stopped \
  -e TZ=Asia/Shanghai \
  -e TG_BOT_TOKEN="你的机器人Token" \
  -e TG_CHAT_ID="你的数字ChatID" \
  -e QUARK_COOKIE="你的夸克Cookie" \
  -e SAVE_BASE_DIR="/夸克转存" \
  -e BARK_URL="" \
  -v /你的本地目录/telequark/data:/app/data \
  -v /etc/localtime:/etc/localtime:ro \
  ghcr.io/huangkunbot/telequark:latest
```

---

## 🔑 必填参数获取指南

1. **Telegram 机器人 Token（`TG_BOT_TOKEN`）**
   - 在 Telegram 搜 `@BotFather` → 发 `/newbot` → 按提示设置名称与以 `bot` 结尾的用户名 → 复制返回的 `HTTP API Token`。
2. **你的会话 ID（`TG_CHAT_ID`）**
   - 在 Telegram 搜 `@userinfobot` → 点 `Start` → 复制纯数字 `Id`（仅白名单内的 ID 才能操控机器人，支持逗号分隔多个家人 ID）。
3. **夸克网盘 Cookie（`QUARK_COOKIE`）**
   - 电脑浏览器登录 [pan.quark.cn](https://pan.quark.cn) → 按 `F12` 打开开发者工具 → 切到 **网络（Network）** → 过滤输入 **`sort`** → 刷新页面 → 点击 `sort` 请求 → 切到 **标头（Headers）** → 复制请求标头中 **`Cookie:` 冒号后面的整段内容**（需包含 `__puus=`）。
   - *(也可先留空启动容器，再直接在 Telegram 里发 `/setcookie 你的Cookie` 远程写入并验证。)*

---

## 🤖 机器人命令一览

| 操作 / 命令 | 说明 |
| :--- | :--- |
| **直接发片名**（如 `现在就出发`） | 并发搜夸克资源、实时验活，弹出「⚡存一次 / 🔁加追更」按钮 |
| **直接发夸克链接** | 自动解析链接与提取码，一键转存或加入每日追更 |
| `/tasks` | 查看当前每日追更列表，支持点击按钮一键移除 |
| `/run` | 立即手动执行一次全部追更任务 |
| `/sign` | 查看夸克账号容量并执行今日签到 |
| `/channels` | 查看当前搜索频道列表 |
| `/addchannel <ID> <名称>` | 新增公开 Telegram 资源频道 |
| `/delchannel <ID>` | 删除指定搜索频道 |
| `/setcookie <Cookie>` | 远程更新夸克 Cookie（自动删除原消息防泄露） |
| `/status` | 查看任务数、定时规则与下次自动运行时间 |

---

## 📺 接入 NAS 影视墙（免下载本地硬盘）

- **极空间（极影视）**：在 `个人空间 → 挂载网盘` 绑定夸克网盘 → 在 `极影视` 中添加挂载盘下的 `/夸克转存` 目录即可。
- **绿联 UGOS Pro / 飞牛 fnOS / 群晖**：通过系统自带的网盘挂载，或搭配 **OpenList / AList** 挂载夸克后以 WebDAV 引入影视中心 / Emby / Jellyfin。

---

## ⚙️ 完整环境变量说明

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `TG_BOT_TOKEN` | *必填* | Telegram Bot Token |
| `TG_CHAT_ID` | *必填* | 允许操作机器人的用户 ID（逗号分隔） |
| `QUARK_COOKIE` | 空 | 夸克网盘 Cookie（也可通过 `/setcookie` 动态更新） |
| `SAVE_BASE_DIR` | `/夸克转存` | 夸克网盘保存根目录 |
| `CRON_SCHEDULE` | `0 8,18,20 * * *` | 每日追更 Cron 表达式（建议每天 1~3 次，避免过高频率） |
| `BARK_URL` | 空 | Bark 推送地址（如 `https://api.day.app/你的Key`） |
| `PROXY_URL` | 空 | HTTP/SOCKS5 代理地址（无法直连 Telegram 时填写） |
| `TG_API_BASE` | `https://api.telegram.org` | Telegram Bot API 地址（支持填反代） |
| `TG_CHANNEL_BASE` | `https://telegram.me/s` | Telegram 公开频道搜索基址 |
| `PANSOU_URL` | 空 | 可选接入 PanSou 聚合搜索 API（如 `http://192.168.1.2:8888`） |
| `FORCE_IPV4` | `true` | 强制 IPv4 解析，避免 Docker Bridge 下 IPv6 报错 |
| `EXCLUDE_KEYWORDS` | `纯享,花絮,预告,先导,推广,加群,公众号,二维码` | 转存时自动跳过的关键词 |
| `EXCLUDE_EXTENSIONS` | `.jpg,.jpeg,.png,.gif,.webp,.txt,.url,.html,.htm` | 转存时自动跳过的垃圾文件后缀 |
| `MAX_SEARCH_RESULTS` | `6` | 每次搜索展示的最大有效结果数（1~10） |
| `NOTIFY_ON_NO_UPDATE` | `false` | 定时任务无新集时是否发送通知 |

---

## 🙏 致谢（Acknowledgements）

本项目工作流设计受到了以下优秀开源项目的启发，特此致谢：

- [Cp0204/quark-auto-save](https://github.com/Cp0204/quark-auto-save) — 夸克网盘自动签到与追更自动化思路
- [jiangrui1994/CloudSaver](https://github.com/jiangrui1994/CloudSaver) — Telegram 公开频道资源聚合搜索思路
- [fish2018/pansou](https://github.com/fish2018/pansou) — 可选对接的高性能网盘聚合搜索 API 生态

---

## ⚠️ 免责声明

本项目仅供个人学习与合法的个人云盘文件管理使用，不提供、不存储、不分发任何影视资源内容。请遵守当地法律法规及网盘服务条款，切勿设置过高的定时频率以免触发平台风控。

## 📄 License

[MIT License](LICENSE)
