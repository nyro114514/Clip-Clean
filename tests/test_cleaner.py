from __future__ import annotations

from clipclean.rules.builtin import BUILTIN_RULES
from clipclean.rules.matcher import clean_text, clean_url_with_trace

XIAOHEIHE_URL = (
    "https://api.xiaoheihe.cn/v3/bbs/app/api/web/share"
    "?h_camp=link&h_session_id=27poaqN2y9K7h4tF&h_src=YXBwX3NoYXJl"
    "&link_id=975873014d5a&new_post_share_style_v2=1"
)
XIAOHEIHE_CLEAN = "https://www.xiaoheihe.cn/app/bbs/link/975873014d5a"


def test_xiaoheihe_rewrite(service):
    ruleset = service.build_ruleset()
    out, changes = clean_text(XIAOHEIHE_URL, ruleset)
    assert out == XIAOHEIHE_CLEAN
    assert len(changes) == 1
    assert changes[0]["rule_id"] == "xiaoheihe-share"


def test_xiaoheihe_missing_link_id_unchanged(service):
    ruleset = service.build_ruleset()
    url = "https://api.xiaoheihe.cn/v3/bbs/app/api/web/share?h_camp=link&h_src=x"
    out, changes = clean_text(url, ruleset)
    assert out == url
    assert changes == []


def test_xiaoheihe_web_link_strips_tracking(service):
    ruleset = service.build_ruleset()
    url = "https://www.xiaoheihe.cn/app/bbs/link/975873014d5a?h_camp=link&h_src=x&foo=1"
    out, _ = clean_text(url, ruleset)
    assert out == "https://www.xiaoheihe.cn/app/bbs/link/975873014d5a?foo=1"


def test_cloud_drive_keeps_pwd_and_drops_tracking(service):
    ruleset = service.build_ruleset()
    cases = [
        (
            "https://pan.baidu.com/s/1abcDEF?pwd=x7k2&spm=a.b&from=share",
            "https://pan.baidu.com/s/1abcDEF?pwd=x7k2",
        ),
        (
            "https://pan.quark.cn/s/abc123?pwd=1234&entry=share",
            "https://pan.quark.cn/s/abc123?pwd=1234",
        ),
        (
            "https://www.123pan.com/s/abc-123?pwd=abcd&from=share",
            "https://www.123pan.com/s/abc-123?pwd=abcd",
        ),
        (
            "https://pan.xunlei.com/s/abc?pwd=ab12&utm_source=chatgpt.com",
            "https://pan.xunlei.com/s/abc?pwd=ab12",
        ),
        (
            "https://cloud.189.cn/t/abc123?code=abcd&from=share",
            "https://cloud.189.cn/t/abc123?code=abcd",
        ),
        (
            "https://115.com/s/swabc?password=ab12&spm=x",
            "https://115.com/s/swabc?password=ab12",
        ),
        (
            "https://drive.uc.cn/s/abc123?public=1&pwd=ab12&spm=x",
            "https://drive.uc.cn/s/abc123?public=1&pwd=ab12",
        ),
        (
            "https://wwx.lanzoui.com/iabc123?pwd=1234&spm=x",
            "https://wwx.lanzoui.com/iabc123?pwd=1234",
        ),
    ]
    for original, expected in cases:
        out, _ = clean_text(original, ruleset)
        assert out == expected, original


def test_cloud_alipan_drops_all_tracking(service):
    ruleset = service.build_ruleset()
    url = "https://www.alipan.com/s/1abcDEF?utm_source=chatgpt.com&spm=x"
    out, _ = clean_text(url, ruleset)
    assert out == "https://www.alipan.com/s/1abcDEF"


def test_share_text_preserves_surrounding_text(service):
    ruleset = service.build_ruleset()
    text = "链接：https://pan.baidu.com/s/1abc?pwd=ab12 提取码：ab12 复制打开"
    out, changes = clean_text(text, ruleset)
    assert out == text
    assert changes == []
    dirty = "链接：https://pan.baidu.com/s/1abc?pwd=ab12&spm=xyz 提取码：ab12 复制打开"
    out2, changes2 = clean_text(dirty, ruleset)
    assert out2 == text
    assert len(changes2) == 1


def test_generic_and_ai_tracking_params(service):
    ruleset = service.build_ruleset()
    url = (
        "https://example.com/a?id=5&utm_source=chatgpt.com&srsltid=abc"
        "&fbclid=y&_r=1&ai_source=perplexity"
    )
    out, _ = clean_text(url, ruleset)
    assert out == "https://example.com/a?id=5"


def test_clean_url_unchanged_and_idempotent(service):
    ruleset = service.build_ruleset()
    clean = "https://example.com/path?id=5"
    assert clean_text(clean, ruleset) == (clean, [])
    once, _ = clean_text(XIAOHEIHE_URL, ruleset)
    twice, changes = clean_text(once, ruleset)
    assert twice == once
    assert changes == []


def test_multiple_urls_in_text(service):
    ruleset = service.build_ruleset()
    text = f"{XIAOHEIHE_URL} 和 https://pan.baidu.com/s/1abc?pwd=ab12&spm=1"
    out, changes = clean_text(text, ruleset)
    assert out == f"{XIAOHEIHE_CLEAN} 和 https://pan.baidu.com/s/1abc?pwd=ab12"
    assert len(changes) == 2


def test_trailing_punctuation_preserved(service):
    ruleset = service.build_ruleset()
    text = f"看这个：{XIAOHEIHE_URL}。"
    out, _ = clean_text(text, ruleset)
    assert out == f"看这个：{XIAOHEIHE_CLEAN}。"


def test_non_text_and_empty(service):
    ruleset = service.build_ruleset()
    assert clean_text("", ruleset) == ("", [])
    assert clean_text("没有链接的一段话", ruleset) == ("没有链接的一段话", [])


def test_cloud_mobile_139_keeps_query_key(service):
    ruleset = service.build_ruleset()
    url = "https://caiyun.139.com/m/i?2abcXYZ&spm=x&from=share"
    out, _ = clean_text(url, ruleset)
    assert out == "https://caiyun.139.com/m/i?2abcXYZ"


def test_bilibili_video_cleaning(service):
    ruleset = service.build_ruleset()
    cases = [
        (
            "https://www.bilibili.com/video/BV1GJ411x7h7/?spm_id_from=333.1007.tianma.1-1-1.click&vd_source=abc123&p=2&t=30",
            "https://www.bilibili.com/video/BV1GJ411x7h7/?p=2&t=30",
        ),
        (
            "https://m.bilibili.com/video/BV1GJ411x7h7?buvid=123&is_story_h5=false&mid=abc&p=1&plat_id=114&share_from=ugc&share_medium=android&share_plat=android&share_session_id=xyz&share_source=QQ&share_tag=s_i&timestamp=1700000000&unique_k=abc&up_id=123",
            "https://m.bilibili.com/video/BV1GJ411x7h7?p=1",
        ),
        (
            "https://b23.tv/abc123?share_source=copy_link&share_medium=android&bbid=xyz&ts=1700000000",
            "https://b23.tv/abc123",
        ),
        (
            "https://www.bilibili.com/bangumi/play/ep123456?spm_id_from=333.337.search-card.all.click&vd_source=abc",
            "https://www.bilibili.com/bangumi/play/ep123456",
        ),
        (
            "https://live.bilibili.com/12345?spm_id_from=333.1007&broadcast_type=0&is_room_feed=1&share_source=copy_web",
            "https://live.bilibili.com/12345",
        ),
        (
            "https://www.bilibili.com/video/BV1GJ411x7h7?t=30",
            "https://www.bilibili.com/video/BV1GJ411x7h7?t=30",
        ),
    ]
    for original, expected in cases:
        out, _ = clean_text(original, ruleset)
        assert out == expected, (original, out)


def test_builtin_rules_all_examples_pass(service):
    result = service.validate_rules(BUILTIN_RULES)
    assert result["ok"], result


def test_trace_reports_removed_params(service):
    ruleset = service.build_ruleset()
    out, trace = clean_url_with_trace(
        "https://pan.baidu.com/s/1abc?pwd=ab12&spm=x&from=y", ruleset
    )
    assert out == "https://pan.baidu.com/s/1abc?pwd=ab12"
    assert trace["rule_id"] == "cloud-baidu"
    assert set(trace["removed_params"]) == {"spm", "from"}
