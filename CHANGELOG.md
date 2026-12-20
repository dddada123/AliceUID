# CHANGELOG

当前版本 **1.5.03**。相近小版本按功能阶段归档汇总，保留核心特性、重要修复与升级注意事项。使用说明见 [README](README.md)，架构与开发约定见 [开发文档](DEVELOPMENT.md)；`1.4.22` 及之前的逐版完整历史记录已归档至 [`assets/doc_backup/CHANGELOG_v1.4.22_20261213.md`](assets/doc_backup/CHANGELOG_v1.4.22_20261213.md) 与 [`assets/doc_backup/CHANGELOG_v1.3.09_20261124.md`](assets/doc_backup/CHANGELOG_v1.3.09_20261124.md)。

---

## 1.5.03 · 修复 `nk资源查询` 双触发误报用法提示（2026-12-20）

- **命令拆分与短词让路**：修复 `nikke_status/commands.py` 将 `('资源查询', '资源', '保管箱')` 注册在同一触发器元组中导致发送 `nk资源查询` 时先命中短词 `'资源'`（余留 `'查询'` 触发误报 `用法：...`）再出图的问题；拆分后 `('资源查询', '保管箱')` 使用 `block=True`，`'资源'` 保持 `block=False` 并在 `text.startswith('查询')` 时直接让路，兼容新老版本 GsCore 分发顺序且不与 GsCore 内置指令冲突。

---

## 1.5.02 · `NIKKE_OFFICIAL` 纳入三主题随机策略与昼夜日间双亮随机（2026-12-15）

- **随机池纳入仿官方主题**：`纯随机`、角色练度随机（`横版随机` / `纵版随机` / `全部随机`）及个人突袭随机均纳入 `official`（`light` / `dark` / `official` 三主题随机）。
- **三态轮替交替**：`交替` 策略升级为 `亮色 → 暗色 → 仿官方 → 亮色` 三主题轮替（同请求任务内幂等、三套独立缓存槽互不串图）。
- **昼夜日间双亮随机**：`昼夜` 策略在北京时间 `06:00~17:59` 于「原版亮色」与「仿官方」之间随机选定并按单次请求任务锁定缓存槽，`18:00~05:59` 自动使用暗色主题。
- **配置与覆盖同步**：单次命令 `官方` 后缀不再强制覆盖纵版用户偏好（保留 `纵版官方`）；同步更新后台配置选项说明。

---

## 1.5.01 · `NIKKE_OFFICIAL` 官方战术 HUD 主题接入与体验优化（2026-12-15）

### 1. 正式接入 `NIKKE_OFFICIAL`（方舟通透战术 HUD 主题）
- **配置与背景复用**：`AliceUID_CardTheme` 新增 `official`、`AliceUID_CharacterCardStyle` 新增 `横版官方`（默认值保留不变）；横版/竖版背景直接复用 `aliceuid_pic/landscape/day` 与 `portrait/day` 目录。
- **全家族卡片全链路联动**：新增共享 `templates/nikke_official_v3.css`（严格 `pytakumi` 原生兼容，无网格衬底、通透冷白玻璃 + 浅冷银灰金属槽 + 克制单锚点半透深炭/电光蓝玻璃），全面覆盖 **横版/纵版角色练度（含别名与 `纵版官方`）、指挥官名片（主推纯白小图标防黑叠黑）、资源查询（紧凑圆环与详细网格双布局 + 原生 `dark` 深海发光圆环）、主力与图鉴、联盟出刀、会战 BOSS 血量、个人突袭推荐（实质亮色官方主题）、官网活动日历、帮助卡片、插件自检、角色别名查询及攻略公告长图**。

### 2. 高频体验优化与问题修复
- **单次指令临时切换主题**：`nk信息`、`nk<角色>练度/面板`、`nk资源查询`、`nk个人突袭推荐`、`nk自检` 均支持末尾追加 `[官方 / 亮色 / 暗色]` 临时切主题，自动复用本地快照缓存秒出图且绝不串图。
- **高频简写别名**：`nk资源查询` 新增 `nk资源` / `nk保管箱` 简写指令。
- **对齐与同步**：`nk信息` 补齐对齐全局 `glass_strength` 背景模糊设置；`nk帮助` 与 `nk自检` 同步补充新主题与别名展示。
- **公告/攻略长图多余空行修复**：修复 Blablalink 官方帖含 `<div><br></div>`、连续空段或末尾空行在 `pytakumi` 中被放大为双倍/四倍空行导致长图无故拉长的问题（折叠规范为紧凑定高分段 `.post-gap` 并去除首尾空段）。

---

## 1.5.0 · 里程碑正式版：MV3 浏览器助手、官方公告推送、SP 立绘差分与全仓文档重构（2026-12-13）

本版本汇总 `1.4.01`～`1.4.22` 共 22 个迭代周期的重大更新并完成全仓文档、版本号与体验收口：

### 1. 内置 MV3 浏览器 Cookie 助手与全新登录体验
- **内置配套浏览器扩展（`v1.0.1`，兼容 Chrome / Edge 商店规范）**：位于 `assets/cookie_helper/` 与 `assets/aliceuid-cookie-helper.zip`（约 58 KB，复用 `ICON.png` 4 尺寸图标、含 `PRIVACY.md`），仅声明 `https://*.blablalink.com/*` 权限，本地严格过滤 8 项白名单字段并输出标准 Netscape 7 列格式（含 `expirationDate`），绝不静默上传。
- **零权限弹窗首开一步绑定 & 严格扩展 CORS**：后端 `login_transport_policy` 仅对 `/nikke/api/ext/session`、`/nikke/api/ext/cookie`、`/nikke/api/status` 响应 `OPTIONS` 预检并严格校验 `Origin` 匹配 `^chrome-extension://[a-p]{32}$`；打开弹窗即自动核对会话并支持 **自动识别已开登录页 / 粘贴专属链接 / 记住 Bot 后输入 8 位短匹配码（如 `K7M9-P4X2`）** 三合一绑定，重开自动接续 `logging_in` 轮询。
- **双通道下载与登录页重构**：支持 `GET /nikke/cookie-helper/download` 本机穿透直下与 `pic_sync.py` GitHub CDN 镜像加速（可配商店直达链接 `AliceUID_CookieHelperStoreUrl`）；登录页统一 `400px` 卡片、压缩 `.cookie-editor` 至 `96px` 消除跳变、新增直达 Blablalink 按钮、`安装AliceUID浏览器助手 推荐` 按钮及 4 步图文弹窗（含 `edge://extensions` / `chrome://extensions` 一键复制）。
- **三方式引导与邮箱开关**：群聊登录指引优化为「方式一：AliceUID 浏览器助手（推荐） / 方式二：网页账号密码 / 方式三：`Get cookies.txt Clean` 通用兜底」；新增 `AliceUID_EnableEmailLogin`（默认 `False`）控制邮箱入口显隐。
- **网页登录链路稳定化**：`nikke_login/browser.py` 路由拦截首页冗余重资源、DOM 顶栏定位、`#loginPwdForm_password` 防卡死、`_find_captcha()` 跳过隐藏预加载框并新增 `captcha_kind="click"` 2D 点选/点击官方验证人工中转。

### 2. NIKKE 官方公告查询、20 分钟自动推送与独立媒体代理
- 新增 `nikke_news/` 模块：拉取 Blablalink 官方主页并简繁适配，8 大分类关键词归类、`news/news.sqlite3` 独立存储、冷启动建库防刷屏、`nk公告` / `nk刷新公告` / `nk订阅公告`（群主/群管/Bot主）默认合并转发不 `@` 人。
- 新增 `nikke_news/video.py` 与 `AliceUID_MediaProxy` / `MediaProxyMode`：支持 YouTube 封面提取（14 天缓存，防 SSRF 校验）以及 **技能展示 / 壁纸 / 月历 / 头像 / 四格漫画** 类公告高清原图×N + 完整长图双发。

### 3. SP 特殊角色立绘差分、Liquid Glass 与智能人脸居中
- 新增 `nikke_resource/special_art.py`（`AliceUID_UseSpecialArt`，物理隔离 `sp/characters/{full,portraits}/`）：严格按 `(kind, rid, skin_index)` 匹配绝不覆盖玩家皮肤，支持 `embed_size=(2400, 2400)` 1:1 高清裁边与 `detect_sp_anchor()` 智能锚定，接入角色面板与 `nk信息` 主推大立绘。
- 全面升级 Liquid Glass 视觉体系：新增 `AliceUID_GlassStrength`（背景模糊，默认 `0%`）、`AliceUID_CardBlur`（面板模糊，默认 `0%`）、`AliceUID_CardTransparency`（透明度，默认 `50`）与 `AliceUID_ThemeRandomStrategy`（`纯随机` / `交替` / `昼夜`）；`nikke_render/wallpaper_focus.py` 内置 YuNet ONNX 模型实现 `nk资源查询` 与 `nk帮助` 底图人脸居中裁切（`AliceUID_ResourceSmartFocus`）。
- 重构 `help.html` 为紧凑双列全整数像素字号并精简合并同类指令；新增 `nk自检`（`1280×720` Bento 诊断卡片，支持卡片/转发/文字三模式）与 `nk清理缓存`。

### 4. DILDORO 个人突袭三项官网隐私联动与全链路双文风
- `nikke_privacy/service.py` 扩展按需差集临时公开与后台自动恢复至三项（`show_my_game_card`、`show_nikke_info`、`show_outpost_info`）；`nikke_solo/site.py` 接入连接池复用与 `inspect_cached()` 10 分钟短缓存，消除误报“网站更新检查失败”。
- `nikke_message/persona.py` 补齐个人突袭与隐私状态全部回复的 `爱丽丝风格` / `默认说明文` 双文风，统一精简提示并保留 `https://dildoro.com/`。

---

## `1.4.x` 阶段变更摘要（完整记录见归档文档）

- **`1.4.21`～`1.4.22`**：内置 MV3 浏览器 Cookie 助手（`v1.0.0` → `v1.0.1`）、8 位短匹配码、严格扩展 CORS 取消授权弹窗、登录页防跳变重构、邮箱登录后台开关与 4 步安装指引完善。
- **`1.4.17`～`1.4.20`**：登录链路路由裁剪提速、`BrowserManager.ready_keys` 就绪缓存、2D 点选验证中转、三项官网隐私联动恢复、个人突袭短缓存复检与全链路双文风。
- **`1.4.11`～`1.4.16`**：NIKKE 官方公告系统（含 YouTube 封面代理与技能/图集原图双发）、SP 立绘差分系统与 1:1 高清原生嵌入、帮助图紧凑双列重构与 8192px 场景安全钳位。
- **`1.4.01`～`1.4.10`**：纵版角色面板重构、`nk出刀` 双列榜单、`nk自检` 与 `nk清理缓存`、`nk我的状态` 状态聚合修复、YuNet 底图人脸居中裁切与 Liquid Glass 视觉升级。
