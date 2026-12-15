from ..nikke_commands import command_prefix
from typing import Dict

from gsuid_core.utils.plugins_config.models import (
    GSC,
    GsBoolConfig,
    GsDivider,
    GsFilesUploadConfig,
    GsIntConfig,
    GsListStrConfig,
    GsStrConfig,
)

from ..nikke_render.fonts import factory_default, font_options
from ..nikke_resource.media import resource_upload_dir

CONFIG_DEFAULT: Dict[str, GSC] = {
    # 查询策略与缓存
    'AliceUID_PanelRiskStrategy': GsStrConfig(
        '游戏查询速度 / 风控策略',
        '高速：1秒，速度最快，报错时建议降至中速或缓速重试；中速：2秒，速度与稳定性较平衡（默认推荐）；缓速：5秒，等待较长。三档均串行，保存后新查询任务生效。适用于游戏查询及收菜复核；个人突袭、签到、兑换和数据库策略独立。旧极速自动转为中速。',
        '中速（推荐）', options=['高速', '中速（推荐）', '缓速'],
    ),
    'AliceUID_UnionCacheSeconds': GsIntConfig(
        "联盟查询缓存秒数", "出刀与会战血量共用同联盟快照并合并在途请求；默认180秒，可设60秒，0表示不缓存。", 180, 3600,
    ),

    # 登录地址与浏览器
    'AliceUID_LoginUrl': GsStrConfig(
        "登录页反代 / 外网地址（优先配置）",
        "填反代/内网穿透地址，例如 https://bot.example.com。"
        "留空则用 core 的 HOST:PORT 拼；局域网/本机可用 http://127.0.0.1:8765",
        "",
        secret=True,
    ),
    'AliceUID_LoginRequireHTTPS': GsBoolConfig(
        "登录页面要求HTTPS", "默认关闭以兼容现有部署；开启后外部登录地址及请求必须为HTTPS。反代需配置证书和Core受信代理，HTTP回源可用；此开关不自动生成证书。", False,
    ),
    'AliceUID_LoginMode': GsStrConfig(
        "登录方式",
        "browser=网页账号密码、Cookie导入（及可选邮箱验证码）；cookie=网页仅开放Cookie导入。私聊导入命令保留，最为推荐Cookie导入。",
        "browser",
        options=["browser", "cookie"],
    ),
    'AliceUID_EnableEmailLogin': GsBoolConfig(
        "启用邮箱验证码登录（实验性）",
        "默认关闭。当前官方邮箱验证码接口调用验证大概率异常、实际基本不可用，开启后网页登录才会显示邮箱验证码入口；日常登录请优先使用导入Cookie或账号密码。",
        False,
    ),
    'AliceUID_CookieHelperDownloadMode': GsStrConfig(
        "浏览器 Cookie 助手下载通道",
        "控制登录页下载浏览器助手的默认渠道：本机穿透优先直接从当前Bot节点下发（约58KB，版本一致、零外部依赖）；CDN镜像优先沿用图库下载节点从GitHub镜像加速拉取。弹窗内始终保留双通道备用。",
        "本机穿透优先（推荐）",
        options=["本机穿透优先（推荐）", "CDN镜像优先"],
    ),
    'AliceUID_CookieHelperStoreUrl': GsStrConfig(
        "浏览器 Cookie 助手商店链接（可选）",
        "留空时默认下载内置离线扩展包；若已上架 Edge / Chrome 扩展商店，填入 https:// 开头的商店链接后，登录页主按钮将优先引导前往商店一键安装。",
        "",
    ),
    'AliceUID_LoginTTL': GsIntConfig(
        "登录链接有效期（秒）",
        "一次性登录链接的过期时间",
        600,
        1800,
    ),
    'AliceUID_LoginQRCode': GsBoolConfig(
        "登录链接转二维码",
        f"开启后，{command_prefix()} 登录 会同时发送二维码图片，方便手机扫码",
        False,
    ),
    'AliceUID_LoginForward': GsBoolConfig(
        "登录链接用转发消息（实验性）",
        "实验性功能，默认开启，首次登录/重新登录共用，二维码独立。NapCat未确认发送时自动回退一次普通消息，并暂停本连接转发60秒。开启后若看不到消息，请关闭此功能回退普通模式。保留已有配置值。",
        True,
    ),
    'AliceUID_BrowserAutoInstall': GsBoolConfig(
        "自动准备浏览器组件",
        "默认开启。复用Core的Playwright，仅在缺少配套Chromium时补装浏览器，与AI开关无关；不更新Python包。",
        True,
    ),
    'AliceUID_BrowserChannel': GsStrConfig(
        "浏览器通道",
        "auto=优先配套Chromium，缺失时自动补装，失败回退已安装的Edge；chromium只使用配套Chromium；msedge只使用Edge",
        "auto",
        options=["auto", "chromium", "msedge"],
    ),
    'AliceUID_Headless': GsBoolConfig(
        "无头浏览器",
        "Docker/服务器保持开启；本机调试可关掉看画面",
        True,
    ),
    'AliceUID_Proxy': GsStrConfig(
        "浏览器代理",
        "覆盖网页登录浏览器及登录后的凭证/区服校验请求，支持 http(s)://[user:pass@]host:port 或无认证 socks5://host:port；留空直连。",
        "",
        secret=True,
    ),
    'AliceUID_MediaProxy': GsStrConfig(
        "媒体代理",
        "拉取公告视频封面时使用，例如 http://127.0.0.1:7890。留空则回退到「浏览器代理」；两者都空表示不提供代理出口。socks5 需另装 httpx[socks]，未装时会在连接阶段失败并自动降级。",
        "",
        secret=True,
    ),
    'AliceUID_MediaProxyMode': GsStrConfig(
        "媒体出口策略",
        "自动：先直连（含系统 HTTP(S)_PROXY 环境变量），失败再走代理；代理优先：先代理，失败再直连；仅代理：只走代理，失败即降级占位条；仅直连：完全不使用代理。",
        "自动",
        options=['自动', '代理优先', '仅代理', '仅直连'],
    ),

    # 账号与访问权限
    'AliceUID_MasterQQ': GsListStrConfig(
        "Bot 主 QQ",
        "填写绑定的主人QQ标记名单；不会提升GsCore服务权限。资源、群名单等维护命令仍须由框架Bot主(pm=0)触发",
        [],
    ),
    'AliceUID_GroupWhitelist': GsListStrConfig("群白名单", "非空时仅允许这些群查询，再排除群黑名单；空表默认全部", []),
    'AliceUID_GroupBlacklist': GsListStrConfig("群黑名单", "禁止这些群查询；同ID不能同时出现在群白名单", []),
    'AliceUID_UserWhitelist': GsListStrConfig("用户白名单", "非空时仅允许这些用户使用全部命令和账号服务；Bot主同样受限", []),
    'AliceUID_UserBlacklist': GsListStrConfig("用户黑名单", "禁止这些用户使用命令和账号服务；同ID不能同时出现在用户白名单", []),

    # 卡片外观
    'AliceUID_CardTheme': GsStrConfig(
        "全局卡片主题", "默认random随机（在亮色、暗色与仿官方之间按下方随机策略选择）；dark暗色、light亮色、official官方战术HUD（已覆盖全套在线卡片）。只在新渲染时生效，已有缓存直接复用，保留已有自定义值", "random", options=["dark", "light", "official", "random"],
    ),
    'AliceUID_ThemeRandomStrategy': GsStrConfig(
        "卡片主题随机策略", "纯随机=在亮色、暗色、仿官方三者间随机；交替=按亮色→暗色→仿官方轮替发送；昼夜=北京时间 06:00~17:59 在亮色与仿官方间随机、18:00~05:59 自动暗色。仅在主题处于随机模式时生效，已固定样式不变。", "纯随机", options=["纯随机", "交替", "昼夜"],
    ),
    'AliceUID_CharacterCardStyle': GsStrConfig(
        "角色练度卡片主题", "默认横版亮色；可选横版亮色、横版暗色、横版官方、纵版亮色、纵版暗色、纵版官方（兼容旧英文配置自动迁移）。", "横版亮色", options=["横版亮色", "横版暗色", "横版官方", "纵版亮色", "纵版暗色", "纵版官方"],
    ),
    'AliceUID_CharacterRandomTheme': GsStrConfig(
        "角色练度卡随机主题", "关闭随机=使用上方固定样式；横版随机=横版三主题随机；纵版随机=纵版三主题随机；全部随机=六种全部随机。默认关闭随机，仅新渲染时选择，缓存命中直接复用。", "关闭随机", options=["关闭随机", "横版随机", "纵版随机", "全部随机"],
    ),
    'AliceUID_WideArtScaleOffset': GsStrConfig(
        "横版角色大立绘缩放微调（%）",
        "以新版默认比例为 0 基准，支持填写 -100 到 +100（可带 %，如 -10、+15、-20%），正数放大、负数缩小；仅影响横版角色练度卡片大立绘，保存后新查询自动生效。",
        "0",
    ),
    'AliceUID_NoticeStyle': GsStrConfig(
        "通知与提示文案风格",
        "控制收菜提醒、社区签到、兑换码回执、群播报及等待提示的说话口吻；登录说明、安全提示、报错与管理命令始终保持清晰说明文。默认爱丽丝风格，保存后立即生效。",
        "爱丽丝风格",
        options=["爱丽丝风格", "默认说明文"],
    ),
    'AliceUID_SoloCardTheme': GsStrConfig(
        "个人突袭推荐卡片主题（独立）", "只影响个人突袭推荐卡片，默认暗色；可选亮色、官方（实质亮色战术HUD）或随机，不跟随其他卡片主题。查询时可用官方/亮色/暗色/随机参数临时指定。", "dark", options=["light","dark","official","random"],
    ),
    'AliceUID_CardLanguage': GsStrConfig(
        "卡片文字语言", "只影响卡片显示；社区数据仍使用繁体中文读取。", "zh-CN", options=["zh-CN", "zh-TW"],
    ),
    'AliceUID_CardFont': GsStrConfig(
        "卡片字体", "优先读取外置 resource/formts 目录，兼容插件内旧版 formts；上传新字体后刷新本页即可选择。字体不可读自动用黑体兜底。", factory_default(), options=font_options(),
    ),
    'AliceUID_GlassStrength': GsIntConfig(
        "背景模糊强度（%）", "控制卡片底层壁纸的高斯模糊强度（0～100%，0=100% 清晰原图），默认 0%；首次升级统一归零以呈现 Liquid 效果，保存后新渲染生效。", 0, 100,
    ),
    'AliceUID_CardBlur': GsIntConfig(
        "卡片模糊强度（%）", "控制玻璃面板内部毛玻璃模糊强度（0～100%，0=清透玻璃），默认 0%；固定布局卡片支持框内局部模糊，流式动态卡片取 max(背景模糊, 卡片模糊)。调高即可切回毛玻璃风格。", 0, 100,
    ),
    'AliceUID_CardTransparency': GsIntConfig(
        "卡片透明度等级（0~100）", "0=完全不透明（纯实心），50=默认 Liquid 基准（亮色均值 64% / 暗色均值 74%），100=完全透明；同步控制全部卡片面板与底部 Powered By 胶囊。", 50, 100,
    ),
    'AliceUID_ResourceCardLayout': GsStrConfig(
        "资源查询卡片布局", "控制 nk资源查询 默认展示样式：紧凑（默认，730px 精简大圆环版）或 详细（全信息网格+进度条）。查询时可用 nk资源查询 紧凑 / nk资源查询 详细 临时指定。", "紧凑", options=["紧凑", "详细"],
    ),
    'AliceUID_LoginTheme': GsStrConfig(
        "登录界面主题", "控制网页登录入口背景与卡片主题：随机（默认，每次随机亮色或暗色）、亮色、暗色。", "随机", options=["随机", "亮色", "暗色"],
    ),
    'AliceUID_PicMirror': GsStrConfig(
        "图库与字体下载节点",
        "用于从 AliceUID_PIC 仓库拉取背景图与字体（若清单中配置了图床链接则优先直连图床，失败后再走镜像与 GitHub 原生兜底）。推荐 gh-proxy.com 或智能测速国内镜像。",
        "gh-proxy.com (推荐)",
        options=[
            "gh-proxy.com (推荐)",
            "智能测速国内镜像 (国内免梯推荐)",
            "hk.gh-proxy.com",
            "gh.dpik.top",
            "edgeone.gh-proxy.com",
            "Github 原生拉取 (海外/代理专用)",
        ],
    ),
    'AliceUID_CustomMediaDivider': GsDivider(
        "自定义背景图与字体上传（落盘至 data/AliceUID/resource，立即生效）",
        "上传的图片将与官方外置图库一同参与随机抽选；上传字体后刷新本页即可在「卡片字体」中选择。",
    ),
    'AliceUID_UploadLandscapeDay': GsFilesUploadConfig(
        "上传横版亮色背景图", "用于 nk信息 / 横版角色练度卡（亮色主题），支持 jpg/jpeg/png/webp。", resource_upload_dir("aliceuid_pic", "landscape", "day"), suffix="png",
    ),
    'AliceUID_UploadLandscapeNight': GsFilesUploadConfig(
        "上传横版暗色背景图", "用于 nk信息 / 横版角色练度卡（暗色主题），支持 jpg/jpeg/png/webp。", resource_upload_dir("aliceuid_pic", "landscape", "night"), suffix="png",
    ),
    'AliceUID_UploadPortraitDay': GsFilesUploadConfig(
        "上传竖版亮色背景图", "用于资源/帮助/出刀/日历/别名/主力/纵版卡片（亮色主题），支持 jpg/jpeg/png/webp。", resource_upload_dir("aliceuid_pic", "portrait", "day"), suffix="png",
    ),
    'AliceUID_UploadPortraitNight': GsFilesUploadConfig(
        "上传竖版暗色背景图", "用于资源/帮助/出刀/日历/别名/主力/纵版卡片（暗色主题），支持 jpg/jpeg/png/webp。", resource_upload_dir("aliceuid_pic", "portrait", "night"), suffix="png",
    ),
    'AliceUID_UploadLoginDay': GsFilesUploadConfig(
        "上传登录界面亮色背景图", "用于登录页面亮色主题随机背景，支持 jpg/jpeg/png/webp。", resource_upload_dir("aliceuid_pic", "wallpaper", "day"), suffix="png",
    ),
    'AliceUID_UploadLoginNight': GsFilesUploadConfig(
        "上传登录界面暗色背景图", "用于登录页面暗色主题随机背景，支持 jpg/jpeg/png/webp。", resource_upload_dir("aliceuid_pic", "wallpaper", "night"), suffix="png",
    ),
    'AliceUID_UploadFonts': GsFilesUploadConfig(
        "上传自定义卡片字体", "上传 .ttf/.otf/.ttc 字体文件至 resource/formts 目录，上传后刷新本页选择。", resource_upload_dir("formts"), suffix="ttf",
    ),
    'AliceUID_UseSpecialArt': GsBoolConfig(
        "启用 SP 特殊角色立绘差分",
        "默认开启；优先使用外置图库或自定义上传的 SP 差分立绘（仅精确匹配角色与原皮/指定皮肤编号，绝不覆盖玩家已穿戴皮肤）。关闭后全部恢复官方原版立绘。",
        True,
    ),
    'AliceUID_UploadSpecialFull': GsFilesUploadConfig(
        "上传 SP 角色大立绘", "上传定制透明全身立绘至 resource/aliceuid_pic/sp/characters/full（命名如 c472_00.png）。", resource_upload_dir("aliceuid_pic", "sp", "characters", "full"), suffix="png",
    ),
    'AliceUID_UploadSpecialPortrait': GsFilesUploadConfig(
        "上传 SP 角色小立绘", "上传定制半身像至 resource/aliceuid_pic/sp/characters/portraits（命名如 c472_00.png）。", resource_upload_dir("aliceuid_pic", "sp", "characters", "portraits"), suffix="png",
    ),
    'AliceUID_RenderDpi': GsIntConfig(
        "渲染分辨率 DPI",
        "96=1x，144=1.5x，192=2x。模板按 1000px 宽设计",
        144,
        288,
    ),
    'AliceUID_ResourceSmartFocus': GsBoolConfig(
        "资源与帮助底图人脸居中",
        f"默认开启；{command_prefix()}资源查询 与 {command_prefix()}帮助 裁切竖版背景时自动识别角色面部并居中展示（未识别到人脸时平滑回退原居中裁切）。关闭后恢复默认居中裁切。",
        True,
    ),

    # 消息转发
    'AliceUID_HelpForward': GsBoolConfig(
        "帮助图片用转发消息（实验性）",
        "实验性功能，默认开启，使用现有适配器的标准转发，无需额外NapCat插件。成品原图先缓存，标题/说明合并，完整单图不分页。NapCat未确认发送时自动回退一次普通消息，并暂停本连接转发60秒。开启后若看不到消息，请关闭此功能回退普通模式。文字版和错误仍普通发送。",
        True,
    ),
    'AliceUID_RosterForward': GsBoolConfig(
        "完整卡片用转发消息（实验性）",
        f"实验性功能，默认开启，{command_prefix()}卡片复用旧标准转发，无需额外NapCat插件。完整JPG从缓存读取并原样发送，首节点展示指挥官与图鉴标题。NapCat未确认发送时自动回退一次普通消息，并暂停本连接转发60秒。开启后若看不到消息，请关闭此功能回退普通模式。进度/错误仍普通发送。",
        True,
    ),
    'AliceUID_UnionForward': GsBoolConfig(
        "出刀图片用转发消息（实验性）",
        "实验性功能，默认开启，使用现有适配器的标准转发，无需额外NapCat插件。出刀成品原图先缓存，完整单图不分页、不缩放。NapCat未确认发送时自动回退一次普通消息，并暂停本连接转发60秒。开启后若看不到消息，请关闭此功能回退普通模式。会战血量等短卡片不变。",
        True,
    ),
    'AliceUID_RaidGuideForward': GsBoolConfig(
        '会战阵容用转发消息',
        '默认开启，依次发送帖子原标题及作者来源、組隊示例下的第一张阵容原图、帖子完整长图。长图JPG质量沿用转发设置，默认95。', True,
    ),
    'AliceUID_GuideForward': GsBoolConfig(
        '攻略查询用转发消息',
        '默认开启，依次发送标题作者来源与实验性说明、完整攻略长图（含镇楼图）、纯文字正文（含【镇楼图】【图1】标注）。关闭或转发不可用时回退普通发送。', True,
    ),
    'AliceUID_CalendarForward': GsBoolConfig(
        '活动日历用转发消息',
        '默认开启，使用标准合并转发发送官网活动日历长图及说明（首节点标题 [AliceUID·活动日历]）；关闭或转发不可用时回退普通发送。', True,
    ),
    'AliceUID_AccountListForward': GsBoolConfig(
        "账号列表用转发消息",
        "默认开启。Bot管理员查看绑定概览与编号列表；群内QQ仅保留前后两位，中间****。转发不可用时分页普通发送，保持同样脱敏。",
        True,
    ),
    'AliceUID_SignNoticeForward': GsBoolConfig(
        "每日签到异常名单用转发消息",
        "默认开启。当每日自动签到出现报错或异常人员时，合并相同报错原因的人员列表并以合并转发消息发送；关闭或转发不可用时回退普通消息。",
        True,
    ),
    'AliceUID_CDKForward': GsBoolConfig(
        "兑换码查询详情用转发消息",
        "默认开启，仅控制详细列表；速查直发。首条说明内容并显示本人指挥官、区服和UID，转发不带@。保留旧版详情开关设置，关闭或不可用时普通发送。",
        True,
    ),
    'AliceUID_CDKResultForward': GsBoolConfig(
        "兑换结果用转发消息",
        "默认关闭，与查询详情独立。结果仅列逐码状态与统计，报酬在查询详情中查看。开启后，超过600字或12行的结果合并转发，简短回执仍直发。首条显示用途、指挥官、区服和UID，不带@；沿用原回执等待与失败回退。",
        False,
    ),
    'AliceUID_ForwardReceiptSeconds': GsIntConfig(
        "转发回执等待秒数",
        "仅AliceUID的NapCat转发等待消息ID回执，默认30秒，可设5～300秒；保存后下一次转发生效。等待不包含图片渲染。超时普通回退一次，暂停本连接转发60秒；迟到成功仍可能重复。",
        30, 300,
    ),
    'AliceUID_ForwardReencode': GsBoolConfig(
        "转发图片转换JPG（可选）", "默认关闭：复用旧标准转发链路，缓存并原样发送完整图片，不分页、不重新编码，无需额外NapCat插件。开启后才对非JPG图片尝试转换，透明图仍保留PNG；不能保证解决上传网络错误。登录二维码和普通发送始终保留原图。", False,
    ),
    'AliceUID_ForwardJpegQuality': GsIntConfig(
        "转发图片JPG编码质量（0–100）", "默认95，整数0～100，仅开启“转发图片转换JPG”后用于新编码图片，下次转发生效。100仍非无损；符合限制的现有JPG直接发送，透明图保留PNG，登录二维码和普通发送保留原图。", 95, 100,
    ),

    # 社区与签到
    'AliceUID_CommunityPaused': GsBoolConfig(
        "暂停所有社区任务",
        f"紧急暂停全部社区请求。账号自动社区始终默认关闭，用户须用 {command_prefix()}自动社区 开启 单独授权",
        False,
    ),
    'AliceUID_CommunitySignTime': GsStrConfig(
        "每日签到时间（北京时间）", "24小时制HH:MM，精确到分钟，例如08:33；保存后更新每日自动任务。社区周期08:00刷新；仅执行已授权账号，手动签到不受定时时刻限制。", "08:33",
    ),
    'AliceUID_CommunityRequestRange': GsStrConfig(
        "社区单次请求随机间隔（秒）", "最小值-最大值，默认5-15，可填2-5或15-15，允许1～3600秒及最多三位小数。全账号串行，保存后重启生效。", "5-15",
    ),
    'AliceUID_CommunityAccountRange': GsStrConfig(
        "社区换账号随机等待（秒）", "最小值-最大值，默认10-120。下一账号首次请求需同时满足请求间隔与上一账号最后响应后的换号等待；取较晚时刻，不叠加。重启生效。", "10-120",
    ),
    'AliceUID_CommunityDailyRequests': GsIntConfig(
        "社区每日请求上限",
        "每账号北京时间08:00开始的周期最多30次（含查询与失败请求），可调低，修改后重启生效",
        30,
        30,
    ),
    'AliceUID_SignGroupNotify': GsBoolConfig(
        "签到群通知：全群批量设置", "改变此项时一次性设置全部群，并作为新群默认值；之后可用群内开启/关闭签到群通知单独覆盖。保存同值不重置单群设置；重复应用同值请用全群签到通知命令。只影响签到群通知。", True,
    ),

    # 兑换码
    'AliceUID_EnableWriteOps': GsBoolConfig(
        "允许本人CDK兑换",
        f"默认关闭；开启后，{command_prefix()}兑换码 对绑定用户自动兑换，带码及单源命令也可兑换。{command_prefix()}查询兑换码 始终只读；8小时汇总仅维护目录。与自动社区授权、签到预算独立。",
        False,
    ),
    'AliceUID_AutoCDKEnabled': GsBoolConfig(
        '自动兑换码系统总开关',
        '默认启用；成员与官方/GameWith新码跨来源去重，库存更新后处理；新绑定仅核对本人，不每分钟扫描。停用不修改个人开关、不补跑停用期间新增的码；仍需开启CDK兑换写操作。', True,
    ),

    # 公开数据库
    'DatabaseWeeklyUpdate': GsBoolConfig(
        "每周自动更新公开数据库", "每周五北京时间02:33增量检查公开角色资料与基础图库；不使用用户Token，关闭后仍可手动更新", True,
    ),
    'DatabaseCalendarUpdate': GsBoolConfig(
        "按招募日历静默更新数据库", "依官网招募起止时间静默更新，先角色列表/映射后图库；每小时补查，24小时仍未取得新角色结束本轮，资料就绪后一小时稳定复查。无需绑定，不发群消息，与周检/手动更新共用任务锁。", True,
    ),
    'DatabaseIncludeSkins': GsBoolConfig(
        "数据库包含公开皮肤变体", "默认纳入公开清单皮肤的SI/MI/full，关闭则只补基础图；资源清单不证明账号拥有，展示按本人接口报告", True,
    ),
    'DatabaseMaxTasks': GsIntConfig(
        "数据库每批图片任务上限", "后台分批执行并持久保存剩余队列，避免一次占用过多资源", 40, 500,
    ),
    'DatabaseMaxDownloadMB': GsIntConfig(
        "数据库每批下载预算MiB", "达到后保存进度并以新批次续传；未完成不会报告全部成功", 128, 1024,
    ),
    'DatabaseMaxDiskMB': GsIntConfig(
        "公共图库存储预算MiB", "不主动删除旧图，空间预算不足时停止并保留队列", 2048, 16384,
    ),
    'DatabaseRequestInterval': GsIntConfig(
        "数据库请求间隔秒", "默认2秒，内部硬下限1.5秒；仅影响公开资料/图库请求", 2, 60,
    ),
    'DatabaseFailureCooldown': GsIntConfig(
        "数据库失败冷却秒", "公开源拒绝/限流或失败后持久冷却，不自动切IP或发送账号凭据", 3600, 86400,
    ),
    'DatabaseMaxRunMinutes': GsIntConfig(
        "数据库单次后台运行分钟上限", "后台连续补全的时间预算，达到后保存剩余任务，可手动继续或等下次周检", 30, 180,
    ),

    # 高级渲染与AI
    'AliceUID_RemoteRenderEnable': GsBoolConfig(
        "外置渲染开关",
        "开启后优先把HTML发到外置服务，失败回退GsCore原生渲染接口",
        False,
    ),
    'AliceUID_RemoteRenderUrl': GsStrConfig(
        "外置渲染地址",
        "外置渲染服务的 API 地址，例如 http://127.0.0.1:3000/render",
        "http://127.0.0.1:3000/render",
        secret=True,
    ),
    'AliceUID_RemoteRenderToken': GsStrConfig(
        "外置渲染 Token",
        "可选。填写后请求头带 Authorization: Bearer <token>",
        "",
        secret=True,
    ),
    'AliceUID_RenderTimeout': GsIntConfig(
        "外置渲染超时（秒）",
        "外置渲染请求超时，超时后回退本地渲染",
        60,
        180,
    ),
    'AliceUID_AIQueryEnabled': GsBoolConfig(
        "允许AI调用只读查询", "默认关闭；开启后须同时启用Core AI并重启完成注册。开放帮助、本人资料、角色练度和角色别名查询；始终遵守Core与AliceUID权限。关闭后立即拒绝AI调用，普通命令不受影响。", False,
    ),
    'AliceUID_SelfCheckMode': GsStrConfig(
        "插件自检输出模式",
        f"{command_prefix()}自检（Bot主专属）的默认输出方式：卡片模式=直接发送Bento自检卡片（不@人）；转发模式=合并转发纯文本+卡片；纯文本模式=仅发送纯文本报告（同1.4.07）。",
        "卡片模式",
        options=["卡片模式", "转发模式", "纯文本模式"],
    ),
    'AliceUID_NewsPushEnabled': GsBoolConfig(
        "开启官方公告自动推送",
        "默认开启；每20分钟轮询 Blablalink NIKKE 官方主页并向已订阅群推送最新公告（冷启动仅建库不刷屏）。",
        True,
    ),
    'AliceUID_NewsPollMinutes': GsIntConfig(
        "官方公告轮询间隔（分钟）",
        "默认20分钟，允许10～120分钟；修改后重启生效。",
        20,
        120,
    ),
    'AliceUID_NewsForward': GsBoolConfig(
        "官方公告优先合并转发",
        "默认开启；优先合并转发标题链接+公告长图+纯文本（不@人），转发失败自动回退标题+长图普通发送。",
        True,
    ),
    'AliceUID_NewsDefaultScope': GsStrConfig(
        "官方公告默认订阅范围",
        f"群内执行 {command_prefix()}订阅公告 未指定分类时默认订阅全部公告或仅核心公告。",
        "全部公告",
        options=["全部公告", "核心公告"],
    ),

    # 兼容保留项（一般无需修改）
    'AliceUID_CacheTTL': GsIntConfig(
        "【旧版兼容】查询缓存（秒）",
        "旧版兼容键，持久面板快照不依此过期，一般无需修改。",
        600,
        3600,
    ),
    'AliceUID_ResourceCacheSeconds': GsIntConfig(
        "【旧版兼容】资源查询刷新间隔（固定300秒）",
        "兼容旧配置键，实际固定300秒，一般无需修改。",
        300,
        300,
    ),
    'AliceUID_DefaultArea': GsIntConfig(
        "【旧版兼容】默认区服",
        f"仅保留兼容旧配置。新登录须用 {command_prefix()}登录日服/国际服/北美服/韩服/东南亚服 选择；不会自动切换区服。",
        81,
        91,
    ),

}
