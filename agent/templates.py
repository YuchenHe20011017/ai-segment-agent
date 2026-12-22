"""模板分流：能套上模板、而且信息齐全的请求，直接生成规则，不调大模型。

只匹配“整句就是这个意思”的简单说法；多一个条件就交给 Agent，避免套错。
"""
from __future__ import annotations

import re

from .rules import Catalog

NUM = r"(\d+|[一二两三四五六七八九十]+)"
CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
TAIL = r"(的)?(会员|客户|人|顾客|老客|用户)?(们)?$"


def _n(s: str) -> int:
    if s.isdigit():
        return int(s)
    if s.startswith("十"):
        return 10 + CN.get(s[1:], 0)
    if "十" in s:
        a, b = s.split("十")
        return CN[a] * 10 + (CN.get(b, 0) if b else 0)
    return CN[s]


def _days(num: str, unit: str) -> int:
    n = _n(num)
    return n * {"天": 1, "日": 1, "周": 7, "个月": 30, "月": 30, "年": 365}[unit]


UNIT = r"(天|日|周|个月|年)"


def _templates(cat: Catalog):
    cats = "|".join(cat.brand["categories"])
    cities = "|".join(cat.attributes["city"]["values"])
    levels = "|".join(cat.attributes["member_level"]["values"])
    terms = "|".join(cat.brand["terms"])
    return [
        ("T01", "本月生日会员", rf"^(本月|这个月|当月)(过)?生日{TAIL}",
         lambda m: [{"kind": "attribute", "field": "birthday_month", "op": "in", "value": ["current_month"]}]),
        ("T02", "下月生日会员", rf"^(下个?月)(过)?生日{TAIL}",
         lambda m: [{"kind": "attribute", "field": "birthday_month", "op": "in", "value": ["next_month"]}]),
        ("T03", "业务说法", rf"^({terms}){TAIL}",
         lambda m: [{"kind": "term", "term": m.group(1)}]),
        ("T04", "城市会员", rf"^(在)?({cities})(市)?{TAIL}",
         lambda m: [{"kind": "attribute", "field": "city", "op": "in", "value": [m.group(2)]}]),
        ("T05", "等级会员", rf"^({levels})(会员)?{TAIL}",
         lambda m: [{"kind": "attribute", "field": "member_level", "op": "in", "value": [m.group(1)]}]),
        ("T06", "最近N天注册", rf"^(最近|近){NUM}{UNIT}(内)?(新)?注册{TAIL}",
         lambda m: [{"kind": "attribute", "field": "register_date", "op": "within",
                     "window": {"type": "rolling_days", "days": _days(m.group(2), m.group(3))}}]),
        ("T07", "最近N天加购未下单", rf"^(最近|近){NUM}{UNIT}(内)?加购(了|过)?(但是?)?(没有?|未)(下单|买|购买){TAIL}",
         lambda m: [{"kind": "event", "event": "add_cart", "op": "exists", "window": {"type": "rolling_days", "days": _days(m.group(2), m.group(3))}},
                    {"kind": "event", "event": "purchase", "op": "not_exists", "window": {"type": "rolling_days", "days": _days(m.group(2), m.group(3))}}]),
        ("T08", "最近N天买过某品类", rf"^(最近|近){NUM}{UNIT}(内)?(买过|购买过|下单过)({cats}){TAIL}",
         lambda m: [{"kind": "event", "event": "purchase", "op": "exists", "filters": {"category": [m.group(6)]},
                     "window": {"type": "rolling_days", "days": _days(m.group(2), m.group(3))}}]),
        ("T09", "最近N天浏览过某品类", rf"^(最近|近){NUM}{UNIT}(内)?(看过|浏览过)({cats}){TAIL}",
         lambda m: [{"kind": "event", "event": "browse", "op": "exists", "filters": {"category": [m.group(6)]},
                     "window": {"type": "rolling_days", "days": _days(m.group(2), m.group(3))}}]),
        ("T10", "N天没买", rf"^{NUM}{UNIT}(以上|多)?(没有?|未)(买|购买|消费|下单)(过)?{TAIL}",
         lambda m: [{"kind": "metric", "metric": "days_since_last_purchase", "op": ">", "value": _days(m.group(1), m.group(2))}]),
        ("T11", "最近N天买过", rf"^(最近|近){NUM}{UNIT}(内)?(买过|购买过|下单过|有消费){TAIL}",
         lambda m: [{"kind": "event", "event": "purchase", "op": "exists", "window": {"type": "rolling_days", "days": _days(m.group(2), m.group(3))}}]),
        ("T12", "企业微信好友", rf"^(是)?(导购)?企业?微信?好友{TAIL}",
         lambda m: [{"kind": "attribute", "field": "wecom_friend", "op": "is_true"}]),
        ("T13", "上个月领券没用", rf"^上个?月领(了|过)?券(但是?)?(没有?|未)(用|使用|核销){TAIL}",
         lambda m: [{"kind": "event", "event": "coupon_receive", "op": "exists", "filters": {"coupon_status": "unused"},
                     "window": {"type": "calendar", "unit": "month", "offset": -1}}]),
        ("T14", "员工", rf"^(内部)?员工{TAIL}",
         lambda m: [{"kind": "attribute", "field": "is_employee", "op": "is_true"}]),
    ]


def match_template(query: str, cat: Catalog):
    """返回 (模板编号, 模板名, 规则) 或 None。"""
    q = re.sub(r"[\s，。！？、,.!?“”\"']", "", query)
    q = re.sub(r"^(帮我|请|我想|我要)?(圈|找|筛|选)(一下|出)?", "", q)
    for tid, name, pat, build in _templates(cat):
        m = re.match(pat, q)
        if m:
            return tid, name, {"logic": "and", "conditions": build(m)}
    return None


def template_names(cat: Catalog) -> list[tuple[str, str]]:
    return [(t[0], t[1]) for t in _templates(cat)]
