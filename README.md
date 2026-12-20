# TeleQuark v2.3 🎬

> **国内零梯子、零公网 IP、一体化单容器的家庭夸克点播与追剧工具——内置豆瓣热门海报墙推荐、多账号家庭权限管理、手机 Web 面板、飞书/钉钉/Telegram 机器人，无缝对接 NAS 影视墙。**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Docker Multi-Arch](https://img.shields.io/badge/Docker-amd64%20%7C%20arm64-2496ED.svg)](https://github.com/huangkunbot/telequark/pkgs/container/telequark)
[![CI](https://github.com/huangkunbot/telequark/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/huangkunbot/telequark/actions/workflows/docker-publish.yml)
[![Sponsor](https://img.shields.io/badge/Sponsor-%E7%88%B1%E5%8F%91%E7%94%B5-946ce6.svg)](https://ifdian.net/a/huangkunbot)

---

## ✨ 为什么选择 TeleQuark v2.3？

- **🔥 热门影视与综艺推荐（点击海报一键搜片）**：
  - 内置热门综艺、国产剧、热门剧集、热门/最新电影、热门动漫六大榜单（支持豆瓣海报墙展示），不知道看什么时刷一刷，**点击海报自动搜资源、一键存夸克**；
  - 飞书 / 钉钉 / Telegram 均支持 `/hot` 命令随时查热门榜单。
- **👨‍👩‍👧 家人多账号与分级权限**：
  - 管理员可在 Web 面板直接创建、禁用、改密、删除家庭成员账号；
  - **成员账号（`member`）**：可浏览热门榜单、搜片、转存夸克、添加追更及删除自己添加的任务；
  - **管理员账号（`admin`）**：拥有完整权限（管理夸克 Cookie、搜索源、全部追更任务与家庭成员）。
- **国内完全免梯子、免公网 IP**：
  - **内置手机端 Web 面板（`:5080`）**：开箱即用，塞进极空间「远程访问」/ 绿联 / 飞牛 FN Connect，全家手机打开就能用；
  - **飞书机器人（WebSocket 长连接）** & **钉钉机器人（Stream 模式）**：官方免费长连接，国内直连、**不需要公网 IP 和域名**，在聊天框发片名/链接就能存夸克；
  - **Telegram 机器人（可选）**：保留给有代理/海外环境的用户。
- **零版权风险（BYO 搜索源设计）**：
  - 本项目**不内置任何默认资源频道、不内置任何第三方资源站点**；
  - 你可以直接粘贴/转发自己的夸克分享链接实现一键转存与定时追更，也可在 Web 面板或环境变量自由接入你自己部署的 **PanSou**（`PANSOU_URL`）、**自定义 JSON 搜索接口**（`CUSTOM_SEARCH_URL`）或自己维护的频道列表。
- **真正单容器 All-in-One**：
  - 内置独立夸克 API 客户端（实时验活、增量去重转存、综艺花絮/广告自动过滤、每日签到、APScheduler 定时追更）；
  - 自动构建 `linux/amd64` + `linux/arm64` 双架构镜像（极空间 Z2S 等 ARM 机型与绿联/群晖/飞牛 x86 机型全部直接运行）。
- **多渠道国内直连通知**：支持 **Bark（iPhone）**、**飞书 Webhook**、**钉钉 Webhook** 及 **Telegram**，有新更新或 Cookie 过期第一时间提醒。
- **🔄 失效链接自动寻源 & 询问替换**：追更途中原分享链接若和谐/失效，系统自动在自配搜索源中检索并验活可用替代链接，通过 Bark / 飞书 / 钉钉 / Telegram 推送新链接并询问是否替换；支持 Telegram 按钮、Web 面板或 `/replace` 命令一键替换并立即同步。
- **📦 穿透外壳识别集数 & 一键合并转存当季全部**：搜片验活时自动穿透防和谐壳目录统计真实视频集数与文件名，**优先排序多集合集**；若当季往期分散在多个单期链接中，可一键「📦 合并转存全部（自动去重、过滤广告）」，一次性收齐当季至今所有存活期数。

---

## 🧭 工作流一览

```text
任意入口（任选其一，可同时开启）：
  • 内置手机 Web 面板（http://NAS_IP:5080，免梯子）
  • 飞书机器人（WebSocket 长连接，免公网 IP）
  • 钉钉机器人（Stream 模式，免公网 IP）
  • Telegram 机器人（可选）
        ↓
发送夸克分享链接，或通过你自配的搜索源检索并实时验活
        ↓
选择「⚡ 存一次」或「🔁 存并加入每日追更」
        ↓
自动过滤广告/花絮并增量转存至夸克 /夸克转存/片名（更新或 Cookie 失效推 Bark/飞书/钉钉）
        ↓
NAS 挂载夸克网盘（极空间极影视 / 绿联影视中心 / 飞牛影视 / 群晖 + OpenList）直接看海报墙！
```

---

## ⚡ 30 秒一键部署

### 方式一：Docker Compose（推荐，绿联 / 群晖 / 飞牛 fnOS / Linux）

```bash
mkdir -p telequark && cd telequark
curl -fsSLO https://raw.githubusercontent.com/huangkunbot/telequark/main/docker-compose.yml
curl -fsSLO https://raw.githubusercontent.com/huangkunbot/telequark/main/.env.example
cp .env.example .env
# 编辑 .env 设置 WEB_PASSWORD（及可选的 QUARK_COOKIE / 飞书 / 钉钉 / TG）
docker compose up -d
```

启动后浏览器打开 **`http://你的NAS_IP:5080`** 即可在手机/电脑上直接使用（支持网页里填写/更新夸克 Cookie 和自配搜索源）。

### 方式二：Docker Run（极空间 Z2S 等无 `docker compose` 机型）

```bash
docker run -d \
  --name telequark \
  --restart unless-stopped \
  -p 5080:5080 \
  -e TZ=Asia/Shanghai \
  -e WEB_ENABLED=true \
  -e WEB_PASSWORD="设置你的管理密码" \
  -e SAVE_BASE_DIR="/夸克转存" \
  -v /你的本地目录/telequark/data:/app/data \
  -v /etc/localtime:/etc/localtime:ro \
  ghcr.io/huangkunbot/telequark:latest
```

### 🇨🇳 国内网络加速拉取 & 纯内网追更说明

- **国内加速拉取镜像（无需代理/新账号）**：由于 Docker 传统的 `registry-mirrors` 仅对 Docker Hub 生效，国内直拉 `ghcr.io` 如遇缓慢或超时，只需将命令中的 `ghcr.io` 替换为以下公共代理前缀之一：
  - **南京大学开源镜像站**：`ghcr.nju.edu.cn/huangkunbot/telequark:latest`
  - **DaoCloud 公共加速**：`ghcr.m.daocloud.io/huangkunbot/telequark:latest`
  - 使用 Docker Compose 时，也可直接在 `.env` 中设置 `IMAGE_REGISTRY=ghcr.nju.edu.cn`（或 `ghcr.m.daocloud.io`）再执行 `docker compose up -d`。
- **纯国内宽带完整可用**：夸克定时追更/签到、内置手机 Web 面板（零外部 CDN）、豆瓣热门海报墙、飞书/钉钉长连接机器人及 Bark 推送全部国内直连；纯国内环境直接粘贴夸克分享链接追更或接入国内直连的 `PANSOU_URL` / `CUSTOM_SEARCH_URL` 即可（无需开启 Telegram 机器人或配置 TG 频道）。

---

## 📱 四种交互方式配置指南（按需选 1 个或多个）

### 1. 内置手机 Web 面板（默认开启，支持家庭多账号）
- 设置 `WEB_PASSWORD`（初始管理员用户名默认为 `admin`，可通过 `WEB_ADMIN_USER` 修改）；
- 登录后进入 **「👨‍👩‍👧 家人账号」** 标签页即可给爸妈、伴侣创建独立账号；
- 极空间用户在桌面打开 **「远程访问」** 添加 `http://127.0.0.1:5080`（或局域网 IP），出门在外打开手机极空间 App 即可免梯子刷热门榜单、搜片、管追更。

### 2. 飞书机器人（国内直连、免公网 IP）
1. 登录 [飞书开放平台](https://open.feishu.cn/app) 创建一个企业自建应用（个人可免费建团队）；
2. 在「应用能力」里开启 **机器人**；
3. 在「权限管理」开通 `im:message`、`im:message:send_as_bot`、`im:message.p2p_msg:readonly`；
4. 在「事件与回调 → 订阅方式」选择 **使用长连接接收事件（WebSocket）**，添加事件 **`接收消息 v2.0 (im.message.receive_v1)`**；
5. 发布应用版本后，把 **App ID** 和 **App Secret** 填入 `.env` 的 `FEISHU_APP_ID` 和 `FEISHU_APP_SECRET` 重启容器即可！
6. 在飞书里给机器人发片名或夸克链接 → 看到编号后回复 **`1`**（单次转存）或 **`1+`**（转存并加入每日追更）。

### 3. 钉钉机器人（国内直连、免公网 IP）
1. 登录 [钉钉开放平台](https://open-dev.dingtalk.com) 创建企业内部应用并添加 **机器人** 能力；
2. 消息接收模式选择 **Stream 模式**，发布上线；
3. 把应用的 **Client ID（AppKey）** 和 **Client Secret（AppSecret）** 填入 `.env` 的 `DINGTALK_CLIENT_ID` 和 `DINGTALK_CLIENT_SECRET` 重启容器；
4. 在钉钉里直接给机器人发片名或夸克链接，回复 **`1`** 或 **`1+`** 即可。

### 4. Telegram 机器人（可选）
- 填入 `TG_BOT_TOKEN` 和 `TG_CHAT_ID` 即可自动启用，支持 Inline 按钮点击与 `/setcookie` 阅后即焚。

---

## 🔌 自配搜索源（BYO Search）

本项目**默认不内置任何资源频道或网站**，你可以通过以下任意方式使用：

1. **零搜索源直传模式**：在 Web 面板或机器人里直接粘贴/转发夸克分享链接（`https://pan.quark.cn/s/...`），自动验活并一键转存或加入每日追更。
2. **接入自建 PanSou**：在 Web 面板「配置与源」或 `.env` 填入 `PANSOU_URL=http://你的PanSou地址:8888`（PanSou 支持大量国内直连插件，无需梯子）。
3. **接入自定义 JSON 搜索 API**：填入 `CUSTOM_SEARCH_URL=http://你的接口/search?q={keyword}`，返回包含 `url` / `title` 字段的 JSON 数组即可自动解析夸克链接并验活。
4. **自行添加频道**：在 Web 面板或机器人用 `/addchannel 频道ID 显示名` 添加你自己维护的公开频道。

---

## 🔑 夸克 Cookie 获取方法

电脑浏览器登录 [pan.quark.cn](https://pan.quark.cn) → 按 `F12` → 切到 **网络（Network）** → 过滤输入 **`sort`** → 刷新页面 → 点击 `sort` 请求 → 切到 **标头（Headers）** → 复制请求标头中 **`Cookie:` 冒号后面的整段内容**（需包含 `__puus=`），粘贴到 Web 面板「配置与源」或机器人 `/setcookie` 中保存即可。

---

## 🤖 机器人通用命令

| 操作 / 命令 | 说明 |
| :--- | :--- |
| **直接发夸克链接 / 片名** | 解析链接或检索自配源并深度识别集数（TG 点按钮；飞书/钉钉回复 `1` 存单个、`1+` 加追更、`all` 合并存全部、`all+` 全部存并追更） |
| `/hot [分类]` | 查看豆瓣热门综艺/国产剧/电影/动漫推荐（如 `/hot 电影`） |
| `/tasks` | 查看每日追更列表 |
| `/replace <任务编号> <候选编号>` | 将已失效的追更任务替换为推荐新源并立即同步（加 `0` 可忽略） |
| `/del <编号>` | 删除指定追更任务（飞书/钉钉；TG 直接点删除按钮） |
| `/run` | 立即手动执行一次全部追更任务 |
| `/sign` | 查看夸克账号容量并执行今日签到 |
| `/setcookie <Cookie>` | 远程更新夸克 Cookie |
| `/status` | 查看任务数、定时规则与下次自动运行时间 |

---

## 🙏 致谢（Acknowledgements）

本项目工作流思路受到以下优秀开源项目启发，特此致谢：

- [Cp0204/quark-auto-save](https://github.com/Cp0204/quark-auto-save) — 夸克网盘自动签到与追更自动化思路
- [jiangrui1994/CloudSaver](https://github.com/jiangrui1994/CloudSaver) — 网盘资源聚合搜索与转存工作流思路
- [fish2018/pansou](https://github.com/fish2018/pansou) — 可选对接的高性能网盘聚合搜索 API 生态

---

## ☕ 赞助支持

TeleQuark 完全免费且基于 MIT 协议开源，无任何广告或功能限制。如果这个项目帮你省了折腾时间，欢迎点个 ⭐ Star 支持；如果你愿意请作者喝杯咖啡，也可以通过爱发电自愿赞助：

- **爱发电**：[https://ifdian.net/a/huangkunbot](https://ifdian.net/a/huangkunbot)

> 说明：所有赞助均为纯自愿的开源维护支持（不会自动续费），不附带任何第三方资源提供或商业承诺。

---

## ⚠️ 免责声明

本项目仅为个人合法云盘文件管理与自动化工具，**不内置、不提供、不存储、不分发任何影视资源内容或第三方资源站点链接**。所有搜索源及分享链接均由用户自行配置提供。请遵守当地法律法规及网盘服务条款，切勿设置过高的定时频率以免触发平台风控。

## 📄 License

[MIT License](LICENSE)
