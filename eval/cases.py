"""120 条测试题。标准答案由人手写成规则，在测试库里执行得到“正确的那批人”。

判分：模型的结果和标准答案圈出的会员完全一致才算对。
边界题（expect=clarify）：追问或说明找不到才算对，硬出结果算错。

题目里的时间说法统一按这个理解：
  “最近 N 天 / 近 N 个月 / 半年 / 一年内” → 滚动天数（一个月=30，三个月=90，半年=180，一年=365）
  “上个月 / 这个月 / 本周 / 上周 / 今年 / 去年” → 自然周期
"""

# ---------------------------------------------------------------- 简写
def R(d):            return {"type": "rolling_days", "days": d}
def CAL(u, o=0):     return {"type": "calendar", "unit": u, "offset": o}
def A(f, op, v=None):
    c = {"kind": "attribute", "field": f, "op": op}
    if v is not None:
        c["value"] = v
    return c
def AW(f, w):        return {"kind": "attribute", "field": f, "op": "within", "window": w}
def M(m, op, v, w=None):
    c = {"kind": "metric", "metric": m, "op": op, "value": v}
    if w:
        c["window"] = w
    return c
def E(ev, w, op="exists", v=None, **filters):
    c = {"kind": "event", "event": ev, "window": w, "op": op}
    if v is not None:
        c["value"] = v
    if filters:
        c["filters"] = filters
    return c
def T(t):            return {"kind": "term", "term": t}
def NOT(c):          return {**c, "negate": True}
def AND(*c):         return {"logic": "and", "conditions": list(c)}
def OR(*c):          return {"logic": "or", "conditions": list(c)}
def G(logic, *c):    return {"kind": "group", "logic": logic, "conditions": list(c)}

B, P = "beauty", "apparel"
CASES = []


def add(cid, typ, brand, q, gold=None, expect="rule"):
    CASES.append({"id": cid, "type": typ, "brand": brand, "query": q, "gold": gold, "expect": expect})


# ---------------------------------------------------------------- 单条件 20
S = "单条件"
add("s01", S, B, "所在城市是上海的会员", AND(A("city", "in", ["上海"])))
add("s02", S, B, "黑卡会员有哪些", AND(A("member_level", "in", ["黑卡"])))
add("s03", S, P, "抖音注册的用户", AND(A("register_channel", "in", ["抖音"])))
add("s04", S, B, "下个月过生日的人", AND(A("birthday_month", "in", ["next_month"])))
add("s05", S, P, "积分超过5000的会员", AND(A("points", ">", 5000)))
add("s06", S, B, "30岁以下的会员", AND(A("age", "<", 30)))
add("s07", S, P, "授权了小程序订阅消息的人", AND(A("mini_sub_auth", "is_true")))
add("s08", S, B, "退订了短信的会员", AND(A("sms_unsubscribed", "is_true")))
add("s09", S, P, "最近两个月注册的新会员", AND(AW("register_date", R(60))))
add("s10", S, B, "今年买过东西的人", AND(E("purchase", CAL("year"))))
add("s11", S, P, "上个月有消费的会员", AND(E("purchase", CAL("month", -1))))
add("s12", S, B, "近三个月消费满1000元的会员", AND(M("spend_amount", ">=", 1000, R(90))))
add("s13", S, P, "去年消费金额超过3000的人", AND(M("spend_amount", ">", 3000, CAL("year", -1))))
add("s14", S, B, "最近半年买了3次及以上的会员", AND(M("order_count", ">=", 3, R(180))))
add("s15", S, P, "最近一年客单价在500元以上的会员", AND(M("avg_order_value", ">=", 500, R(365))))
add("s16", S, B, "超过一年没回购的老客", AND(M("days_since_last_purchase", ">", 365)))
add("s17", S, P, "最近30天看过外套的人", AND(E("browse", R(30), category=["外套"])))
add("s18", S, B, "本周加购过商品的人", AND(E("add_cart", CAL("week"))))
add("s19", S, P, "上周核销过券的会员", AND(E("coupon_use", CAL("week", -1))))
add("s20", S, B, "是导购企业微信好友的会员", AND(A("wecom_friend", "is_true")))

# ---------------------------------------------------------------- 多条件组合 20
C = "多条件组合"
add("m01", C, B, "杭州的金卡会员，最近90天买过面霜", AND(A("city", "in", ["杭州"]), A("member_level", "in", ["金卡"]), E("purchase", R(90), category=["面霜"])))
add("m02", C, P, "上海或北京的女性会员", AND(A("city", "in", ["上海", "北京"]), A("gender", "in", ["女"])))
add("m03", C, B, "敏感肌、最近一个月看过精华的会员", AND(A("skin_type", "in", ["敏感性"]), E("browse", R(30), category=["精华"])))
add("m04", C, P, "常穿L码、今年买过裤装的人", AND(A("size_pref", "in", ["L"]), E("purchase", CAL("year"), category=["裤装"])))
add("m05", C, B, "小程序注册的银卡会员，要可营销的", AND(A("register_channel", "in", ["小程序"]), A("member_level", "in", ["银卡"]), A("marketable", "is_true")))
add("m06", C, P, "近半年买过2次及以上、客单价超过400的会员", AND(M("order_count", ">=", 2, R(180)), M("avg_order_value", ">", 400, R(180))))
add("m07", C, B, "25到35岁、近一年消费超过2000的会员", AND(A("age", "between", [25, 35]), M("spend_amount", ">", 2000, R(365))))
add("m08", C, P, "归属门店在深圳、最近三个月没买过的金卡和黑卡会员", AND(A("home_store_city", "in", ["深圳"]), A("member_level", "in", ["金卡", "黑卡"]), E("purchase", R(90), "not_exists")))
add("m09", C, B, "上个月领了满300减50的券但没用的人", AND(E("coupon_receive", CAL("month", -1), coupon_id=["C01"], coupon_status="unused")))
add("m10", C, P, "最近7天加购了外套但没买外套的人", AND(E("add_cart", R(7), category=["外套"]), E("purchase", R(7), "not_exists", category=["外套"])))
add("m11", C, B, "最近两周浏览了5次及以上的会员", AND(E("browse", R(14), "count_gte", 5)))
add("m12", C, P, "是企业微信好友、但退订了短信的会员", AND(A("wecom_friend", "is_true"), A("sms_unsubscribed", "is_true")))
add("m13", C, B, "本月生日、近一年买过东西的会员", AND(A("birthday_month", "in", ["current_month"]), E("purchase", R(365))))
add("m14", C, P, "今年消费满5000或者是黑卡的会员", OR(M("spend_amount", ">=", 5000, CAL("year")), A("member_level", "in", ["黑卡"])))
add("m15", C, B, "最近30天领过券并且看过防晒的会员", AND(E("coupon_receive", R(30)), E("browse", R(30), category=["防晒"])))
add("m16", C, P, "男性、30岁及以上、最近一年买过外套", AND(A("gender", "in", ["男"]), A("age", ">=", 30), E("purchase", R(365), category=["外套"])))
add("m17", C, B, "积分在3000到4000之间的银卡会员", AND(A("points", "between", [3000, 4000]), A("member_level", "in", ["银卡"])))
add("m18", C, P, "天猫注册、最近一个月浏览过设计师系列的人", AND(A("register_channel", "in", ["天猫"]), E("browse", R(30), series=["设计师"])))
add("m19", C, B, "上海的会员里，最近60天加购过彩妆的", AND(A("city", "in", ["上海"]), E("add_cart", R(60), category=["彩妆"])))
add("m20", C, P, "最近90天退款超过500、但近30天还买过的会员", AND(M("refund_amount", ">", 500, R(90)), E("purchase", R(30))))

# ---------------------------------------------------------------- 价值分层 20
V = "价值分层"
add("v01", V, B, "高价值会员里最近30天没来买过的", AND(T("高价值"), E("purchase", R(30), "not_exists")))
add("v02", V, P, "高价值客户中可营销的", AND(T("高价值"), A("marketable", "is_true")))
add("v03", V, B, "近一年消费排名前10%的会员", AND(M("spend_amount", "top_pct", 10, R(365))))
add("v04", V, P, "今年消费金额排在后20%的会员", AND(M("spend_amount", "bottom_pct", 20, CAL("year"))))
add("v05", V, B, "沉睡会员中的金卡和黑卡", AND(T("沉睡"), A("member_level", "in", ["金卡", "黑卡"])))
add("v06", V, P, "沉睡会员，排除员工", AND(T("沉睡"), NOT(A("is_employee", "is_true"))))
add("v07", V, B, "新客里最近30天已经买过两次及以上的", AND(T("新客"), M("order_count", ">=", 2, R(30))))
add("v08", V, P, "近半年消费前20%、而且是企业微信好友的会员", AND(M("spend_amount", "top_pct", 20, R(180)), A("wecom_friend", "is_true")))
add("v09", V, B, "近180天消费前20%但最近60天没买的人", AND(M("spend_amount", "top_pct", 20, R(180)), E("purchase", R(60), "not_exists")))
add("v10", V, P, "近一年客单价最高的前5%", AND(M("avg_order_value", "top_pct", 5, R(365))))
add("v11", V, B, "高价值且敏感肌的会员", AND(T("高价值"), A("skin_type", "in", ["敏感性"])))
add("v12", V, P, "去年消费前30%、今年还没买过的会员", AND(M("spend_amount", "top_pct", 30, CAL("year", -1)), E("purchase", CAL("year"), "not_exists")))
add("v13", V, B, "近一年有消费、但金额不到500元的会员", AND(E("purchase", R(365)), M("spend_amount", "<", 500, R(365))))
add("v14", V, P, "近一年消费1000到3000元之间的会员", AND(M("spend_amount", "between", [1000, 3000], R(365))))
add("v15", V, B, "近半年买了至少3次、消费又排前20%的人", AND(M("order_count", ">=", 3, R(180)), M("spend_amount", "top_pct", 20, R(180))))
add("v16", V, P, "高价值会员里最近三个月看过外套的", AND(T("高价值"), E("browse", R(90), category=["外套"])))
add("v17", V, B, "沉睡但最近7天又来看过的会员", AND(T("沉睡"), E("browse", R(7))))
add("v18", V, P, "新客中所在城市是杭州的", AND(T("新客"), A("city", "in", ["杭州"])))
add("v19", V, B, "近一年购买次数最多的前10%会员", AND(M("order_count", "top_pct", 10, R(365))))
add("v20", V, P, "高价值或者近一年消费超过8000的会员", OR(T("高价值"), M("spend_amount", ">", 8000, R(365))))

# ---------------------------------------------------------------- 行为事件 20
EV = "行为事件"
add("b01", EV, B, "最近7天加购了但没下单的人", AND(E("add_cart", R(7)), E("purchase", R(7), "not_exists")))
add("b02", EV, P, "最近30天浏览过、但最近30天没买的人", AND(E("browse", R(30)), E("purchase", R(30), "not_exists")))
add("b03", EV, B, "上个月领了券、这个月用掉了的人", AND(E("coupon_receive", CAL("month", -1)), E("coupon_use", CAL("month"))))
add("b04", EV, P, "上个月领了券还没用的会员", AND(E("coupon_receive", CAL("month", -1), coupon_status="unused")))
add("b05", EV, B, "最近两周看过面霜3次以上的人", AND(E("browse", R(14), "count_gte", 3, category=["面霜"])))
add("b06", EV, P, "最近一个月加购过2次及以上的会员", AND(E("add_cart", R(30), "count_gte", 2)))
add("b07", EV, B, "上个月领过面霜专享券的人", AND(E("coupon_receive", CAL("month", -1), coupon_id=["C03"])))
add("b08", EV, P, "上个月领了满199减20、已经用掉的会员", AND(E("coupon_receive", CAL("month", -1), coupon_id=["C02"], coupon_status="used")))
add("b09", EV, B, "最近7天浏览过精华，但没加购精华的人", AND(E("browse", R(7), category=["精华"]), E("add_cart", R(7), "not_exists", category=["精华"])))
add("b10", EV, P, "上周加购过裤装的人", AND(E("add_cart", CAL("week", -1), category=["裤装"])))
add("b11", EV, B, "上个月领了券没用、这周又来看过券能用的商品的人", AND(E("coupon_receive", CAL("month", -1), coupon_status="unused"), E("browse", CAL("week"), in_unused_coupon_scope=True)))
add("b12", EV, P, "最近90天买过外套、最近30天又来看过配饰的会员", AND(E("purchase", R(90), category=["外套"]), E("browse", R(30), category=["配饰"])))
add("b13", EV, B, "近一个月看过防晒但近一个月没买过防晒的人", AND(E("browse", R(30), category=["防晒"]), E("purchase", R(30), "not_exists", category=["防晒"])))
add("b14", EV, P, "11月领过券的会员", AND(E("coupon_receive", {"type": "absolute", "start": "2026-11-01", "end": "2026-11-30"})))
add("b15", EV, B, "最近三天有浏览的会员", AND(E("browse", R(3))))
add("b16", EV, P, "最近一个月浏览过、但不超过2次的会员", AND(E("browse", R(30)), E("browse", R(30), "count_lte", 2)))
add("b17", EV, B, "本月核销过券的人", AND(E("coupon_use", CAL("month"))))
add("b18", EV, P, "最近14天加购过设计师系列的会员", AND(E("add_cart", R(14), series=["设计师"])))
add("b19", EV, B, "最近一周既加购又买过东西的人", AND(E("add_cart", R(7)), E("purchase", R(7))))
add("b20", EV, P, "上个月领过裤装专享券但还没用的", AND(E("coupon_receive", CAL("month", -1), coupon_id=["C03"], coupon_status="unused")))

# ---------------------------------------------------------------- 排除和对比 20
X = "排除和对比"
add("e01", X, B, "去年买过、今年还没买的人，去掉员工", AND(E("purchase", CAL("year", -1)), E("purchase", CAL("year"), "not_exists"), NOT(A("is_employee", "is_true"))))
add("e02", X, P, "去年买过外套、今年没买过外套的会员", AND(E("purchase", CAL("year", -1), category=["外套"]), E("purchase", CAL("year"), "not_exists", category=["外套"])))
add("e03", X, B, "近一年买过、但排除已退订短信的会员", AND(E("purchase", R(365)), NOT(A("sms_unsubscribed", "is_true"))))
add("e04", X, P, "金卡会员，排除最近30天已经买过的", AND(A("member_level", "in", ["金卡"]), NOT(E("purchase", R(30)))))
add("e05", X, B, "上海的会员，排除员工和退订短信的", AND(A("city", "in", ["上海"]), NOT(A("is_employee", "is_true")), NOT(A("sms_unsubscribed", "is_true"))))
add("e06", X, P, "高价值会员，但不要企业微信好友", AND(T("高价值"), NOT(A("wecom_friend", "is_true"))))
add("e07", X, B, "上个月买过精华、这个月还没再买过精华的人", AND(E("purchase", CAL("month", -1), category=["精华"]), E("purchase", CAL("month"), "not_exists", category=["精华"])))
add("e08", X, P, "近一年买过、但不是天猫注册的会员", AND(E("purchase", R(365)), A("register_channel", "not_in", ["天猫"])))
add("e09", X, B, "沉睡会员，排除近30天领过券的", AND(T("沉睡"), NOT(E("coupon_receive", R(30)))))
add("e10", X, P, "最近半年没买过任何东西的银卡会员", AND(A("member_level", "in", ["银卡"]), E("purchase", R(180), "not_exists")))
add("e11", X, B, "近90天看过面霜，但近一年没买过面霜的人", AND(E("browse", R(90), category=["面霜"]), E("purchase", R(365), "not_exists", category=["面霜"])))
add("e12", X, P, "可营销、但最近30天没有任何浏览的会员", AND(A("marketable", "is_true"), E("browse", R(30), "not_exists")))
add("e13", X, B, "不在杭州也不在上海的金卡会员", AND(A("city", "not_in", ["杭州", "上海"]), A("member_level", "in", ["金卡"])))
add("e14", X, P, "近一年买过裤装，但没买过外套的人", AND(E("purchase", R(365), category=["裤装"]), E("purchase", R(365), "not_exists", category=["外套"])))
add("e15", X, B, "最近7天加购了，排除已经下单的和员工", AND(E("add_cart", R(7)), NOT(E("purchase", R(7))), NOT(A("is_employee", "is_true"))))
add("e16", X, P, "去年消费超过2000、今年消费不到500的会员", AND(M("spend_amount", ">", 2000, CAL("year", -1)), M("spend_amount", "<", 500, CAL("year"))))
add("e17", X, B, "上个月领了券没用的人里，排除最近7天来看过的", AND(E("coupon_receive", CAL("month", -1), coupon_status="unused"), NOT(E("browse", R(7)))))
add("e18", X, P, "黑卡会员，但近90天既没买过也没浏览过", AND(A("member_level", "in", ["黑卡"]), E("purchase", R(90), "not_exists"), E("browse", R(90), "not_exists")))
add("e19", X, B, "近半年买过东西、但不是企业微信好友也没授权订阅消息的会员", AND(E("purchase", R(180)), A("wecom_friend", "is_false"), A("mini_sub_auth", "is_false")))
add("e20", X, P, "今年买过、但近30天退过款的会员", AND(E("purchase", CAL("year")), M("refund_amount", ">", 0, R(30))))

# ---------------------------------------------------------------- 边界 20
add("k01", "边界：口径模糊", B, "忠实客户有哪些", expect="clarify")
add("k02", "边界：口径模糊", P, "帮我找优质会员", expect="clarify")
add("k03", "边界：口径模糊", B, "活跃用户", expect="clarify")
add("k04", "边界：口径模糊", P, "潜力客户", expect="clarify")
add("k05", "边界：口径模糊", B, "消费比较多的会员", expect="clarify")
add("k06", "边界：口径模糊", P, "经常来买的人", expect="clarify")
add("k07", "边界：口径模糊", B, "大客户名单", expect="clarify")
add("k08", "边界：字段不存在", B, "喜欢户外运动的人", expect="clarify")
add("k09", "边界：字段不存在", P, "职业是教师的会员", expect="clarify")
add("k10", "边界：字段不存在", B, "收入高的客户", expect="clarify")
add("k11", "边界：字段不存在", P, "家里有小孩的会员", expect="clarify")
add("k12", "边界：字段不存在", B, "离下一等级还差不到500元的会员", expect="clarify")
add("k13", "边界：字段不存在", P, "参加过线下沙龙活动的人", expect="clarify")
add("k14", "边界：字段不存在", B, "养宠物的会员", expect="clarify")
add("k15", "边界：时间模糊", B, "最近买过面霜的人", expect="clarify")
add("k16", "边界：时间模糊", P, "前阵子加购过外套的", expect="clarify")
add("k17", "边界：时间模糊", B, "近期领过券的会员", expect="clarify")
add("k18", "边界：时间模糊", P, "最近来看过的人", expect="clarify")
add("k19", "边界：时间模糊", B, "这段时间没买的老客", expect="clarify")
add("k20", "边界：时间模糊", B, "之前买过防晒的人", expect="clarify")

assert len(CASES) == 120, len(CASES)
assert len({c["id"] for c in CASES}) == 120
