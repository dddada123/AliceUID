# CHANGELOG

当前版本 **1.4.22**。相近小版本按功能阶段归档汇总，保留核心特性、重要修复与升级注意事项。使用说明见 [README](README.md)，架构与开发约定见 [开发文档](DEVELOPMENT.md)；`1.3.09` 及之前的逐版完整历史记录已归档至 [`assets/doc_backup/CHANGELOG_v1.3.09_20261124.md`](assets/doc_backup/CHANGELOG_v1.3.09_20261124.md)。

---

## 1.4.22 · 浏览器助手首开即核对、取消权限弹窗闪退与严格扩展 CORS（2026-12-13）

- **彻底解决扩展首次授权失焦关闭问题**：
  - `nikke_login/routes.py` `login_transport_policy` 仅对 `/nikke/api/ext/session`、`/nikke/api/ext/cookie`、`/nikke/api/status` 响应 `OPTIONS` 预检并回显 `Access-Control-Allow-Origin`，严格校验 `Origin` 必须匹配 `^chrome-extension://[a-p]{32}$`（绝不对普通网页放行，不返回 `*`、不开启 `Allow-Credentials`）。
  - `assets/cookie_helper/` 升级至 `v1.0.1`：移除 `manifest.json` 中的 `optional_host_permissions` 通配域权限，删除 `chrome.permissions.request()` 调用，**首次打开弹窗即自动核对会话并直接展示「请核对绑定目标 + 确认提取 Cookie 并绑定」界面**，一步点击即可完成绑定。
- **校验续接与防闪烁优化**：
  - 扩展重新打开时若检测到后台仍处于 `logging_in` 状态，自动接续轮询并回显最终结果；校验提示补明「关闭弹窗不影响后台核验」。
- **`fix1` 登录页安装指引完善**：
  - 优化 `templates/login.html`「安装浏览器助手」弹窗 4 步说明，新增 `edge://extensions` 与 `chrome://extensions` 一键复制按钮并区分 Edge/Chrome 按钮文案，清晰引导安装后登录 Blablalink 一键绑定。

---

## 1.4.21 · 内置 MV3 浏览器 Cookie 助手、8 位短匹配码、登录页重构与邮箱登录开关（2026-12-13）

- **内置 MV3 浏览器 Cookie 助手（Chrome / Edge 通用，兼容 Edge 商店规范）**：
  - 在 `AliceUID/assets/cookie_helper/` 与成品包 `AliceUID/assets/aliceuid-cookie-helper.zip`（约 58 KB）提供纯原生 Manifest V3 扩展（复用 `ICON.png` 4 尺寸图标，含 `PRIVACY.md` 与 `README.md`）。
  - 仅声明 `https://*.blablalink.com/*` 固定权限，目标 Bot 域名经 `optional_host_permissions` 按需单域名授权；严格过滤 `cookie_import.py` 白名单 8 字段并输出标准 Netscape 7 列格式（含 `expirationDate`），绝不静默上传，非本机 HTTP 强警告。
  - 支持三种匹配方式：① 自动识别已打开的 `/nikke/i/{token}` 登录页；② 粘贴专属登录链接；③ 记住目标 Bot 域名后直接输入 8 位短匹配码（如 `K7M9-P4X2`）；内置「仅复制当前站点 Cookie」兜底。
- **后端短匹配码与双通道扩展分发**：
  - `nikke_login/session.py` 新增 8 位去歧义短匹配码与 `ext_submitted` 标记（防止已开网页 `pagehide` 信标误杀扩展校验）；
  - `nikke_login/routes.py` 新增 `GET /nikke/cookie-helper/download`（穿透节点直下）、`POST /nikke/api/ext/session`（脱敏预检 + 单 IP 频控）与 `POST /nikke/api/ext/cookie`，并复用 `pic_sync.py` 镜像体系自动拼装 GitHub CDN 加速下载链接；
  - 新增后台配置 `AliceUID_CookieHelperDownloadMode`（默认本机穿透优先，可切 CDN 镜像优先）与 `AliceUID_CookieHelperStoreUrl`（可选商店链接）。
- **群聊双轨 Cookie 引导与登录页体验重构**：
  - `nikke_login/commands.py` 在登录转发消息中独立发送 8 位短匹配码节点，并保留 `Get cookies.txt Clean` 通用插件方案作为双轨兜底；
  - `templates/login.html` 为「导入Cookie」添加柔和 `推荐` 角标、新增一键跳转 `https://www.blablalink.com/` 按钮与浏览器助手安装弹窗；将 `.cookie-editor` 压缩至 `96px` 并将文件上传收进同行触发器、首次切 Tab 不弹冗余状态栏，基本消除切换跳变。
- **邮箱验证码登录改为后台可控开关（默认关闭）**：
  - 新增 GsCore 后台配置 `AliceUID_EnableEmailLogin`（默认 `False`，注明当前调用官方验证码大概率异常基本不可用）；关闭时前端隐藏邮箱 Tab，后端接口同步拦截。

---

## 1.4.20 · 三项官网隐私联动恢复、个人突袭缓存复检提速与全链路双文风（2026-12-13）

- **DILDORO 同步所需官网隐私三项联动临时公开与后台自动恢复**：
  - 在 `nikke_privacy/service.py` 纳入 **个人主页游戏卡片**（`show_my_game_card`，通过 `/api/ugc/proxy/standalonesite/User/UserPrivacySet` `type=5, is_off=0/1`）、**妮姬资料**（`show_nikke_info`）与 **前哨资讯**（`show_outpost_info`）三项按需差集临时公开，Write-Ahead 持久化记录 `originals`（向下兼容旧版单字段恢复文件），查询结束后仅对仍为公开态的项自动恢复原设置（不覆盖用户手动修改）。
  - `nk妮姬公开状态` 升级展示全部三项当前状态与恢复进度。
- **解决本地缓存误报“网站更新检查失败”**：
  - `nikke_solo/site.py` 单次 `inspect()` 复用同一 `httpx.AsyncClient` 连接池，并为缓存命中路径新增 `inspect_cached()` 10 分钟短缓存复用（`CACHE_INSPECT_TTL = 600`），`CACHE_CHECK_SECONDS` 放宽至 `5` 秒；未完成联网核对时仅记后台诊断，前台改以中性提示“暂未联网核对赛季”，不再误报检查失败。
- **个人突袭与官网隐私全链路双文风**：
  - 在 `nikke_message/persona.py` 补齐 `solo_cache_reply`、`solo_fresh_reply`、`solo_fallback_reply`、`solo_privacy_restore_note`、`solo_error_reply` 与 `privacy_status_text` 双文风函数（`爱丽丝风格` 与 `默认说明文`），兼顾角色沉浸感与简洁性。

---

## 1.4.19 · 精简个人突袭推荐聊天回复与卡片内部提示文案（2026-12-12）

- **聊天提示精简**：精简 `nikke_solo/commands.py` 与 `nikke_message/persona.py` 中缓存命中、实时同步、旧结果兜底、排队/测算等待、临时公开隐私提醒、后台恢复附注、用法及超时异常文案，去除内部实现术语并统一保留 `https://dildoro.com/` 与核心刷新指令。
- **卡片内说明精简**：精简 `nikke_solo/site.py`、`nikke_solo/draw.py` 与 `templates/solo.html` 中的手动选属警告、卡底状态说明、模拟配置标签及合并底部免责提示，保持结果信息清晰紧凑。

---

## 1.4.18 · 修复腾讯验证隐藏预加载框截胡与新增 2D 点选/点击验证中转（2026-12-12）

- **解决邮箱/账密验证被预加载隐藏框截胡的问题**：重写 `nikke_login/browser.py` `_find_captcha()`，遍历全部验证 frame 并校验视口内坐标与 DOM 可见性，优先命中当前活跃弹窗（`tcaptcha_iframe_drag` / `tcaptcha_iframe_dy` / `tcaptcha_iframe_eo`），不再被 `top: -1000000px` 隐藏预加载框截胡；同步补齐 `qcloud.com`、`tencentcloudcs.com`、`cloudcachetci.com`、`007.qq.com`、`gjacky.com` 到路由放行白名单。
- **支持点选/九宫格/`eo` 点击类官方验证（纯人工中转）**：`_detect_captcha_kind()` 与 `_captcha_image_ready()` 自动识别点选与点击组件；`session.py` / `routes.py` / `templates/login.html` 新增 `captcha_kind="click"` 2D 点选画布（编号标点、撤销/清空/提交），保持 `400px` 卡片等宽及邮箱实验性提示、导入 Cookie 推荐提示不变。
- **邮箱链路与脱敏诊断增强**：`open_email_form()` 填完邮箱后触发 `blur()` 对齐官方校验；`EmailResponses` 增记 `2170` 状态，`_wait_official()` 输出脱敏 `CAPTCHA_FRAME` 诊断日志（仅包含 `frame_id` / `kind` / `size`）。

---

## 1.4.17 · 登录链路提速稳定化、邮箱登录恢复（实验性）、登录页宽度统一与个人突袭网址补齐（2026-12-12）

- **网页登录全链路提速与防卡死修复**：
  - 在 `nikke_login/browser.py` 新增首页非必要重资源路由拦截（拦截 YouTube/统计与非验证码媒体/帖子大图，严格放行官方认证与腾讯滑块资源，异常自动回退直连），大幅缩短 `blablalink.com` 首页加载耗时；
  - 移除 `5s` 死等与硬编码坐标盲点，改为有界重试与顶栏头像 DOM 定位点击，并修复提交密码后清空 `#loginPwdForm_password` 未设短超时与异常保护导致卡死 30s 超时的问题；
  - 新增 `_PasswordResponses` 脱敏监听账密接口返回码与断网异常，错密/限流/连接失败秒级提示；补齐分阶段诊断日志；
  - `nikke_browser/runtime.py` 增加 `BrowserManager` 进程内就绪缓存消除每次登录双开 Chromium，并接入 `ProxyEndpoint.playwright_proxy()` 支持带账密代理，同时让 `_validate()` 与 `selected_role()` 沿用 `AliceUID_Proxy`。
- **恢复邮箱验证码登录（实验性）**：
  - 将 `nikke_login/email_flow.py` `EMAIL_LOGIN_AVAILABLE` 恢复为 `True`，并补齐 `EmailResponses` `requestfailed` 监听与移除 `submit_email_code()` 提交时二次滑块的 15s 误超时阻塞；
  - 登录页明确标注邮箱验证码为**实验性**（部分网络环境可能出现无法加载验证码问题），并突出提示**最推荐登录方式为导入 Cookie**（与本地浏览器共享登录状态，可一定程度上维持更持久）。
- **登录页卡片宽度统一与排版优化**：
  - 移除 `templates/login.html` `.card.cookie-mode` 560px 宽度覆盖，统一三种登录模式卡片宽度为 `min(400px, 100%)`（0px 横向跳变），收紧 `.cookie-editor` 高度至 `176px` 减小切换纵向落差。
- **个人突袭回复补回 DILDORO 网址**：
  - 在 `nikke_solo/commands.py` 全部出图回复（缓存命中、实时重算、写缓存失败、旧图降级）及异常提示、`nikke_message/persona.py` 爱丽丝风格等待提示中统一附带 `https://dildoro.com/`。

---

## 1.4.16 · 技能展示与图集类官方公告高清原图独立转发（2026-12-02）

- **技能展示公告归类与关键词筛选**：在 `nikke_news/classifier.py` 将 `技能展示 / 技能介绍 / 技能说明` 纳入 `recruit`（新妮姬/招募）分类并支持 `nk公告 技能` 检索，确保「核心公告」订阅不会漏推技能展示帖；启动自动轻量重分类历史 `other` 帖。
- **高清原图 + 完整长图双发（对标 `nk会战攻略`）**：对 **技能展示** 与 **壁纸（桌布）/ 月历 / 头像发放 / 四格漫画** 类公告，自动提取最多 9 张原分辨率高清图（落盘缓存 `news/media/original/`，复用 `1.4.15` 媒体代理出口与防 SSRF 校验），一次下载同时作为**独立图片气泡**与**长图 `image_seed`** 双处复用，实现 `[标题来源, 独立高清原图×N, 公告正文长图, 精简纯文字]` 合并转发。
- **消息封装与包体清理**：统一封装 `nikke_news/commands.py` 转发图片节点为 `MessageSegment.image`，并清理残留调试备份目录。

---

## 1.4.15 · 公告 YouTube 视频封面提取与独立媒体代理出口（2026-12-01）

- **官方公告视频元数据识别与旁表持久化**：在 `nikke_news/store.py` 新增 `news_video` 旁表（零迁移兼容旧库），于 `sync_latest()` 与 10 分钟节流回填 `backfill_videos()` / `build_delivery()` 按需补拉时解析 `ext_info` 中的 `youtube` / `youtubeshort` 视频，并写入空标记行避免无视频帖重复扫描。
- **独立媒体代理与四档出口策略**：新增 `AliceUID_MediaProxy`（`secret=True`，留空回退 `AliceUID_Proxy`，经 `ProxyEndpoint` 校验并脱敏日志）与 `AliceUID_MediaProxyMode`（`自动` / `代理优先` / `仅代理` / `仅直连`），结合 10 分钟域名级出口记忆与防 SSRF 跳转校验，按「官方封面 → `maxresdefault` / `oar2` / `hqdefault`」链拉取并缓存至 `news/media/video/{video_id}.jpg`（14 天 TTL）。
- **长图视频块、降级占位条与尾部精简**：通过 `image_seed` 将封面安全注入 `render_post_long_image_with_meta()`（不跳过正文其他图片下载），按真实长宽比自动区分 760px 居中竖屏与 520px 通栏横屏；全部候选失败时插入带深色三角图标的 `.post-video-missing` 占位条；同步合并官方帖尾部冗余话题标签裁剪（`trim_social_tail`）与块级排版优化。

---

## 1.4.14 · 宽幅大立绘与 SP 立绘高清原生嵌入修复（2026-11-30）

- **修复宽幅大立绘“先压至 1200 宽再放大”导致糊片的问题**：
  - 将 `nikke_api/resource.py` 中 `RESOURCE_TYPES['full'].embed_size` 由 `(1200, 1800)` 提升至 `(2400, 2400)`，在不改变任何角色显示比例的前提下消除宽幅官图被提前降采样的画质损失。
  - `special_art.load_special_art_payload('full', ...)` 对裁除透明留白后的 SP 大立绘在 `2400px` 单边与 `7.5M` 总像素内 **1:1 保留原生清晰度**（例如神莲 `c472_00.png` 由 `1200×1146` 恢复至原生 `1786×1705`，接近 144 DPI 渲染像素 `1:1` 对齐）。
  - 递增角色卡片渲染缓存版本 `alice-v1414-bento-1`，升级后自动刷新清晰立绘。

---

## 1.4.13 · SP 大立绘裁边与智能锚定、公告列表默认转发、长图分段与视频预览嵌入（2026-11-30）

- **SP 大立绘尺寸与居中对齐修复**：
  - `special_art.load_special_art_payload()` 对齐官方 `resolved_source()`，读取原图 `alpha bbox` 后自动裁切透明留白并按 `embed_size` 编码（解决 `4096×2048` 含巨量透明边的 SP 立绘超 `8M` 像素阈值导致 `upper_body_placement()` 退化为左上角小图的问题）。
  - 新增 `detect_sp_anchor()` 复用内置 YuNet 为 SP 大立绘自动识别头部锚点，并在 `nikke_resource/service.py` 与 `nikke_profile/presentation.py` 同步接入，确保横版角色卡与 `nk信息` 主推大立绘保持与官图一致的比例与居中构图。
- **官方公告列表转发与长图排版增强**：
  - `nk公告` 列表默认接入 `send_with_forward(..., config_key='AliceUID_NewsForward')` 合并转发（对齐 `nk攻略查询`）。
  - 升级 `_TakumiHtmlSanitizer` 保留纯文本 `\n` 与空行段落（`<br />` / `.post-gap`），修正官方公告页脚文案为 `官方来源`。
  - 支持从 `<video poster>`、YouTube `<iframe>`（自动拉取 `hqdefault.jpg`）及直链 `.mp4`（OpenCV 限时抽首帧非黑画面）提取视频预览图并叠加 `▶ 视频预览` 徽章嵌入长图。

---

## 1.4.12 · 帮助图紧凑双列重构/人脸居中、公告长图修复与 SP 立绘全链路修复（2026-11-30）

- **修复 `nk帮助` 超 8192px 崩溃并重构为紧凑双列 + 智能人脸居中**：
  - 在 `nikke_render/theme.py` 为场景图增加 `MAX_SCENE_SIDE = 8192` 单边钳位（`box_scale` 同步缩放），并新增公共 `page_scrim()` 随 `AliceUID_CardTransparency` 联动调节蒙层透明度。
  - 重构 `help.html` / `help_v2.css`（全整数像素字号、单行双列高密度条目）并合并精简同类指令（普通用户 49→36 条、Bot 主 67→51 条，含补齐 `1.4.11` 官方公告指令）；场景高度动态钳位 `1250–1700px`，接入 `AliceUID_ResourceSmartFocus` 实现帮助图背景 YuNet 人脸居中裁切。
- **修复 `nk公告` 长图静默失败**：修正 `nikke_news/service.py` 调用 `render_post_long_image_with_meta()` 的参数签名与 `dict` 载荷，移除冗余预下载，异常时输出完整诊断日志。
- **修复 SP 立绘差分（如红莲：弑神 `c472_00.png`）不生效**：
  - 修复 `nikke_resource/special_art.py` 误导入不存在的 `media.resource_dir`（改用 `external_resource_root()`）导致 SP 索引为空的致命问题。
  - 角色面板与名片渲染缓存键纳入 `AliceUID_UseSpecialArt` 开关、SP 文件 `sha256` 及 `framing` 摘要，并在大立绘渲染时接入 `sp_framing` 缩放与偏移；同步更新内置 `data/pic_manifest.json`。

---

## 1.4.11 · NIKKE 官方公告查询/20 分钟自动推送与 SP 立绘差分系统（2026-11-30）

- **NIKKE 官方公告查询与 20 分钟自动推送（`nikke_news`）**：
  - 接入 Blablalink NIKKE 官方主页（`x-language: zh-TW` + 自动简繁转换），复用 `pytakumi` 公告长图渲染与关键词 8 大分类归纳（维护更新 / 异常修复 / 新妮姬招募 / 时装皮肤 / 活动预告 / 开发笔记 / 衍生内容 / 其他动态）。
  - 新增 `nk公告 [分类/关键词]`（含 120 秒 `nk公告1~10` 点选）、`nk订阅公告` / `nk取消订阅公告` / `nk公告订阅状态`（群主、群管理员、Bot 主均可管理，默认订阅全部公告）与 Bot 主 `nk刷新公告`。
  - 挂载 GsCore 共享调度器每 20 分钟增量轮询，冷启动建库不刷屏、`(group_id, post_uuid)` 严格去重，优先合并转发（不 `@` 人），失败自动回退「标题 + 长图」普通发送。
- **外置图库 SP 立绘差分系统（`nikke_resource/special_art.py`）**：
  - 在 `aliceuid_pic/sp/characters/{full,portraits}/` 独立分发 SP 大小立绘（与官方原图物理隔离，绝不删除/覆盖官方图片，且严格精确匹配 `(resource_id, skin_index)` 绝不顶替玩家已穿戴皮肤）。
  - 启动期一次性扫描建立 `O(1)` 内存索引（渲染非 SP 角色零磁盘探测），图库同步/后台上传自动刷新并支持手动删图安全回退；新增开关 `AliceUID_UseSpecialArt`（默认开启）及大小立绘双上传入口 `AliceUID_UploadSpecialFull` / `AliceUID_UploadSpecialPortrait`。
  - 配套在 `AliceUID_PIC` 仓库提供一体化管理工具 `manage_pic_repo.py`（全仓 9 类壁纸/字体/SP 立绘管理、全妮姬编号映射同步 `nikke_roster_map.json` 及批量图床外链 CSV 导入导出）。

---

## 1.4.10 · `nk资源查询` 底图人脸居中裁切与头部胶囊对齐（2026-11-30）

- **资源卡片竖版背景人脸智能居中**：
  - 新增 `nikke_render/wallpaper_focus.py`（内置 `227 KB` 开源 YuNet ONNX 检测器，通过 OpenCV 5.0 `FaceDetectorYN_create` 内存加载，本地 `cache/wallpaper_focus.json` 持久化缓存），在 `nk资源查询` 裁切竖版壁纸时自动识别主角色面部中心并对齐至卡片视觉中心（`target_y = 0.48` + 上下边界安全钳位；纯风景/未命中时平滑回退原居中裁切）。
  - 新增后台开关 `AliceUID_ResourceSmartFocus`（默认开启），并严格隔离作用域——仅影响 `nk资源查询`，其余卡片保持原有裁切方式不变。
- **修复指挥官区服与 UID 胶囊文字纵向偏移**：修正 `status_resources_compact_v2.css` 与 `status_resources_v2.css` 中 `.meta-micro-pill` 的顶部内边距与图标负外边距，使区服及 UID 文本与图标完全垂直居中对齐。

---

## 1.4.09 · `nk自检` 开放式无边框立绘舞台与智能构图（2026-11-29）

- **左侧装饰舞台对齐 `nk横版角色卡` 风格**：移除 `1.4.08` 左侧立绘卡片边框与框底，改为全画布 `.stage-scrim` + `.panel-ambient` 渐变过渡与开放式 `.wide-art`（`overflow: visible`），让 **爱丽丝：仙境兔女郎** 透明大立绘自然融入背景。
- **恢复智能锚点构图**：`prepare_self_check_art()` 与 `render_self_check_html()` 接入 `cached_anchor` + `upper_body_placement()` + `_scale_placement(..., 0.94)` 智能识别定位与 `portrait_shadow()` 轮廓柔光。

---

## 1.4.08 · `nk自检` Bento 诊断卡片与三模式输出（2026-11-29）

- **全新 `nk自检` Bento 诊断卡片**：
  - 采用 `1280×720` CSS px（`dpi=144` → `1920×1080`）Liquid Glass Bento 布局，左侧为 **爱丽丝：仙境兔女郎**（`c195_00`）纯装饰透明立绘窗（定制居中构图，无多余角色名模块；本地未下载立绘时自动降级为圆角玻璃壳 `ICON.png`），右侧集成运行环境与核心依赖、核心服务与配置健康、本地数据概览及 5 项可再生缓存分桶明细。
- **三模式输出体系（`AliceUID_SelfCheckMode`）**：
  - **模式 1 · 卡片模式（默认）**：直接发送自检卡片 PNG，不 `@` 任何用户；渲染异常时自动静默回退纯文本报告。
  - **模式 2 · 转发模式**：经 `send_with_forward` 合并转发纯文本自检报告 + 自检卡片图片（不 `@` 人）。
  - **模式 3 · 纯文本模式**：直接发送纯文本自检报告（兼容 `1.4.07` 原版输出）；支持 `nk自检 卡片/转发/文字` 与 `亮色/暗色` 单次临时覆盖。

---

## 1.4.07 · 远端动态图库清单、增量同步与每日静默巡检（2026-11-28）

- **远端动态 `pic_manifest.json`（图库与插件彻底解耦）**：
  - 启动检查、每日巡检与 `nk更新图库` 统一先拉取 `dddada123/AliceUID_PIC` 仓库最新 `pic_manifest.json`（带分钟级防缓存参数与路径/公网 HTTPS 安全校验），并缓存至 `resource/pic_manifest.cache.json`（本地缓存 → 内置保底三层回退）；
  - **智能增量同步**：远端清单新增或 SHA-256 变更的素材自动增量下载/覆盖，上游已删除的旧字体或旧图不再请求（消除 404 与 `nk自检` 缺项误报），且**绝不删除**用户上传或本地已有文件。
- **三触发重扫与反馈升级**：
  - 在 GsCore 共享调度器新增每日北京时间 `04:30` 静默巡检（`aliceuid-pic-daily-sync`），清单未变时零图片流量秒跳过；
  - `nk更新图库` 回执新增清单来源与新增/更新/已就绪统计，`nk自检` 同步展示缓存清单来源与同步时间戳。

---

## 1.4.06 · 全套底图单次高清缩放、无损图标与原生抗锯齿字体升级（2026-11-28）

- **全套卡片底图按成品 DPR 单次缩放铺满横向**：`apply_theme()`、`wide_backdrop()`、`compact_backdrop()` 统一以最终成品物理像素（`scene_width × dpr`）作为唯一缩放目标，原图更宽则单次缩小、更窄则单次拉伸适应（100% 填满横向），消除过去先缩 1x 再被 1.5x 拉伸发虚的问题。
- **图标零异常压缩**：`nk资源查询` 移除对资源小图标的提前降采样与重度锐化，直接无损嵌入原始 PNG；光学圆环与微图标（`12px`/`16px` 偶数尺寸）均按真实 `dpr` 输出原生物理像素 PNG。
- **字体原生清晰抗锯齿**：消除 `nk资源查询` CSS 中的全部小数与过小字号（最小整数 `10px`），并以整数 `2.0x`（`192 DPI`，输出 `1460×984`）渲染资源查询卡片，消除 `1.5x` 非整数栅格化带来的字体锯齿。

---

## 1.4.05 · 修复外置图库启动同步调度与默认字体自动回切（2026-11-28）

- **修复外置图库/字体启动自动拉取未触发**：将启动补齐任务由同步导入阶段 `asyncio.get_running_loop()` 改为挂载至 GsCore 共享 `AsyncIOScheduler`（启动 2 秒后自动检查并静默补齐缺失图片与字体）。
- **修复首次安装默认字体未自动回切**：出厂默认项保持 `AaZongYiYuan-2.ttf`（文件未就绪时临时兜底黑体，后台下载完成后自动清缓存并无缝切换为圆体，无需手动改后台配置）。

---

## 1.4.04 · 图库字体外置轻量包、三选项透明度等级与登录页双主题（2026-11-28）

- **图库与字体外置迁移 + 三段式 CDN 测速下载（插件包极致瘦身）**：
  - 全量壁纸与字体外置至 GsCore 数据目录 `data/AliceUID/resource/aliceuid_pic/`（`landscape|portrait|wallpaper` × `day|night`）及 `resource/formts/`；插件本体仅保留 `ICON.png`、`assets/status` 小图标与映射清单 `data/pic_manifest.json`；
  - 新增 `nikke_resource/pic_sync.py`：支持「图床直链优先 → GitHub 镜像加速（默认 `gh-proxy.com`，支持 `智能测速国内镜像` 10s+20s 并发测速、`hk.gh-proxy.com`、`gh.dpik.top`、`edgeone.gh-proxy.com`）→ GitHub 原生直链兜底」，带域名白名单与 SHA-256 校验；启动时后台异步静默补齐，并新增 Bot 主 `nk更新图库` 与 `nk自检` 图库体检；
  - 完整兼容直接覆盖升级的老用户：读取顺序为「外置 `resource/` → 旧版残留 `card_bg/` 与 `formts/` → 本地极光/黑体兜底」。
- **7 大自定义素材上传 + 登录页亮/暗双主题**：
  - 后台新增 6 类背景图上传（横版/竖版/登录页 × 亮色/暗色）与 1 类自定义字体上传，落盘即刻参与随机抽选或字体下拉列表；
  - 新增 `AliceUID_LoginTheme`（默认 `随机`，可选 `亮色` / `暗色`），新增登录页 Liquid Light 亮色毛玻璃样式并随机抽取对应 `wallpaper/{day|night}/` 背景。
- **模糊度与透明度等级三选项拆分**：
  - 拆分为 `AliceUID_GlassStrength`（背景模糊，默认 `0`）、`AliceUID_CardBlur`（卡片模糊，默认 `0`，固定布局支持框内局部模糊）与 `AliceUID_CardTransparency`（卡片透明度等级 `0~100`，默认 `50` 对应亮色均值 `64%` / 暗色均值 `74%`，`0`=纯实心、`100`=全透明）；
  - 首次升级将老用户非零旧模糊值一次性自动归零，并清理 `1.4.03` 临时键 `AliceUID_CardOpacity`。

---

## 1.4.03 · 全套清透液态玻璃风格升级 & `nk资源查询` 重构（2026-11-28）

- **全套卡片视觉体系原地升级（保留 `1.4.02` 旧版 CSS 至 `assets/css_backup_v1402/`）**：
  - 背景与面板模糊度默认改为 `0%`（`AliceUID_GlassStrength` 默认 `20 → 0`，老用户旧默认值在升级后一次性自动迁移为 `0`），后台保留 `0~100%` 滑块自由开启毛玻璃；
  - 新增后台配置项 `AliceUID_CardOpacity`（卡片面板不透明度 `0~100%`，默认 `64%`，与 `nk别名查询` 一致：亮色 `72%→56%`、暗色 `80%→68%`），同步控制全套玻璃面板与底部 `Powered By` 胶囊；
  - 移除指挥官头像右下角多余的在线状态点，并修复官网活动日历非首要实装错为单列的问题（恢复双列 Grid）。
- **`nk资源查询` 全面重构（默认紧凑版，可选详细版）**：
  - **紧凑版（默认，`730×492`）**：左侧单列招募/积分资源 + 右侧融合前哨基地存储卡（3x 超采样光学渐变圆环、90% 刻度、`充能中`/`即将满仓`、3 项前哨产出及满仓预估）；大数字采用 `<100K` 千分位、`100K+` 整数 `K`、`1M+` 两位小数 `M` 缩写；
  - **详细版（可选，`730×626`）**：8 格全信息网格 + 90% 刻度进度条；
  - 新增后台配置 `AliceUID_ResourceCardLayout`（默认 `紧凑`）及指令参数 `nk资源查询 [紧凑/详细] [刷新]`（5 分钟窗口内切换布局直接复用缓存数据，不额外请求接口）；
  - 全量小尺寸资源图标使用偶数像素 + Pillow 预采样轻度锐化，彻底消除模糊。

---

## 1.4.02 · `nk我的状态` 精准诊断修复（2026-11-25）

- **修复 `nk我的账号` / `nk我的状态` 状态聚合失真**：
  - 修复自动兑换码查询读取了不存在的旧表键名导致始终显示「未开启」的问题，对齐真实 `auto_preferences` 表与默认开启（Opt-out）策略，并精确区分系统总开关与 `AliceUID_EnableWriteOps` 就绪状态；
  - 修复轻量名片（`profile.json`）与全量练度（`snapshot.json` 的 `roster` 字段）缓存时间因调用错误方法被静默跳过的问题，恢复名片与练度缓存时间展示；
  - 细化自动签到与收菜提醒状态文案：区分从未开启、手动关闭、绑定变更撤销授权、连续失败停用与全局暂停原因，并在本会话未开启收菜提醒时提示其他会话已开启数量。

---

## 1.4.01 · 体验优化、纵版面板与会战双列榜单重构（2026-11-25）

- **纵版角色面板与联盟查刀排版修复**：
  - 修复纵版角色练度卡（`570×1048`）底图仍按旧版 `660×982` 预烤毛玻璃框导致错位重影的问题，统一 CSS 类名并补齐半身像回退图标居中缩放；
  - 重构 `nk出刀` 查刀概览的「龙傲天 · 输出前三」与「活菩萨 · 击杀前三」为左右双列 Bento 布局与 Flex 垂直居中行卡片，消除底部留白。
- **高频指令与通用攻略体验升级**：
  - 统一 `nk信息 刷新`、`nk爱丽丝练度 刷新`、`nk卡片 刷新`、`nk图鉴 刷新` 后置刷新语法（完整兼容旧前置写法）；
  - 新增角色名歧义/拼写相近时的 120 秒 `nk查询1~20` 编号点选（与攻略点选按最近会话统一路由），精简练度卡附注并在本地存在攻略时附带直达提示；
  - `nk攻略查询` 点选超时放宽至 `120` 秒，新增分页查询（如 `nk攻略查询 2`、`nk攻略查询 角色 2`），合并转发模式下每页展示 20 条并拆分为两个 10 条气泡。
- **状态聚合、双文风补全与 Bot 主运维工具**：
  - 增强 `nk我的账号`（新增别名 `nk我的状态` / `nk账号状态`），一屏汇总绑定、缓存、自动签到、自动兑换码、收菜提醒与官网隐私状态（不展示猜测的 Cookie 有效期），并修正重登成功通知与说明文案；
  - 补齐未绑定、凭据失效、攻略初始化/等待/未命中/超时等高频提示的「爱丽丝风格 / 默认说明文」双文风；
  - 新增 Bot 主 `nk自检`（环境依赖、外网地址、转发熔断、索引与缓存体积体检）与 `nk清理缓存 [卡片/攻略/日历/突袭/帮助/全部]`；明确提示 `AliceUID_EnableWriteOps` 未开启，并将旧版兼容配置键后移至后台末尾。

---

## 1.4.0 · 攻略查询生态完善、全卡片原生渲染里程碑与文档重构（2026-11-24）

- **里程碑发版与全仓版本号统一**：汇总 `1.3.0`～`1.3.09` 期间已全部验证稳定的核心能力正式升级至 `1.4.0`（本版无运行期功能行为变动，平滑兼容旧版数据与数据库）。
- **文档体系全面焕新与瘦身**：
  - 全面重写更新 `README.md`，补齐通用攻略查询、原生官网活动日历、主力卡片与全量图鉴拆分、Bento v3 指挥官名片、全局主题随机策略、内置别名表与日志脱敏升级等全部已上线能力与 QA；
  - 精简重构 `DEVELOPMENT.md` 与 `CHANGELOG.md`，清理冗余旧版维护笔记，并将旧版开发文档与详细更新日志统一归档至 `assets/doc_backup/`。
- **版本号同步**：统一迭代 `version.py`、`pyproject.toml`、`README.md`、`CHANGELOG.md`、`DEVELOPMENT.md`、`calendar.html` 回退版本号及 `nikke_help/cache.py` 缓存版本号至 `1.4.0`。

---

## 1.3.05 ～ 1.3.09 · Blablalink 通用攻略系统、原生官网活动日历与全局主题策略（2026-11-24）

- **Blablalink 多作者通用攻略查询系统（`nikke_guide`）**：
  - 首批内置作者 `在舒恩裡面卍解【Syuen】`，支持 `nk<角色/别名/关键词>攻略`、`nk攻略查询 [筛选/全部]` 与 60 秒 `nk查询1~10` 点选；
  - 深度联动 `AliasStore` 别名识别与忽略全/半角冒号、空格及双词词序的模糊匹配，严格区分原皮与异格（精确目标未收录时返回 `'suggest'` 同系推荐与快捷指令）；
  - 外语原帖自动通过匿名 `GetPost` 获取官方中文译文并渲染中文长图（接入 `112×112px` 爱丽丝头像同心圆角顶栏与右下角原帖直达二维码），保序合并转发标题/长图/纯文字正文；
  - 新增 SQLite 持久索引、启动自动零网络规则升级（兼容旧库）、每日 `04:15 / 14:15` 增量扫新、24 小时死链容错与 Bot 主 `nk攻略重索引 [清空]`；
  - 引入全局四档自适应并发配图（`GuideImagePacer`: `5 → 3 → 2 → 1` 防风控降级）、GIF 流式首帧无损早停探测（修复首帧截断丢图）、单图磁盘缓存与 60 秒冷却后缺图增量补全。
- **官网活动日历（`nk日历`）与会战攻略全面迁移 `pytakumi`**：
  - `nk日历` 彻底脱离 Playwright，直接读取 `GetCalendarDetail` 与官方 CDN 14 天缓存素材，高还原呈现卡池 Banner、时装头像条、版本活动奖励、模拟室双倒计时与竞技场双赛程表，升级 Bento 品牌顶栏并默认合并转发（`AliceUID_CalendarForward`）；
  - `nk会战攻略` 同步切换至 `pytakumi` 渲染并保留官方赛季校验与组队原图抽取。
- **全局主题随机策略与可观测性升级**：
  - 新增 `AliceUID_ThemeRandomStrategy`（`纯随机` / `交替` / `昼夜`，北京时间 `06:00~17:59` 亮色、`18:00~05:59` 暗色），完整兼容宽/窄角色练度卡随机组合；
  - `nk帮助` 新增「攻略查询」与「收菜与个人突袭」板块；全局命令触发日志自动按 `msg_id` 去重、剥离发送者姓名/QQ 并脱敏凭据，`nk日志导出` 新增 `PyTakumi` 版本信息。

---

## 1.3.0 ～ 1.3.04 · 主力卡片/全量图鉴拆分、内置别名库与名片 Bento v3（2026-11-23 ～ 2026-11-24）

- **指挥官名片（`nk信息`）Bento v3 重构**：融合顶部档案与 5 项核心指标，战役/爬塔接入四大企业官方图标，前哨基地改用 `1 宽 + 2 窄` 阶梯排布，去重队员头像同步器角标并统一主推与队员战力胶囊配色（保留 `profile_classic.html`）。
- **宽版角色面板修复**：消除宽版练度卡亮/暗双主题 `x = 560px` 垂直硬切分割线。
- **拆分 `nk卡片` 与 `nk图鉴`**：`nk卡片` 展示任一技能 ≥ 7 的主力妮姬并自适应列数；`nk图鉴` 展示 10 列全量已持有角色与灰阶未解锁角色；修复 `nk图鉴` 发送校验错位并移除转发被动压缩降质（完全交由后台控制）。
- **内置常用角色别名表**：随包集成 `AliceUID_nk_alias.md`（32 名常用妮姬、48 个社区别名），启动自动合并且用户自定义与 `nk注销别名` 黑名单优先，新增 `nk别名导出`。
- **收菜与会战修复**：修复 `nk开启收菜提醒` 与 `nk会战血量` 头像缺失；支持在睡前 1 小时窗口内执行 `nk收菜免打扰` 时立即补检触发睡前提醒，`nk收菜提醒状态` 新增显示下次睡前检查时间。

---

## 1.2.15 ～ 1.2.23 · Bento 战术玻璃 v2 视觉大统一与爱丽丝双文风（2026-11-22 ～ 2026-11-23）

- **全量卡片切换 Bento 战术玻璃 v2**：角色练度（横/纵版）、名片、资源、BOSS 血量、联盟出刀、图鉴、帮助、别名与个人突袭统一暗版琥珀金 / 亮版珊瑚红视觉令牌（`alice_v2_tokens.css`）；新增横版大立绘缩放微调（`AliceUID_WideArtScaleOffset`）与宽版顶栏别名胶囊；角色样式配置项全面中文化。
- **爱丽丝 / 说明文双文风与通知优化**：新增 `AliceUID_NoticeStyle`（默认 `爱丽丝风格`），覆盖收菜、签到、兑换码、群播报与等待提示；每日签到异常按原因合并人员并默认合并转发（`AliceUID_SignNoticeForward`）；单码重复兑换命中本地记录时由爱丽丝专属提示已兑时间。
- **转发通道隔离与日志排障增强**：将合并转发熔断拆分为文本 / 登录指引 / 含图长卡三条独立通道；优化 `nk日志导出` 保留接口路径同时严守敏感凭据脱敏。

---

## 1.2.0 ～ 1.2.14 · 三档串行调速、个人突袭增强与卡片打磨（2026-11-14 ～ 2026-11-15）

- **稳定三档串行查询**：移除并发分支，提供高速（1 秒）/ 中速（默认推荐 2 秒）/ 缓速（5 秒）三档串行策略；资源查询精简为双必需接口并复用 5 分钟成品窗口。
- **个人突袭（DILDORO）全面加固**：新增五属性独立缓存与赛季自动识别、自动套用网站最新推荐配置、3 轮 20 秒无响应静默重试与个人排队、中文翻译异常切换韩语原文降级出图、受限账号临时公开官网妮姬资料并后台持久化恢复。
- **体验与视觉优化**：首次/重新登录完成后自动回发指挥官名片；统一指挥官与妮姬头像玻璃描边，出刀详情参考成员本地缓存补齐突破角标。

---

## 1.1.x · 全量导出与模拟、联盟会战、自动兑换码与基础架构演进

- 支持本人与公开链接的 Excel 联动筛选 / JSON（`schema_version=3`）全量导出与 1400 级内任意指定等级模拟。
- 落地联盟会战统计（Day1/Day2、排行详情、缺刀/尾刀与历史结算）、三源去重自动兑换码（`cdk.sqlite3`）、社区自动签到/浏览/点赞、前哨收菜提醒与免打扰、宿主机 Playwright 复用及配套 Chromium 自动补装、Core 四名单权限与可选只读 AI 工具。
