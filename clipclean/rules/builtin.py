from __future__ import annotations

import copy
from typing import Any

BUILTIN_RULES_VERSION = 2

_CLOUD_KEEP = ["pwd", "password", "passcode", "code", "extract"]


def _cloud_rule(
    rule_id: str,
    name: str,
    hosts: list[str],
    example_input: str,
    example_expected: str,
    keep: list[str] | None = None,
    drop: list[str] | None = None,
    notes: str = "",
) -> dict[str, Any]:
    if drop is not None:
        action: dict[str, Any] = {"type": "query", "mode": "drop", "params": drop}
    else:
        action = {"type": "query", "mode": "keep", "params": keep or _CLOUD_KEEP}
    return {
        "id": rule_id,
        "name": name,
        "enabled": True,
        "priority": 150,
        "match": {"hosts": hosts},
        "action": action,
        "examples": [{"input": example_input, "expected": example_expected}],
        "notes": notes,
    }


BUILTIN_RULES: list[dict[str, Any]] = [
    {
        "id": "xiaoheihe-share",
        "name": "小黑盒分享链接转网页帖",
        "enabled": True,
        "priority": 200,
        "match": {
            "hosts": ["api.xiaoheihe.cn"],
            "path_regex": "^/v3/bbs/app/api/web/share/?$",
        },
        "action": {
            "type": "rewrite",
            "template": "https://www.xiaoheihe.cn/app/bbs/link/{query.link_id}",
            "require": ["link_id"],
        },
        "examples": [
            {
                "input": (
                    "https://api.xiaoheihe.cn/v3/bbs/app/api/web/share"
                    "?h_camp=link&h_session_id=27poaqN2y9K7h4tF&h_src=YXBwX3NoYXJl"
                    "&link_id=975873014d5a&new_post_share_style_v2=1"
                ),
                "expected": "https://www.xiaoheihe.cn/app/bbs/link/975873014d5a",
            }
        ],
        "notes": "帖子 ID 在 query.link_id，网页版固定路径 /app/bbs/link/{id}",
    },
    {
        "id": "bilibili-video",
        "name": "B站视频链接只保留功能参数",
        "enabled": True,
        "priority": 175,
        "match": {
            "hosts": ["www.bilibili.com", "bilibili.com", "m.bilibili.com"],
            "path_regex": "^/video/",
        },
        "action": {
            "type": "query",
            "mode": "keep",
            "params": ["p", "t", "start", "cid", "aid", "bvid"],
        },
        "examples": [
            {
                "input": (
                    "https://www.bilibili.com/video/BV1GJ411x7h7/"
                    "?spm_id_from=333.1007.tianma.1-1-1.click&vd_source=abc123"
                ),
                "expected": "https://www.bilibili.com/video/BV1GJ411x7h7/",
            },
            {
                "input": (
                    "https://m.bilibili.com/video/BV1GJ411x7h7?buvid=123&is_story_h5=false"
                    "&mid=abc&p=2&plat_id=114&share_from=ugc&share_medium=android"
                    "&share_plat=android&share_session_id=xyz&share_source=QQ"
                    "&share_tag=s_i&timestamp=1700000000&unique_k=abc&up_id=123"
                ),
                "expected": "https://m.bilibili.com/video/BV1GJ411x7h7?p=2",
            },
        ],
        "notes": "保留分P p、时间点 t/start 与视频标识参数，其余跟踪参数全删",
    },
    {
        "id": "bilibili-bangumi",
        "name": "B站番剧链接只保留功能参数",
        "enabled": True,
        "priority": 175,
        "match": {
            "hosts": ["www.bilibili.com", "bilibili.com", "m.bilibili.com"],
            "path_regex": "^/bangumi/play/",
        },
        "action": {
            "type": "query",
            "mode": "keep",
            "params": ["p", "t", "start", "ep_id", "season_id"],
        },
        "examples": [
            {
                "input": (
                    "https://www.bilibili.com/bangumi/play/ep123456"
                    "?spm_id_from=333.337.search-card.all.click&vd_source=abc123"
                ),
                "expected": "https://www.bilibili.com/bangumi/play/ep123456",
            }
        ],
        "notes": "",
    },
    {
        "id": "bilibili-short",
        "name": "B站短链去跟踪参数",
        "enabled": True,
        "priority": 175,
        "match": {
            "hosts": [
                "b23.tv",
                "bili22.cn",
                "bili23.cn",
                "bili33.cn",
                "bili2233.cn",
            ]
        },
        "action": {"type": "query", "mode": "keep", "params": []},
        "examples": [
            {
                "input": (
                    "https://b23.tv/abc123?share_source=copy_link&share_medium=android"
                    "&bbid=xyz&ts=1700000000"
                ),
                "expected": "https://b23.tv/abc123",
            }
        ],
        "notes": "短链只去 query 跟踪参数，不联网展开真实地址",
    },
    {
        "id": "bilibili-general",
        "name": "B站其他页面去跟踪参数",
        "enabled": True,
        "priority": 160,
        "match": {
            "hosts": [
                "www.bilibili.com",
                "bilibili.com",
                "m.bilibili.com",
                "live.bilibili.com",
                "space.bilibili.com",
                "b23.tv",
            ]
        },
        "action": {
            "type": "query",
            "mode": "drop",
            "params": [
                "spm_id_from",
                "from_spmid",
                "vd_source",
                "share_*",
                "bbid",
                "ts",
                "timestamp",
                "unique_k",
                "trackid",
                "web_location",
                "seid",
                "buvid*",
                "plat_id",
                "is_story_h5",
                "up_id",
                "mid",
                "from",
                "source",
                "broadcast_type",
                "is_room_feed",
                "visit_id",
                "live_from",
                "activityId",
            ],
        },
        "examples": [
            {
                "input": (
                    "https://live.bilibili.com/12345?spm_id_from=333.1007"
                    "&broadcast_type=0&is_room_feed=1&share_source=copy_web"
                ),
                "expected": "https://live.bilibili.com/12345",
            }
        ],
        "notes": "",
    },
    {
        "id": "xiaoheihe-web-link",
        "name": "小黑盒网页版链接去跟踪参数",
        "enabled": True,
        "priority": 180,
        "match": {
            "hosts": ["www.xiaoheihe.cn", "xiaoheihe.cn"],
            "path_regex": "^/app/bbs/link/",
        },
        "action": {
            "type": "query",
            "mode": "drop",
            "params": ["h_*", "new_post_share_style_v2", "utm_*", "spm"],
        },
        "examples": [
            {
                "input": "https://www.xiaoheihe.cn/app/bbs/link/975873014d5a?h_camp=link&h_src=x",
                "expected": "https://www.xiaoheihe.cn/app/bbs/link/975873014d5a",
            }
        ],
        "notes": "",
    },
    _cloud_rule(
        "cloud-baidu",
        "百度网盘保留提取码",
        ["pan.baidu.com", "yun.baidu.com"],
        "https://pan.baidu.com/s/1abcDEF?pwd=x7k2&spm=a.b&from=share",
        "https://pan.baidu.com/s/1abcDEF?pwd=x7k2",
        keep=["pwd", "password", "passcode", "code", "extract", "surl"],
        notes="保留 pwd 等提取码与 /share/init 的 surl 参数",
    ),
    _cloud_rule(
        "cloud-quark",
        "夸克网盘保留提取码",
        ["pan.quark.cn"],
        "https://pan.quark.cn/s/1abcDEF?pwd=1234&entry=share",
        "https://pan.quark.cn/s/1abcDEF?pwd=1234",
    ),
    _cloud_rule(
        "cloud-alipan",
        "阿里云盘去跟踪参数",
        ["alipan.com", "www.alipan.com", "aliyundrive.com", "www.aliyundrive.com"],
        "https://www.alipan.com/s/1abcDEF?utm_source=chatgpt.com&spm=x",
        "https://www.alipan.com/s/1abcDEF",
    ),
    _cloud_rule(
        "cloud-123pan",
        "123云盘保留提取码",
        [
            "123pan.com",
            "www.123pan.com",
            "123684.com",
            "www.123684.com",
            "123865.com",
            "www.123865.com",
            "123912.com",
            "www.123912.com",
        ],
        "https://www.123pan.com/s/abc-123?pwd=abcd&from=share",
        "https://www.123pan.com/s/abc-123?pwd=abcd",
    ),
    _cloud_rule(
        "cloud-xunlei",
        "迅雷网盘保留提取码",
        ["pan.xunlei.com"],
        "https://pan.xunlei.com/s/1abcDEF?pwd=ab12&spm=x",
        "https://pan.xunlei.com/s/1abcDEF?pwd=ab12",
    ),
    _cloud_rule(
        "cloud-189",
        "天翼云盘保留提取码",
        ["cloud.189.cn"],
        "https://cloud.189.cn/t/abc123?code=abcd&from=share",
        "https://cloud.189.cn/t/abc123?code=abcd",
    ),
    _cloud_rule(
        "cloud-139",
        "移动云盘去跟踪参数但保留分享标识",
        ["caiyun.139.com"],
        "https://caiyun.139.com/m/i?2abcXYZ&spm=x&from=share",
        "https://caiyun.139.com/m/i?2abcXYZ",
        drop=["spm", "from", "utm_*", "share_*"],
        notes="移动云盘分享标识在 query 键本身，不能白名单过滤，只删常见跟踪参数",
    ),
    _cloud_rule(
        "cloud-115",
        "115网盘保留提取码",
        ["115.com", "www.115.com", "115cdn.com", "www.115cdn.com"],
        "https://115.com/s/swabc?password=ab12&spm=x",
        "https://115.com/s/swabc?password=ab12",
        keep=["pwd", "password", "passcode", "code", "extract", "public"],
    ),
    _cloud_rule(
        "cloud-uc",
        "UC网盘保留提取码与公开标记",
        ["drive.uc.cn", "fast.uc.cn"],
        "https://drive.uc.cn/s/abc123?public=1&pwd=ab12&spm=x",
        "https://drive.uc.cn/s/abc123?public=1&pwd=ab12",
        keep=["pwd", "password", "passcode", "code", "extract", "public"],
    ),
    _cloud_rule(
        "cloud-lanzou",
        "蓝奏云保留提取码",
        [
            "*.lanzou.com",
            "*.lanzoui.com",
            "*.lanzoux.com",
            "*.lanzouq.com",
            "*.lanzouw.com",
            "*.lanzoup.com",
            "*.lanzouc.com",
            "*.lanzoub.com",
            "*.lanzoue.com",
            "*.lanzouf.com",
            "*.lanzoug.com",
            "*.lanzouh.com",
            "*.lanzoum.com",
            "*.lanzous.com",
            "*.lanzout.com",
            "*.lanzouu.com",
            "*.lanzouv.com",
            "*.lanzouy.com",
            "*.lanzouz.com",
            "*.lanzn.com",
        ],
        "https://wwx.lanzoui.com/iabc123?pwd=1234&spm=x",
        "https://wwx.lanzoui.com/iabc123?pwd=1234",
        keep=["pwd", "password", "passcode", "code", "extract"],
    ),
]


BUILTIN_TRACKING_PARAMS: list[dict[str, str]] = [
    {"pattern": "utm_*", "note": "Google Analytics / AI 搜索来源常见 UTM"},
    {"pattern": "spm", "note": "淘宝/阿里系及其他站点分享跟踪"},
    {"pattern": "spm_id_from", "note": "B站/通用页面来源跟踪"},
    {"pattern": "from_spmid", "note": "B站/通用来源跟踪"},
    {"pattern": "scm", "note": "阿里系来源跟踪"},
    {"pattern": "from", "note": "通用来源跟踪"},
    {"pattern": "share_*", "note": "通用分享来源参数"},
    {"pattern": "h_camp", "note": "小黑盒分享活动参数"},
    {"pattern": "h_session_id", "note": "小黑盒分享会话参数"},
    {"pattern": "h_src", "note": "小黑盒分享来源参数"},
    {"pattern": "vd_source", "note": "哔哩哔哩分享来源"},
    {"pattern": "bbid", "note": "哔哩哔哩分享来源"},
    {"pattern": "ref", "note": "通用来源跟踪"},
    {"pattern": "ref_src", "note": "通用来源跟踪"},
    {"pattern": "ref_url", "note": "通用来源跟踪"},
    {"pattern": "referrer", "note": "通用来源跟踪"},
    {"pattern": "fbclid", "note": "Meta/Facebook 点击跟踪"},
    {"pattern": "gclid", "note": "Google Ads 点击跟踪"},
    {"pattern": "gbraid", "note": "Google Ads 点击跟踪"},
    {"pattern": "wbraid", "note": "Google Ads 点击跟踪"},
    {"pattern": "msclkid", "note": "Microsoft Ads 点击跟踪"},
    {"pattern": "ttclid", "note": "TikTok 点击跟踪"},
    {"pattern": "twclid", "note": "Twitter/X 点击跟踪"},
    {"pattern": "yclid", "note": "Yandex 点击跟踪"},
    {"pattern": "srsltid", "note": "Google 搜索/AI 概览来源跟踪"},
    {"pattern": "igshid", "note": "Instagram 分享跟踪"},
    {"pattern": "li_fat_id", "note": "LinkedIn 跟踪"},
    {"pattern": "mc_cid", "note": "Mailchimp 邮件跟踪"},
    {"pattern": "mc_eid", "note": "Mailchimp 邮件跟踪"},
    {"pattern": "mkt_tok", "note": "Marketo 邮件跟踪"},
    {"pattern": "_hsenc", "note": "HubSpot 跟踪"},
    {"pattern": "_hsmi", "note": "HubSpot 跟踪"},
    {"pattern": "hsa_*", "note": "HubSpot 广告跟踪"},
    {"pattern": "mtm_*", "note": "Matomo 跟踪"},
    {"pattern": "pk_*", "note": "Matomo/Piwik 跟踪"},
    {"pattern": "_gl", "note": "Google Analytics 跨域跟踪"},
    {"pattern": "_openstat", "note": "Yandex 跟踪"},
    {"pattern": "ncid", "note": "通用来源跟踪"},
    {"pattern": "cmpid", "note": "通用来源跟踪"},
    {"pattern": "s_cid", "note": "Adobe Analytics 跟踪"},
    {"pattern": "wickedid", "note": "Wicked Reports 跟踪"},
    {"pattern": "ai_source", "note": "AI 搜索/跳转来源跟踪"},
    {"pattern": "_r", "note": "部分 AI/搜索跳转来源标记"},
    {"pattern": "new_post_share_style_v2", "note": "小黑盒分享样式参数"},
]


def builtin_rules() -> list[dict[str, Any]]:
    return copy.deepcopy(BUILTIN_RULES)


def builtin_params() -> list[dict[str, str]]:
    return copy.deepcopy(BUILTIN_TRACKING_PARAMS)
