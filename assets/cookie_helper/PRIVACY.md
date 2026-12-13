# AliceUID Cookie 助手 隐私政策（Privacy Policy）

生效日期：2026-12-13

## 1. 数据读取范围（最小化原则）
- 本扩展**仅**声明对 `https://*.blablalink.com/*` 的 Cookie 读取权限，用于辅助玩家将本人在 Blablalink 官网的登录态绑定至用户自己指定的 AliceUID Bot。
- 读取时在浏览器本地严格过滤，仅提取以下 8 个白名单字段（`path = /`）：
  `game_openid`、`game_token`、`game_channelid`、`game_gameid`、`game_login_game`、`game_adult_status`、`game_uid`、`game_user_name`。
- 本扩展**不会**读取任何其他网站的 Cookie、浏览历史、表单密码或个人文件。

## 2. 零静默采集与显式授权
- 本扩展没有后台定时抓取或静默上报逻辑；仅在用户主动打开扩展弹窗、核对目标 Bot 服务器与区服并**点击确认按钮**后，才执行一次 Cookie 读取与发送。
- 仅在用户主动打开扩展弹窗、核对目标 Bot 服务器与区服并**点击确认按钮**后，才执行一次 Cookie 读取与发送（零通配符宿主权限，发送目标完全由用户粘贴的登录链接或选择的服务器决定）。

## 3. 本地存储与第三方共享
- 本扩展仅使用 `chrome.storage.local` 在本地保存用户最近手动连接过的最多 5 个 Bot 服务器域名（不包含任何 Cookie、Token 或账号凭据），用户可随时在弹窗内移除。
- 本扩展不接入任何第三方统计、广告或遥测服务，不向任何开发者自建服务器发送用户数据。

---

## English Summary
- **Minimal Scope**: Reads cookies strictly from `blablalink.com` / `api.blablalink.com` and filters locally to only 8 whitelisted Blablalink session keys (`game_openid`, `game_token`, etc.).
- **Explicit User Action Only**: Never collects or uploads data in the background. Cookies are read and sent solely when the user explicitly clicks the confirmation button in the popup after reviewing the target self-hosted AliceUID Bot origin and game region.
- **No Tracking / No Third Parties**: Only stores up to 5 user-chosen Bot origins locally in `chrome.storage.local` (never cookies or tokens). No analytics, ads, or third-party servers.
