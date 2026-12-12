"""Playwright 登录 blablalink，拿到 Cookie。

实测流程（2026-10-17）：
1. 打开首页 → 点右上角头像 → 弹层默认区服组「日本/韓國/北美/東南亞/全球」。
2. 填 #loginPwdForm_account / #loginPwdForm_password → 点「登入」。
3. 服务端返回 ret=2170 machine check err，弹腾讯拼图（drag_ele_global）。
4. 拖对后 localStorage["logined_account_cache_key"] 出现，解码可得
   openid / token / token_expire_time / channel_info.channelId。
5. 用最小 Cookie 调 CheckLogin，code=0 msg=ok。

滑块优先自动识别；识别失败时通过 on_captcha 回调把图交给网页，由用户拖。
"""
from __future__ import annotations

import asyncio
import base64
import json
import io
import random
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

import httpx

from ..nikke_api.auth import Credentials, build_cookie
from ..nikke_api.client import REGIONS
from .regions import selected_role

try:  # OpenCV 可选；没有就只走人工拖拽
    import cv2
    import numpy as np
except Exception:  # noqa: BLE001
    cv2 = None
    np = None

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0"
)
CHECK_LOGIN = "https://api.blablalink.com/api/user/CheckLogin"
LOGIN_CACHE_KEY = "logined_account_cache_key"


class LoginError(Exception):
    pass


class LoginTimeout(LoginError):
    pass


class LoginCancelled(LoginError):
    pass


@dataclass
class LoginResult:
    cookie: str
    openid: str
    token: str
    channel_id: str
    expire_at: int
    area_id: int
    area_label: str
    nickname: str
    uid: str
    role_name: str = ""


@dataclass
class CaptchaChallenge:
    """给网页人工拖拽或点选用的验证码快照与图形位置。"""

    png: bytes
    width: int = 360
    height: int = 360
    piece: Optional[dict] = None
    hole: Optional[dict] = None
    slider: Optional[dict] = None
    kind: str = "slider"  # slider | click


CaptchaHandler = Callable[[CaptchaChallenge], Awaitable[Optional[object]]]


def _i32(n: int) -> int:
    n &= 0xFFFFFFFF
    return n - 0x100000000 if n >= 0x80000000 else n


def _detect_puzzle(img, slider_cx: float | None = None):
    """返回 (左图形, 右图形, 调试图, 候选列表)。

    slider_cx 是滑块按钮中心 x。拼图块跟着滑块走，所以优先选离滑块最近的
    候选作为拼图块，再在它右侧找缺口；这能排除图片底部的小图标/装饰。
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.dilate(
        cv2.Canny(gray, 50, 150), np.ones((3, 3), np.uint8), iterations=1
    )
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    # 云层可能连上白色边框，再合入一组未模糊、未膨胀的弱边缘。
    raw_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    fine, _ = cv2.findContours(cv2.Canny(raw_gray, 30, 80), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    contours = list(contours) + list(fine)
    # Pale polygon edges on textured backgrounds can be broken into short
    # segments. Close weak edges before looking for the matching pair.
    weak = cv2.morphologyEx(cv2.Canny(raw_gray, 20, 60), cv2.MORPH_CLOSE,
                           np.ones((3, 3), np.uint8))
    weak_contours, _ = cv2.findContours(weak, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    contours += list(weak_contours)
    h, w = gray.shape
    cands = []
    for c in contours:
        area = cv2.contourArea(c)
        if area < 250 or area > 5000:
            continue
        x, y, ww, hh = cv2.boundingRect(c)
        if ww < 28 or hh < 28 or ww > 80 or hh > 80:
            continue
        if not (0.55 <= ww / hh <= 1.8):
            continue
        if y < h * 0.18 or y > h * 0.78:
            continue
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.03 * peri, True)
        if not (3 <= len(approx) <= 8):
            continue
        cands.append(
            {
                "x": x,
                "y": y,
                "w": ww,
                "h": hh,
                "area": area,
                "cx": x + ww / 2,
                "cy": y + hh / 2,
                "vertices": len(approx),
            }
        )

    best = None
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            a, b = cands[i], cands[j]
            a, b = sorted((a, b), key=lambda c: c["cx"])
            if b["cx"] - a["cx"] < max(a["w"], b["w"]) or (slider_cx is not None and abs(a["cx"] - slider_cx) > 35):
                continue
            if abs(a["cy"] - b["cy"]) > 22:
                continue
            cost = abs(a["cy"] - b["cy"]) + 0.25 * (
                abs(a["w"] - b["w"]) + abs(a["h"] - b["h"])
            ) + (2 * abs(a["cx"] - slider_cx) if slider_cx is not None else 0)
            if best is None or cost < best[0]:
                best = (cost, a, b)
    dbg = img.copy()
    for c in cands:
        cv2.rectangle(dbg, (c["x"], c["y"]), (c["x"] + c["w"], c["y"] + c["h"]), (0, 0, 255), 1)
    if best:
        a, b = sorted([best[1], best[2]], key=lambda d: d["cx"])
        return a, b, dbg, cands
    return None, None, dbg, cands


def _detect_slider(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (95, 45, 120), (125, 255, 255))
    h, w = mask.shape
    mask[: int(h * 0.72), :] = 0
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in contours:
        area = cv2.contourArea(c)
        if area < 400:
            continue
        x, y, ww, hh = cv2.boundingRect(c)
        if 25 <= ww <= 90 and 25 <= hh <= 70:
            if best is None or area > best["area"]:
                best = {
                    "cx": x + ww / 2,
                    "cy": y + hh / 2,
                    "area": area,
                    "w": ww,
                    "h": hh,
                }
    return best


def _analyze(img: bytes) -> tuple[CaptchaChallenge, Optional[tuple[float, float, float]]]:
    """返回验证码快照 + 自动拖拽参数 (dx, slider_x, slider_y)。"""
    if cv2 is None:
        from PIL import Image
        try:
            with Image.open(io.BytesIO(img)) as image:
                return CaptchaChallenge(png=img,width=image.width,height=image.height), None
        except OSError:
            return CaptchaChallenge(png=img), None
    arr = np.frombuffer(img, np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        return CaptchaChallenge(png=img), None

    height, width = bgr.shape[:2]
    # Detection thresholds are expressed at the provider's 360 CSS-pixel size.
    # Map results back to the actual screenshot; UI drag distance uses that
    # same coordinate system, never devicePixelRatio.
    scale = 360 / width
    analysis = cv2.resize(bgr, (360, max(1, round(height * scale)))) if width != 360 else bgr
    slider = _detect_slider(analysis)
    left, right, _, _ = _detect_puzzle(analysis, slider["cx"] if slider else None)
    def original(box):
        if box is None:
            return None
        return {key: value / scale if key in ('x', 'y', 'w', 'h', 'cx', 'cy') else value
                for key, value in box.items()}
    left, right, slider = original(left), original(right), original(slider)
    challenge = CaptchaChallenge(
        png=img,
        width=width,
        height=height,
        piece=left,
        hole=right,
        slider=slider,
    )
    if not left or not right or not slider:
        return challenge, None
    return challenge, (right["cx"] - left["cx"], slider["cx"], slider["cy"])


def _slider_from_image(img: bytes) -> Optional[tuple[float, float]]:
    if cv2 is None:
        return None
    arr = np.frombuffer(img, np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        return None
    slider = _detect_slider(bgr)
    if not slider:
        return None
    return slider["cx"], slider["cy"]


async def _human_drag(page, sx: float, sy: float, dx: float):
    await page.mouse.move(sx, sy)
    await asyncio.sleep(0.12)
    await page.mouse.down()
    steps = random.randint(28, 38)
    for i in range(1, steps + 1):
        t = i / steps
        ease = t * t * (3 - 2 * t)
        await page.mouse.move(
            sx + dx * ease + random.uniform(-0.6, 0.6),
            sy + random.uniform(-1.0, 1.0),
        )
        await asyncio.sleep(random.randint(8, 18) / 1000)
    await asyncio.sleep(random.randint(120, 260) / 1000)
    await page.mouse.up()


_CAPTCHA_FRAME_HINTS = ("captcha", "qcloud", "gtimg", "tencentcloudcs", "cloudcachetci")


async def _element_visible_in_dom(el) -> bool:
    try:
        return bool(await el.evaluate("""el => {
            let cur = el;
            for (let i = 0; i < 6 && cur; i++) {
                const st = getComputedStyle(cur);
                if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') <= 0.05) {
                    return false;
                }
                const rect = cur.getBoundingClientRect();
                if (rect.top <= -9000 || rect.left <= -9000) {
                    return false;
                }
                cur = cur.parentElement;
            }
            return true;
        }"""))
    except Exception:
        return True


async def _find_captcha(ctx):
    visible_best = None
    hidden_fallback = None
    for page in ctx.pages:
        for fr in page.frames:
            low_url = (fr.url or "").lower()
            if not any(h in low_url for h in _CAPTCHA_FRAME_HINTS):
                continue
            try:
                el = await fr.frame_element()
                box = await el.bounding_box()
            except Exception:
                continue
            if not box or box["width"] < 200 or box["height"] < 60:
                continue
            in_view = box["x"] >= -50 and box["y"] >= 0 and await _element_visible_in_dom(el)
            area = box["width"] * box["height"]
            if in_view:
                if visible_best is None or area > visible_best[0]:
                    visible_best = (area, page, el, box)
            elif hidden_fallback is None:
                hidden_fallback = (page, el, box)
    if visible_best is not None:
        _, page, el, box = visible_best
        return page, el, box
    if hidden_fallback is not None:
        return hidden_fallback
    return None, None, None


async def _detect_captcha_kind(el) -> tuple[str, str]:
    """Return (kind, frame_id) where kind is 'slider' or 'click'."""
    frame_id = ""
    try:
        frame_id = (await el.get_attribute("id")) or ""
    except Exception:
        pass
    if frame_id == "tcaptcha_iframe_eo":
        return "click", frame_id
    try:
        frame = await el.content_frame()
        if frame is not None:
            is_click = await frame.evaluate("""() => {
                if (document.querySelector('.tc-img-select, .tc-img-select-nine, .tc-icon-float')) {
                    return true;
                }
                const hasSlider = !!document.querySelector('.tc-slider-normal, .tc-drag-thumb, #tcaptcha_drag_thumb, [class*="slideBlock"], [class*="drag"]');
                const hasUncheck = !!document.querySelector('[class*="img-select"], [class*="uncheck"], [class*="click-"]');
                return !hasSlider && hasUncheck;
            }""")
            if is_click:
                return "click", frame_id
    except Exception:
        pass
    return "slider", frame_id


def _captcha_image_ready(png: bytes, *, kind: str = "slider") -> bool:
    """Reject blank/loading views without requiring successful puzzle detection."""
    from PIL import Image, ImageStat
    try:
        with Image.open(io.BytesIO(png)) as source:
            image = source.convert('RGB')
            w, h = image.size
            if w < 200 or h < 60:
                return False
            if kind == "click":
                return max(ImageStat.Stat(image).stddev) > 4
            if h < 150:
                return False
            # A spinner or footer on an otherwise white panel is insufficient.
            image = image.crop((int(w*.08), int(h*.18), int(w*.92), int(h*.70)))
            tw, th = image.width//3, image.height//2
            textured = sum(max(ImageStat.Stat(image.crop((x*tw,y*th,(x+1)*tw,(y+1)*th))).stddev)>12
                           for y in range(2) for x in range(3))
            return textured >= 4
    except (OSError, ValueError):
        return False


async def _ready_captcha_shot(el, *, kind: str = "slider"):
    """Check image decode and visual content; return CSS-pixel screenshot only."""
    try:
        frame = await el.content_frame()
        if frame is None or not await frame.evaluate('''() => {
          const imgs=Array.from(document.images).filter(i=>i.getBoundingClientRect().width>20);
          return imgs.every(i=>i.complete && i.naturalWidth>0);
        }'''):
            return None
        shot = await el.screenshot(scale='css')
        return shot if _captcha_image_ready(shot, kind=kind) else None
    except Exception:
        return None


async def _read_storage(page) -> str:
    try:
        return await page.evaluate(
            f"() => localStorage.getItem('{LOGIN_CACHE_KEY}') || ''"
        )
    except Exception:
        return ""


def decode_storage(raw: str) -> dict:
    return json.loads(base64.b64decode(raw).decode("utf-8"))


async def _validate(cookie: str, *, proxy: str = "") -> bool:
    headers = {
        "cookie": cookie,
        "x-common-params": json.dumps(
            {
                "game_id": "29080",
                "area_id": "japan",
                "source": "pc_web",
                "intl_game_id": "29080",
                "language": "zh-TW",
                "env": "prod",
            },
            separators=(",", ":"),
        ),
        "x-language": "zh-TW",
        "user-agent": DEFAULT_UA,
    }
    try:
        client_kwargs = {"timeout": 20}
        if proxy:
            from ..nikke_proxy.provider import ProxyEndpoint
            client_kwargs["proxy"] = ProxyEndpoint(proxy).httpx_proxy()
        async with httpx.AsyncClient(**client_kwargs) as c:
            r = await c.get(CHECK_LOGIN, headers=headers)
            d = r.json()
            return d.get("code") == 0 and d.get("msg") == "ok"
    except Exception:
        return False


async def _wait_official(ctx, page, deadline, on_captcha, ready):
    solved = False
    auto_fails = 0
    for _ in range(8):
        if time.monotonic() > deadline:
            raise LoginTimeout("登录超时")
        cap_page = None
        el = None
        box = None

        for _ in range(24):
            if time.monotonic() > deadline:
                raise LoginTimeout("登录超时")
            await page.wait_for_timeout(500)
            if await ready():
                solved = True
                break
            cap_page, el, box = await _find_captcha(ctx)
            if box:
                break
        if solved:
            break
        if not box:
            continue

        # iframe 初次出现时 y=-9999，等它进入视口
        if box["y"] < 0:
            await page.wait_for_timeout(1200)
            _, el, box = await _find_captcha(ctx)
            if not box or box["y"] < 0:
                continue

        shot = None
        cap_kind = "slider"
        frame_id = ""
        while time.monotonic() < deadline:
            if await ready():
                return
            cap_page, el, box = await _find_captcha(ctx)
            if box and box['y'] >= 0:
                cap_kind, frame_id = await _detect_captcha_kind(el)
                shot = await _ready_captcha_shot(el, kind=cap_kind)
                if shot:
                    break
            await page.wait_for_timeout(250)
        if shot is None:
            raise LoginTimeout('验证码资源加载超时，请重新登录')
        try:
            from ..nikke_browser.runtime import diagnostic
            diagnostic(
                "账号登录",
                "官方验证",
                f"CAPTCHA_FRAME frame_id={frame_id or 'unknown'} kind={cap_kind} size={int(box['width'])}x{int(box['height'])}",
            )
        except Exception:
            pass

        if cap_kind == "click":
            from PIL import Image
            try:
                with Image.open(io.BytesIO(shot)) as im:
                    w, h = im.size
            except Exception:
                w, h = int(box["width"]), int(box["height"])
            challenge = CaptchaChallenge(png=shot, width=w, height=h, kind="click")
            points = await on_captcha(challenge) if on_captcha is not None else None
            if not isinstance(points, list) or not points:
                try:
                    await cap_page.mouse.click(box["x"] + 18, box["y"] + box["height"] - 25)
                except Exception:
                    pass
                await page.wait_for_timeout(1500)
                continue
            for pt in points[:12]:
                px = max(2.0, min(float(box["width"]) - 2.0, float(pt["x"])))
                py = max(2.0, min(float(box["height"]) - 2.0, float(pt["y"])))
                await cap_page.mouse.click(box["x"] + px, box["y"] + py)
                await asyncio.sleep(0.18)
            await page.wait_for_timeout(2500)
            if await ready():
                solved = True
                break
            await page.wait_for_timeout(1200)
            continue

        challenge, auto = _analyze(shot)
        dx = None
        slider_x = 34.0
        slider_y = box["height"] * 0.815
        if auto and auto_fails < 2:
            dx, sx, sy = auto
            slider_x, slider_y = sx, sy
        elif on_captcha is not None:
            manual = await on_captcha(challenge)
            if manual is not None:
                dx = manual
                if challenge.slider:
                    slider_x = challenge.slider["cx"]
                    slider_y = challenge.slider["cy"]
        if dx is None:
            # 刷新拼图再试
            try:
                await cap_page.mouse.click(box["x"] + 18, box["y"] + box["height"] - 25)
            except Exception:
                pass
            await page.wait_for_timeout(1500)
            continue

        await _human_drag(
            cap_page,
            box["x"] + slider_x,
            box["y"] + slider_y,
            dx,
        )
        await page.wait_for_timeout(2500)
        if await ready():
            solved = True
            break

        auto_fails += 1
        try:
            await cap_page.mouse.click(box["x"] + 18, box["y"] + box["height"] - 25)
        except Exception:
            pass
        await page.wait_for_timeout(1200)

    if not solved:
        raise LoginError("官方验证未完成，请检查输入或重试")


_BLOCKED_LOGIN_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "ytimg.com",
    "googlevideo.com",
    "googletagmanager.com",
    "google-analytics.com",
    "doubleclick.net",
    "facebook.net",
)
_ESSENTIAL_LOGIN_HINTS = (
    "captcha",
    "gtimg",
    "tcaptcha",
    "intlgame",
    "levelinfinite",
    "lipass",
    "qcloud",
    "tencentcloudcs",
    "cloudcachetci",
    "007.qq.com",
    "gjacky",
)


def _should_abort_login_request(url: str, resource_type: str) -> bool:
    low = (url or "").lower()
    if any(dom in low for dom in _BLOCKED_LOGIN_DOMAINS):
        return True
    if any(hint in low for hint in _ESSENTIAL_LOGIN_HINTS):
        return False
    if resource_type in ("media", "font"):
        return True
    if "/standalonesite/ugc/" in low or "/cms/nrft/" in low:
        return True
    return False


class _PasswordResponses:
    """Keep only response status/ret or network failure, never account, password, token or raw body."""

    def __init__(self, page):
        self.page = page
        self.error = ""
        page.on("response", self.observe)
        page.on("requestfailed", self.observe_failed)

    @staticmethod
    def _is_login_api(raw_url: str) -> bool:
        from urllib.parse import urlsplit
        u = urlsplit(raw_url)
        return (
            u.scheme == "https"
            and u.hostname == "li-sg.intlgame.com"
            and u.path.startswith("/account/login")
            and u.path != "/account/loginwithcode"
        )

    async def observe(self, response):
        if not self._is_login_api(response.url):
            return
        try:
            data = await response.json()
            ret = data.get("ret")
            if type(ret) is not int or response.status != 200:
                self.error = "官网登录响应异常，请稍后重试"
            elif ret in (0, 2170):
                return
            elif ret in (2004, 2005, 2011, 2012, 2100, 2101):
                self.error = "账号或密码错误，请检查后重试"
            elif ret in (2015, 2020, 2107):
                self.error = "登录尝试过于频繁或账号受限，请稍后再试"
            else:
                self.error = "官网账号登录失败，请检查输入或稍后重试"
        except Exception:
            self.error = "官网登录响应异常，请稍后重试"

    async def observe_failed(self, request):
        if self._is_login_api(request.url):
            self.error = "官网登录请求连接失败，请检查容器网络或代理设置后重试"

    def check(self):
        if self.error:
            raise LoginError(self.error)

    def close(self):
        try:
            self.page.remove_listener("response", self.observe)
        except Exception:
            pass
        try:
            self.page.remove_listener("requestfailed", self.observe_failed)
        except Exception:
            pass


async def _dismiss_cookie_banner(page) -> None:
    try:
        btn = page.locator("#onetrust-accept-btn-handler")
        if await btn.count() > 0:
            await btn.first.click(timeout=1200)
    except Exception:
        pass


async def _click_header_login_trigger(page) -> None:
    try:
        coords = await page.evaluate("""() => {
            const imgs = [...document.querySelectorAll('header img, nav img, [class*="rounded-full"] img')];
            for (const img of imgs) {
                const r = img.getBoundingClientRect();
                if (r.width >= 24 && r.height >= 24 && r.x >= 900 && r.y >= 0 && r.y <= 140) {
                    return {x: r.x + r.width / 2, y: r.y + r.height / 2};
                }
            }
            return null;
        }""")
        if coords and isinstance(coords, dict):
            await page.mouse.click(float(coords["x"]), float(coords["y"]))
            return
    except Exception:
        pass
    await page.mouse.click(1283, 51)


async def _open_login_modal(page, deadline: float) -> None:
    for attempt in range(3):
        if time.monotonic() > deadline:
            raise LoginTimeout("登录超时")
        try:
            if await page.locator("#loginPwdForm_account").is_visible():
                return
        except Exception:
            pass
        await _dismiss_cookie_banner(page)
        await _click_header_login_trigger(page)
        remaining_ms = max(1500, int((deadline - time.monotonic()) * 1000))
        try:
            await page.wait_for_selector("#loginPwdForm_account", timeout=min(7000, remaining_ms))
            return
        except Exception:
            if attempt == 2:
                raise
            await page.wait_for_timeout(500)


async def login(
    account: str,
    password: str,
    *,
    area_id: int,
    headless: bool = True,
    channel: str = "auto",
    proxy: str = "",
    timeout: int = 180,
    on_captcha: Optional[CaptchaHandler] = None,
    on_code: Optional[Callable[[], Awaitable[str]]] = None,
) -> LoginResult:
    """登录并返回可用凭证。"""
    if on_code is not None:
        from .email_flow import email_login_available, EMAIL_LOGIN_NOTICE
        if not email_login_available():
            raise LoginError(EMAIL_LOGIN_NOTICE)
    if area_id not in REGIONS:
        raise LoginError("请明确选择受支持的区服；港澳台服暂未支持")
    from ..nikke_browser.runtime import diagnostic, manager, playwright

    stage = "浏览器启动"
    stage_at = time.monotonic()

    def enter(next_stage: str) -> None:
        nonlocal stage, stage_at
        now = time.monotonic()
        diagnostic("账号登录", stage, "OK", elapsed_ms=int((now - stage_at) * 1000))
        stage = next_stage
        stage_at = now
        diagnostic("账号登录", next_stage)

    diagnostic("账号登录", stage)
    deadline = time.monotonic() + timeout
    async with playwright(error_type=LoginError, operation="账号登录", stage_getter=lambda: stage) as p:
        browser = await manager.launch(p, channel=channel, headless=headless, proxy=proxy)

        ctx = None
        email_feedback = None
        pwd_feedback = None
        try:
            ctx = await browser.new_context(
                viewport={"width": 1440, "height": 900},
                locale="zh-TW",
                user_agent=DEFAULT_UA,
                timezone_id="Asia/Taipei",
            )
            page = await ctx.new_page()

            async def _filter_route(route):
                if _should_abort_login_request(route.request.url, route.request.resource_type):
                    await route.abort()
                else:
                    await route.fallback()

            route_active = False
            try:
                await page.route("**/*", _filter_route)
                route_active = True
            except Exception:
                route_active = False

            enter("首页加载")
            await page.goto(
                "https://www.blablalink.com/",
                wait_until="domcontentloaded",
                timeout=45000,
            )

            enter("打开登录框")
            try:
                await _open_login_modal(page, deadline)
            except Exception:
                if not route_active:
                    raise
                # Fallback once without route filtering if official page layout changed.
                try:
                    await page.unroute("**/*", _filter_route)
                except Exception:
                    pass
                route_active = False
                await page.goto(
                    "https://www.blablalink.com/",
                    wait_until="domcontentloaded",
                    timeout=45000,
                )
                await _open_login_modal(page, deadline)

            if on_code is not None:
                from .email_flow import send_email_code, submit_email_code
                enter("邮箱验证码流程")
                email_feedback = await send_email_code(page, ctx, account, deadline, on_captcha, _wait_official)
                account = password = ""
                code = await on_code()
                try:
                    if not code:
                        raise LoginCancelled("本次登录已取消")
                    await submit_email_code(page, code)
                finally:
                    code = ""
            else:
                enter("填写凭据")
                await page.fill("#loginPwdForm_account", account)
                await page.fill("#loginPwdForm_password", password)
                pwd_feedback = _PasswordResponses(page)
                enter("提交登录")
                submit_btn = page.locator('#loginPwdForm button[type="submit"]')
                if await submit_btn.count() > 0:
                    await submit_btn.first.click()
                else:
                    await page.get_by_text("登入", exact=True).first.click()
                account = password = ""
                try:
                    await page.fill("#loginPwdForm_password", "", timeout=1500)
                except Exception:
                    pass

            enter("等待验证")
            async def authenticated():
                if email_feedback:
                    email_feedback.check()
                if pwd_feedback:
                    pwd_feedback.check()
                return await _read_storage(page)
            await _wait_official(ctx, page, deadline, on_captcha, authenticated)

            raw = await _read_storage(page)
            data = decode_storage(raw)
            openid = str(data.get("openid") or "")
            token = str(data.get("token") or "")
            channel_id = str((data.get("channel_info") or {}).get("channelId") or "131")
            expire_at = int(data.get("token_expire_time") or 0)
            if not openid or not token:
                raise LoginError("登录成功但未取到 openid/token")

            enter("校验Cookie")
            cookie = build_cookie(openid, token, channel_id)
            valid = await (_validate(cookie, proxy=proxy) if proxy else _validate(cookie))
            if not valid:
                raise LoginError("Cookie 校验失败，请重试")

            enter("读取区服角色")
            cred = Credentials(openid, token, channel_id, expire_at=expire_at)
            try:
                region, role = await (
                    selected_role(cred, area_id, proxy=proxy) if proxy else selected_role(cred, area_id)
                )
            except ValueError as exc:
                raise LoginError(str(exc)) from None

            diagnostic("账号登录", stage, "OK", elapsed_ms=int((time.monotonic() - stage_at) * 1000))
            return LoginResult(
                cookie=cookie,
                openid=openid,
                token=token,
                channel_id=channel_id,
                expire_at=expire_at,
                area_id=region.area_id,
                area_label=region.label,
                nickname=role.get("role_name") or data.get("user_name") or "",
                uid=str(role.get("role_id") or ""),
                role_name=role.get("role_name") or "",
            )
        finally:
            account = password = ""
            if email_feedback:
                email_feedback.close()
            if pwd_feedback:
                pwd_feedback.close()
            try:
                if ctx is not None:
                    await ctx.close()
            finally:
                await browser.close()
