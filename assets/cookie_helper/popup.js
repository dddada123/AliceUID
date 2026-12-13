"use strict";

const BLABLA_URL = "https://www.blablalink.com/";
const STORAGE_ORIGINS_KEY = "aliceuid_saved_origins";
const MAX_SAVED_ORIGINS = 5;

const WHITELIST_KEYS = new Set([
  "game_openid",
  "game_token",
  "game_channelid",
  "game_gameid",
  "game_login_game",
  "game_adult_status",
  "game_uid",
  "game_user_name",
]);

const LOGIN_URL_RE = /^(https?:\/\/[^/\s?#]+)\/nikke\/i\/([A-Za-z0-9_-]{12,128})(?:[?#].*)?$/i;
const PAIR_CODE_RE = /^[A-Z2-9]{4}-?[A-Z2-9]{4}$/i;
const RAW_TOKEN_RE = /^[A-Za-z0-9_-]{16,128}$/;

const $ = (id) => document.getElementById(id);

const state = {
  cookieText: "",
  cookieCount: 0,
  savedOrigins: [],
  parsed: null,       // { origin, token, code, fromAutoTab }
  sessionMeta: null,  // returned by /nikke/api/ext/session
  busy: false,
  inspecting: false,
  inspectSeq: 0,
  pollTimer: null,
};

function currentExtVersion() {
  try {
    return chrome.runtime.getManifest().version || "1.0.0";
  } catch (_) {
    return "1.0.0";
  }
}

function compareSemver(a, b) {
  const pa = String(a || "0").split(".").map((x) => parseInt(x, 10) || 0);
  const pb = String(b || "0").split(".").map((x) => parseInt(x, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const da = pa[i] || 0;
    const db = pb[i] || 0;
    if (da !== db) return da - db;
  }
  return 0;
}

function isLocalHttp(origin) {
  try {
    const u = new URL(origin);
    if (u.protocol !== "http:") return false;
    const h = u.hostname.toLowerCase();
    return h === "localhost" || h === "127.0.0.1" || h === "::1" || h === "[::1]";
  } catch (_) {
    return false;
  }
}

function isInsecureHttp(origin) {
  try {
    const u = new URL(origin);
    return u.protocol === "http:" && !isLocalHttp(origin);
  } catch (_) {
    return false;
  }
}

function setStatus(text, kind = "info") {
  const box = $("status");
  if (!text) {
    box.hidden = true;
    box.textContent = "";
    box.className = "status";
    return;
  }
  box.hidden = false;
  box.className = `status ${kind}`;
  box.textContent = text;
}

function formatTtl(seconds) {
  const s = Math.max(0, Math.floor(Number(seconds) || 0));
  if (s >= 60) {
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return rem ? `${m} 分 ${rem} 秒` : `${m} 分钟`;
  }
  return `${s} 秒`;
}

function isApiDomain(cleanHost, includeSubdomains) {
  return cleanHost === "api.blablalink.com" || (cleanHost === "blablalink.com" && includeSubdomains);
}

async function resolveCurrentCookieStoreId() {
  try {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    const activeTab = tabs && tabs[0];
    if (!activeTab) return undefined;
    const stores = await chrome.cookies.getAllCookieStores();
    const matched = stores.find((s) => Array.isArray(s.tabIds) && s.tabIds.includes(activeTab.id));
    return matched ? matched.id : undefined;
  } catch (_) {
    return undefined;
  }
}

async function readWhitelistedBlablaCookies() {
  const storeId = await resolveCurrentCookieStoreId();
  const query = { domain: "blablalink.com" };
  if (storeId) query.storeId = storeId;
  const rawList = await chrome.cookies.getAll(query);
  const nowSec = Math.floor(Date.now() / 1000);

  // Pick one valid cookie per whitelisted key; prefer api.blablalink.com over .blablalink.com if both exist.
  const picked = new Map();
  for (const c of rawList) {
    if (!c || !WHITELIST_KEYS.has(c.name)) continue;
    if (c.path !== "/") continue;
    const rawDomain = String(c.domain || "").toLowerCase();
    const cleanHost = rawDomain.replace(/^\.+/, "");
    const includeSub = !c.hostOnly || rawDomain.startsWith(".");
    if (!isApiDomain(cleanHost, includeSub)) continue;
    const expiry = c.expirationDate ? Math.floor(c.expirationDate) : 0;
    if (expiry && expiry <= nowSec) continue;
    if (!c.value || /[\x00-\x1f\x7f;]/.test(c.value)) continue;

    const existing = picked.get(c.name);
    const priority = cleanHost === "api.blablalink.com" ? 2 : 1;
    if (!existing || priority > existing.priority || (priority === existing.priority && expiry > existing.expiry)) {
      picked.set(c.name, { cookie: c, cleanHost, includeSub, expiry, priority });
    }
  }

  if (!picked.has("game_openid") || !picked.has("game_token")) {
    return { ready: false, count: picked.size, text: "" };
  }

  const lines = ["# Netscape HTTP Cookie File"];
  for (const key of WHITELIST_KEYS) {
    const entry = picked.get(key);
    if (!entry) continue;
    const { cookie, cleanHost, includeSub, expiry } = entry;
    const prefix = cookie.httpOnly ? "#HttpOnly_" : "";
    const domainField = includeSub ? `.${cleanHost}` : cleanHost;
    const subField = includeSub ? "TRUE" : "FALSE";
    const secureField = cookie.secure ? "TRUE" : "FALSE";
    lines.push(`${prefix}${domainField}\t${subField}\t/\t${secureField}\t${expiry}\t${cookie.name}\t${cookie.value}`);
  }
  return { ready: true, count: picked.size, text: lines.join("\n") + "\n" };
}

async function refreshCookieState() {
  const dot = $("cookie-dot");
  const label = $("cookie-label");
  dot.className = "dot";
  label.textContent = "正在检测 Blablalink 登录态…";
  try {
    const res = await readWhitelistedBlablaCookies();
    state.cookieText = res.text;
    state.cookieCount = res.count;
    if (res.ready) {
      dot.className = "dot ok";
      label.textContent = `已检测到 Blablalink 登录态（${res.count} 项白名单字段）`;
      $("copy-cookie-btn").disabled = false;
    } else {
      dot.className = "dot warn";
      label.textContent = "未检测到 Blablalink 登录态，请先登录官网";
      $("copy-cookie-btn").disabled = true;
    }
  } catch (_) {
    state.cookieText = "";
    state.cookieCount = 0;
    dot.className = "dot warn";
    label.textContent = "读取 Blablalink Cookie 失败，请确认扩展权限";
    $("copy-cookie-btn").disabled = true;
  }
  updateButtonState();
}

async function loadSavedOrigins() {
  try {
    const data = await chrome.storage.local.get(STORAGE_ORIGINS_KEY);
    const list = Array.isArray(data[STORAGE_ORIGINS_KEY]) ? data[STORAGE_ORIGINS_KEY] : [];
    state.savedOrigins = list.filter((x) => typeof x === "string" && /^https?:\/\/[^/\s]+$/i.test(x)).slice(0, MAX_SAVED_ORIGINS);
  } catch (_) {
    state.savedOrigins = [];
  }
  renderSavedOrigins();
}

async function rememberOrigin(origin) {
  if (!origin) return;
  const next = [origin, ...state.savedOrigins.filter((x) => x !== origin)].slice(0, MAX_SAVED_ORIGINS);
  state.savedOrigins = next;
  try {
    await chrome.storage.local.set({ [STORAGE_ORIGINS_KEY]: next });
  } catch (_) {
    // Ignore storage quota errors
  }
  renderSavedOrigins(origin);
}

async function forgetSelectedOrigin() {
  const sel = $("saved-origin");
  const target = sel.value;
  if (!target) return;
  state.savedOrigins = state.savedOrigins.filter((x) => x !== target);
  try {
    await chrome.storage.local.set({ [STORAGE_ORIGINS_KEY]: state.savedOrigins });
  } catch (_) {
    // Ignore
  }
  renderSavedOrigins();
  onInputChanged();
}

function renderSavedOrigins(selected = "") {
  const row = $("origin-row");
  const sel = $("saved-origin");
  sel.innerHTML = "";
  if (!state.savedOrigins.length) {
    row.hidden = true;
    return;
  }
  row.hidden = false;
  for (const origin of state.savedOrigins) {
    const opt = document.createElement("option");
    opt.value = origin;
    opt.textContent = origin;
    sel.appendChild(opt);
  }
  if (selected && state.savedOrigins.includes(selected)) {
    sel.value = selected;
  }
}

function parseTargetInput(rawValue) {
  const text = String(rawValue || "").trim();
  if (!text) return null;

  const urlMatch = text.match(LOGIN_URL_RE);
  if (urlMatch) {
    try {
      const u = new URL(urlMatch[1]);
      if (u.protocol !== "http:" && u.protocol !== "https:") return null;
      return { origin: u.origin, token: urlMatch[2], code: "", kind: "url" };
    } catch (_) {
      return null;
    }
  }

  const compact = text.replace(/\s+/g, "");
  if (PAIR_CODE_RE.test(compact)) {
    const origin = $("saved-origin").value || state.savedOrigins[0] || "";
    const normCode = compact.replace(/-/g, "").toUpperCase();
    return { origin, token: "", code: normCode, kind: "code" };
  }

  if (RAW_TOKEN_RE.test(compact)) {
    const origin = $("saved-origin").value || state.savedOrigins[0] || "";
    return { origin, token: compact, code: "", kind: "token" };
  }

  return null;
}

function hideConfirmCard() {
  state.sessionMeta = null;
  $("confirm-card").hidden = true;
  $("http-warn").hidden = true;
  $("ver-warn").hidden = true;
}

function showConfirmCard(origin, meta) {
  state.sessionMeta = meta;
  $("meta-origin").textContent = origin;
  $("meta-area").textContent = meta.area_label || "未知区服";
  $("meta-type").textContent = meta.relogin ? "重新登录（更新 Cookie）" : "首次绑定账号";
  $("meta-ttl").textContent = formatTtl(meta.ttl_left);

  $("http-warn").hidden = !isInsecureHttp(origin);
  if (meta.min_ext_version && compareSemver(currentExtVersion(), meta.min_ext_version) < 0) {
    $("ver-warn").textContent = `当前扩展版本（v${currentExtVersion()}）低于服务端推荐版本（v${meta.min_ext_version}），建议前往登录页更新扩展包。`;
    $("ver-warn").hidden = false;
  } else {
    $("ver-warn").hidden = true;
  }
  $("confirm-card").hidden = false;
}

function updateButtonState() {
  const btn = $("main-btn");
  if (state.busy) {
    btn.disabled = true;
    return;
  }
  if (state.inspecting) {
    btn.textContent = "正在核对目标会话…";
    btn.disabled = true;
    return;
  }
  if (!state.parsed) {
    btn.textContent = "请先粘贴登录链接或短匹配码";
    btn.disabled = true;
    return;
  }
  if (!state.parsed.origin) {
    btn.textContent = "首次连接请粘贴完整登录链接";
    btn.disabled = true;
    return;
  }
  if (!state.sessionMeta) {
    btn.textContent = "核对目标会话";
    btn.disabled = false;
    return;
  }
  if (state.sessionMeta.status === "logging_in") {
    btn.textContent = "正在核验 Cookie…";
    btn.disabled = true;
    return;
  }
  if (state.sessionMeta.status === "success") {
    btn.textContent = "该链接已完成绑定";
    btn.disabled = true;
    return;
  }
  if (!state.cookieText) {
    btn.textContent = "请先登录 Blablalink 官网";
    btn.disabled = true;
    return;
  }
  btn.textContent = "确认提取 Cookie 并绑定";
  btn.disabled = false;
}

async function postJson(url, body) {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    credentials: "omit",
    cache: "no-store",
  });
  let data = null;
  try {
    data = await resp.json();
  } catch (_) {
    data = null;
  }
  return { status: resp.status, ok: resp.ok, data };
}

async function inspectSession(parsed, { silent = false } = {}) {
  if (!parsed || !parsed.origin) return false;
  const seq = ++state.inspectSeq;
  state.inspecting = true;
  updateButtonState();
  const payload = parsed.token ? { token: parsed.token } : { code: parsed.code };
  if (!silent) setStatus("正在核对目标 Bot 登录会话…", "info");
  try {
    const res = await postJson(`${parsed.origin}/nikke/api/ext/session`, payload);
    if (seq !== state.inspectSeq) return false;
    state.inspecting = false;
    if (!res.data || !res.data.ok) {
      hideConfirmCard();
      const msg = (res.data && res.data.msg) || (res.status === 410 ? "登录会话已失效，请回聊天重新发送 nk登录" : res.status === 429 ? "查询过于频繁，请稍后再试" : `连接目标 Bot 失败（HTTP ${res.status}）`);
      setStatus(msg, "err");
      updateButtonState();
      return false;
    }
    const resolvedToken = res.data.token || parsed.token;
    state.parsed = { ...parsed, token: resolvedToken };
    showConfirmCard(parsed.origin, res.data);
    await rememberOrigin(parsed.origin);
    if (res.data.status === "success") {
      setStatus("该登录会话已完成绑定，无需重复提交。", "ok");
    } else if (res.data.status === "logging_in") {
      state.busy = true;
      updateButtonState();
      pollBindingResult(parsed.origin, resolvedToken);
      return true;
    } else if (res.data.status !== "created" && res.data.status !== "failed") {
      setStatus("该登录会话正在处理中，请稍候查看结果。", "info");
    } else {
      setStatus("", "info");
    }
    updateButtonState();
    return true;
  } catch (_) {
    if (seq !== state.inspectSeq) return false;
    state.inspecting = false;
    hideConfirmCard();
    if (!silent) setStatus("无法连接到目标 Bot，请检查网络、HTTPS 证书或确认是否允许访问该接口。", "err");
    updateButtonState();
    return false;
  }
}

async function pollBindingResult(origin, token) {
  if (state.pollTimer) {
    clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }
  const deadline = Date.now() + 90 * 1000;

  async function step() {
    if (Date.now() > deadline) {
      state.busy = false;
      setStatus("等待校验超时，请回 QQ 群发送 nk我的账号 检查是否已绑定成功。", "err");
      updateButtonState();
      return;
    }
    try {
      const res = await postJson(`${origin}/nikke/api/status`, { token });
      const data = res.data || {};
      if (data.status === "success") {
        state.busy = false;
        if (state.sessionMeta) state.sessionMeta.status = "success";
        const title = data.relogin ? "重新登录成功" : "绑定成功";
        const who = [data.nickname, data.area, data.uid ? `UID ${data.uid}` : ""].filter(Boolean).join(" · ");
        const extra = data.expiry_hint ? `\n${data.expiry_hint}` : "";
        setStatus(`${title}${who ? `：${who}` : ""}${extra}\n可回到 QQ 查看最新信息卡。`, "ok");
        updateButtonState();
        return;
      }
      if (data.status === "failed" || data.status === "expired") {
        state.busy = false;
        if (state.sessionMeta) state.sessionMeta.status = data.status;
        setStatus(data.error || "Cookie 校验失败，请检查官网登录态后重试。", "err");
        updateButtonState();
        return;
      }
      setStatus("Bot 正在向官方核验 Cookie 与角色信息，请稍候…\n（关闭弹窗不影响后台核验）", "info");
      state.pollTimer = setTimeout(step, 1500);
    } catch (_) {
      state.pollTimer = setTimeout(step, 2000);
    }
  }

  await step();
}

async function submitCookieBinding() {
  if (!state.parsed || !state.parsed.origin || !state.sessionMeta) return;
  const fresh = await readWhitelistedBlablaCookies();
  state.cookieText = fresh.text;
  state.cookieCount = fresh.count;
  if (!fresh.ready) {
    await refreshCookieState();
    setStatus("未检测到有效的 Blablalink 登录 Cookie，请先登录官网再重试。", "err");
    return;
  }

  state.busy = true;
  updateButtonState();
  setStatus("正在发送白名单 Cookie 至目标 Bot…", "info");
  try {
    const payload = {
      token: state.parsed.token || undefined,
      code: state.parsed.token ? undefined : state.parsed.code,
      cookie: fresh.text,
    };
    const res = await postJson(`${state.parsed.origin}/nikke/api/ext/cookie`, payload);
    if (!res.data || !res.data.ok) {
      state.busy = false;
      setStatus((res.data && res.data.msg) || `提交失败（HTTP ${res.status}）`, "err");
      updateButtonState();
      return;
    }
    const token = res.data.token || state.parsed.token;
    await rememberOrigin(state.parsed.origin);
    setStatus("已提交至 Bot，正在核验账号与区服…", "info");
    await pollBindingResult(state.parsed.origin, token);
  } catch (_) {
    state.busy = false;
    setStatus("发送 Cookie 失败，请检查与目标 Bot 的网络连接。", "err");
    updateButtonState();
  }
}

async function handleMainButton() {
  if (state.busy || state.inspecting || !state.parsed || !state.parsed.origin) return;

  if (!state.sessionMeta) {
    await inspectSession(state.parsed, { silent: false });
    return;
  }

  await submitCookieBinding();
}

async function onInputChanged({ autoInspect = true } = {}) {
  state.inspectSeq++;
  state.inspecting = false;
  if (state.pollTimer) {
    clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }
  hideConfirmCard();
  setStatus("", "info");
  const raw = $("target-input").value;
  const parsed = parseTargetInput(raw);
  state.parsed = parsed;

  if (!raw.trim()) {
    $("auto-badge").hidden = true;
    $("parse-hint").textContent = "打开 QQ 返回的登录页会自动识别，也可直接粘贴完整链接；记住 Bot 后可仅输入 8 位短匹配码。";
    updateButtonState();
    return;
  }
  if (!parsed) {
    $("parse-hint").textContent = "格式未识别：请粘贴完整的 /nikke/i/... 登录链接，或 8 位短匹配码（如 K7M9-P4X2）。";
    updateButtonState();
    return;
  }
  if (!parsed.origin) {
    $("parse-hint").textContent = "首次连接请先粘贴完整的专属登录链接，扩展记住目标 Bot 服务器后即可使用短匹配码。";
    updateButtonState();
    return;
  }
  $("parse-hint").textContent = `已解析目标：${parsed.origin}`;
  updateButtonState();

  if (autoInspect) {
    await inspectSession(parsed, { silent: false });
  }
}

async function detectOpenLoginTab() {
  try {
    const tabs = await chrome.tabs.query({});
    const matched = tabs.filter((t) => typeof t.url === "string" && LOGIN_URL_RE.test(t.url));
    if (!matched.length) return;
    matched.sort((a, b) => Number(Boolean(b.active)) - Number(Boolean(a.active)) || (b.lastAccessed || 0) - (a.lastAccessed || 0));
    const best = matched[0];
    $("target-input").value = best.url;
    $("auto-badge").hidden = false;
    await onInputChanged({ autoInspect: true });
  } catch (_) {
    // Ignore tab query errors
  }
}

async function copyFallbackCookies() {
  if (!state.cookieText) return;
  try {
    await navigator.clipboard.writeText(state.cookieText);
    setStatus("已复制 Blablalink 白名单 Cookie（Netscape 7 列格式），可直接粘贴到登录页。", "ok");
  } catch (_) {
    setStatus("复制失败，请检查浏览器剪贴板权限。", "err");
  }
}

async function init() {
  $("ext-version").textContent = `v${currentExtVersion()}`;
  $("open-blabla").addEventListener("click", () => chrome.tabs.create({ url: BLABLA_URL }));
  $("recheck-cookie").addEventListener("click", refreshCookieState);
  $("main-btn").addEventListener("click", handleMainButton);
  $("copy-cookie-btn").addEventListener("click", copyFallbackCookies);
  $("forget-origin").addEventListener("click", forgetSelectedOrigin);
  $("saved-origin").addEventListener("change", () => onInputChanged({ autoInspect: true }));
  $("target-input").addEventListener("input", () => {
    $("auto-badge").hidden = true;
    onInputChanged({ autoInspect: true });
  });

  await Promise.all([loadSavedOrigins(), refreshCookieState()]);
  await detectOpenLoginTab();
}

document.addEventListener("DOMContentLoaded", init);
