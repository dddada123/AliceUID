"""Official email UI adapter; selectors inspected on 2026-10-17.

No direct authentication HTTP implementation: the official SDK owns requests.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
from urllib.parse import urlsplit

EMAIL_FORM = "#loginCodeForm"
EMAIL_ACCOUNT = "#loginCodeForm_account"
EMAIL_CODE = '#loginCodeForm input[placeholder="電郵驗證碼"]'
EMAIL_LOGIN_AVAILABLE: bool | None = None
EMAIL_LOGIN_NOTICE = '邮箱验证码登录默认已关闭（当前调用官方验证码大概率异常，基本不可用），请使用导入Cookie或账号密码登录。'


def email_login_available() -> bool:
    """Read GsCore config `AliceUID_EnableEmailLogin` (default False), honoring explicit test override."""
    if EMAIL_LOGIN_AVAILABLE is not None:
        return bool(EMAIL_LOGIN_AVAILABLE)
    try:
        from ..nikke_config.config import AliceUIDConfig
        return bool(AliceUIDConfig.get_config("AliceUID_EnableEmailLogin").data)
    except Exception:
        return False


class EmailCooldown:
    """Process-local limiter; independent user and mailbox buckets survive mode changes."""

    def __init__(self, seconds=60):
        self.seconds = seconds
        self._until = {}

    @staticmethod
    def mailbox_key(email):
        return hashlib.sha256(email.strip().casefold().encode()).hexdigest()

    def confirm(self, user_id, bot_id, digest):
        until = time.time() + self.seconds
        for key in [('user', str(bot_id), str(user_id)), ('email', digest)]:
            self._until[key] = max(self._until.get(key, 0), until)
        return until

    def reserve(self, user_id, bot_id, email):
        now = time.time()
        self._until = {key: value for key, value in self._until.items() if value > now}
        digest = self.mailbox_key(email)
        keys = [('user', str(bot_id), str(user_id)), ('email', digest)]
        retry = max((self._until.get(key, 0) - now for key in keys), default=0)
        if retry > 0:
            return int(retry) + 1
        for key in keys:
            self._until[key] = now + self.seconds
        return 0


def valid_email(value):
    return len(value) <= 64 and bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value))


cooldown = EmailCooldown()


async def open_email_form(page, account):
    await page.get_by_text('電郵登入', exact=True).click()
    await page.wait_for_selector(EMAIL_ACCOUNT, timeout=15000)
    await page.fill(EMAIL_ACCOUNT, account)
    try:
        await page.locator(EMAIL_ACCOUNT).evaluate("el => el.blur()")
    except Exception:
        pass


class EmailResponses:
    """Keep only response status/ret, never account, code, token or raw body."""

    def __init__(self, page):
        self.page = page
        self.sent = False
        self.saw_captcha = False
        self.error = ""
        page.on('response', self.observe)
        try:
            page.on('requestfailed', self.observe_failed)
        except Exception:
            pass

    @staticmethod
    def _match_path(raw_url: str) -> str:
        url = urlsplit(raw_url)
        if url.scheme == 'https' and url.hostname == 'li-sg.intlgame.com' and url.path in ('/account/sendcode', '/account/loginwithcode'):
            return url.path
        return ""

    async def observe(self, response):
        path = self._match_path(response.url)
        if not path:
            return
        try:
            data = await response.json()
            ret = data.get('ret')
            if type(ret) is not int or response.status != 200:
                self.error = "官方响应异常，结果未确认，请手动重试"
            elif path == '/account/sendcode':
                if ret == 0:
                    self.sent = True
                elif ret == 2170:  # Official SDK owns the same-action captcha continuation.
                    self.saw_captcha = True
                    try:
                        from ..nikke_browser.runtime import diagnostic
                        diagnostic("账号登录", "发送验证码", "CAPTCHA_REQUIRED")
                    except Exception:
                        pass
                else:
                    self.error = "邮件发送失败，请检查邮箱或稍后手动重试"
            elif ret != 0:
                self.error = "邮箱验证码无效或已过期，请手动重新发送" if ret in (2114, 2021, 2022) else "邮箱验证码登录失败，请检查输入后手动重试"
        except Exception:
            self.error = "官方响应异常，结果未确认，请手动重试"

    async def observe_failed(self, request):
        path = self._match_path(request.url)
        if path == '/account/sendcode':
            self.error = "发送邮件验证码请求连接失败，请检查容器网络或代理设置后重试"
        elif path == '/account/loginwithcode':
            self.error = "邮箱验证码登录请求连接失败，请检查容器网络或代理设置后重试"

    def check(self):
        if self.error:
            from .browser import LoginError
            raise LoginError(self.error)

    def close(self):
        try:
            self.page.remove_listener('response', self.observe)
        except Exception:
            pass
        try:
            self.page.remove_listener('requestfailed', self.observe_failed)
        except Exception:
            pass


async def send_email_code(page, ctx, account, deadline, on_captcha, wait_official):
    if not email_login_available():
        from .browser import LoginError
        raise LoginError(EMAIL_LOGIN_NOTICE)
    feedback = EmailResponses(page)
    try:
        await open_email_form(page, account)
        account = ''
        # One click per explicit user action; countdown is NOT evidence of success.
        send_btn = page.locator(EMAIL_FORM).get_by_role('button', name='獲取', exact=True)
        await send_btn.wait_for(state='visible', timeout=8000)
        await send_btn.click()
        async def confirmed():
            feedback.check()
            return feedback.sent
        await wait_official(ctx, page, deadline, on_captcha, confirmed)
        return feedback
    except BaseException:
        feedback.close()
        raise


async def submit_email_code(page, code):
    try:
        if not email_login_available():
            from .browser import LoginError
            raise LoginError(EMAIL_LOGIN_NOTICE)
        await page.fill(EMAIL_CODE, code)
        await page.locator(EMAIL_FORM).locator('button[type="submit"]').click()
    finally:
        code = ''
        # Clear the official React input even on rejection. The SDK retains its
        # own request value only until that in-flight request completes.
        try:
            await asyncio.wait_for(page.fill(EMAIL_CODE, ''), timeout=1.5)
        except Exception:
            pass
