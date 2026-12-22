"""盲测 30 条：v4 定版之后才写，写完只跑一次，不再据此改提示词或检查规则。"""
from eval.cases import AND, OR, NOT, R, CAL, A, AW, M, E, T, G  # noqa: F401

B, P = "beauty", "apparel"
CASES = []


def add(cid, typ, brand, q, gold=None, expect="rule"):
    CASES.append({"id": cid, "type": typ, "brand": brand, "query": q, "gold": gold, "expect": expect})


add("x01", "单条件", P, "成都的会员", AND(A("city", "in", ["成都"])))
add("x02", "单条件", B, "油皮的顾客", AND(A("skin_type", "in", ["油性"])))
add("x03", "单条件", P, "上个月买过东西的人", AND(E("purchase", CAL("month", -1))))
add("x04", "单条件", B, "近两个月消费不少于800元的会员", AND(M("spend_amount", ">=", 800, R(60))))
add("x05", "单条件", P, "最近10天加购过的人", AND(E("add_cart", R(10))))
add("x06", "多条件组合", B, "广州的女性银卡会员", AND(A("city", "in", ["广州"]), A("gender", "in", ["女"]), A("member_level", "in", ["银卡"])))
add("x07", "多条件组合", P, "40岁以上、今年买过针织的会员", AND(A("age", ">=", 40), E("purchase", CAL("year"), category=["针织"])))
add("x08", "多条件组合", B, "授权了订阅消息、最近两周看过唇釉系列的人", AND(A("mini_sub_auth", "is_true"), E("browse", R(14), series=["唇釉"])))
add("x09", "多条件组合", P, "门店注册、近一年买过3次及以上的会员", AND(A("register_channel", "in", ["门店"]), M("order_count", ">=", 3, R(365))))
add("x10", "多条件组合", B, "南京或苏州、最近一个月领过券的会员", AND(A("city", "in", ["南京", "苏州"]), E("coupon_receive", R(30))))
add("x11", "价值分层", P, "高价值客户里今年还没买过的", AND(T("高价值"), E("purchase", CAL("year"), "not_exists")))
add("x12", "价值分层", B, "近一年消费前5%的会员", AND(M("spend_amount", "top_pct", 5, R(365))))
add("x13", "价值分层", P, "沉睡会员里的企业微信好友", AND(T("沉睡"), A("wecom_friend", "is_true")))
add("x14", "价值分层", B, "新客中的敏感肌", AND(T("新客"), A("skin_type", "in", ["敏感性"])))
add("x15", "价值分层", P, "近半年客单价在600元以上的会员", AND(M("avg_order_value", ">=", 600, R(180))))
add("x16", "行为事件", B, "最近7天看过面霜、也加购过面霜的人", AND(E("browse", R(7), category=["面霜"]), E("add_cart", R(7), category=["面霜"])))
add("x17", "行为事件", P, "上个月领了满300减50还没用的", AND(E("coupon_receive", CAL("month", -1), coupon_id=["C01"], coupon_status="unused")))
add("x18", "行为事件", B, "最近一个月浏览了10次及以上的会员", AND(E("browse", R(30), "count_gte", 10)))
add("x19", "行为事件", P, "本周浏览过户外系列的人", AND(E("browse", CAL("week"), series=["户外"])))
add("x20", "行为事件", B, "最近30天加购过精华但没买精华的人", AND(E("add_cart", R(30), category=["精华"]), E("purchase", R(30), "not_exists", category=["精华"])))
add("x21", "排除和对比", P, "近一年买过东西的会员，排除员工和退订短信的", AND(E("purchase", R(365)), NOT(A("is_employee", "is_true")), NOT(A("sms_unsubscribed", "is_true"))))
add("x22", "排除和对比", B, "去年买过面霜、今年没再买面霜的人", AND(E("purchase", CAL("year", -1), category=["面霜"]), E("purchase", CAL("year"), "not_exists", category=["面霜"])))
add("x23", "排除和对比", P, "银卡会员，最近60天没有浏览的", AND(A("member_level", "in", ["银卡"]), E("browse", R(60), "not_exists")))
add("x24", "排除和对比", B, "不是员工的黑卡会员", AND(NOT(A("is_employee", "is_true")), A("member_level", "in", ["黑卡"])))
add("x25", "排除和对比", P, "今年消费超过3000、但最近90天没买的会员", AND(M("spend_amount", ">", 3000, CAL("year")), E("purchase", R(90), "not_exists")))
add("x26", "边界：口径模糊", P, "核心会员", expect="clarify")
add("x27", "边界：口径模糊", B, "爱买单品的客户", expect="clarify")
add("x28", "边界：字段不存在", P, "开车来门店的会员", expect="clarify")
add("x29", "边界：字段不存在", B, "学生会员", expect="clarify")
add("x30", "边界：时间模糊", P, "早些时候买过裤装的人", expect="clarify")

assert len(CASES) == 30
