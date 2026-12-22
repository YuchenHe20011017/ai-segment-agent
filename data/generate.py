"""生成两个虚构品牌的测试库（固定随机种子，任何人重跑结果一致）。

用法：python data/generate.py
输出：data/beauty.db、data/apparel.db

数据全部虚构，不对应任何真实品牌或会员。
"""
import random
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
TODAY = date(2026, 12, 15)  # 固定“今天”，保证时间窗可复现

CITIES = ["杭州", "上海", "深圳", "广州", "北京", "成都", "南京", "武汉", "苏州", "宁波"]
LEVELS = ["普通", "银卡", "金卡", "黑卡"]
CHANNELS_REG = ["门店", "小程序", "天猫", "抖音"]

BRANDS = {
    "beauty": {
        "name": "青禾美妆（虚构）",
        "seed": 20261,
        "members": 5000,
        "median_gap": 110,
        "categories": {
            "洁面": ["净澈", "氨基酸"],
            "精华": ["修护", "焕亮"],
            "面霜": ["修护", "保湿"],
            "防晒": ["清透"],
            "彩妆": ["唇釉", "粉底"],
        },
        "price": (89, 499),
        "extra_attr": ("skin_type", ["干性", "油性", "混合性", "敏感性"]),
    },
    "apparel": {
        "name": "行野服饰（虚构）",
        "seed": 20262,
        "members": 4000,
        "median_gap": 150,
        "categories": {
            "外套": ["城市", "户外"],
            "针织": ["基础", "设计师"],
            "裤装": ["通勤", "休闲"],
            "T恤": ["基础"],
            "配饰": ["包袋", "帽子"],
        },
        "price": (99, 1299),
        "extra_attr": ("size_pref", ["S", "M", "L", "XL"]),
    },
}

SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE stores(store_id TEXT PRIMARY KEY, store_name TEXT, city TEXT, region TEXT);
CREATE TABLE members(
  member_id TEXT PRIMARY KEY, gender TEXT, birthday TEXT, city TEXT,
  register_date TEXT, register_channel TEXT, member_level TEXT, points INTEGER,
  home_store_id TEXT, is_employee INTEGER, marketing_consent INTEGER,
  sms_unsubscribed INTEGER, wecom_friend INTEGER, mini_sub_auth INTEGER,
  extra_attr TEXT);
CREATE TABLE products(sku TEXT PRIMARY KEY, product_name TEXT, category TEXT, series TEXT, list_price REAL);
CREATE TABLE orders(
  order_id TEXT PRIMARY KEY, main_order_id TEXT, member_id TEXT, pay_time TEXT,
  status TEXT, sale_type TEXT, channel TEXT, store_id TEXT,
  amount_payable REAL, amount_paid REAL, refund_amount REAL, shipping_fee REAL);
CREATE TABLE order_items(order_id TEXT, sku TEXT, qty INTEGER, price REAL);
CREATE TABLE coupons(coupon_id TEXT PRIMARY KEY, coupon_name TEXT, face_value REAL, applicable_category TEXT);
CREATE TABLE coupon_records(member_id TEXT, coupon_id TEXT, receive_time TEXT, use_time TEXT, expire_time TEXT);
CREATE TABLE events(member_id TEXT, event_type TEXT, event_time TEXT, sku TEXT);
"""


def ts(d: date, rnd: random.Random) -> str:
    return datetime(d.year, d.month, d.day, rnd.randint(9, 22), rnd.randint(0, 59)).strftime("%Y-%m-%d %H:%M")


def build(key: str, cfg: dict) -> None:
    rnd = random.Random(cfg["seed"])
    path = HERE / f"{key}.db"
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO meta VALUES(?,?)", [("brand", cfg["name"]), ("today", TODAY.isoformat())])

    stores = [(f"S{i:03d}", f"{c}{['万象城', '银泰', '来福士'][i % 3]}店", c, "华东" if c in ("杭州", "上海", "南京", "苏州", "宁波") else "其他")
              for i, c in enumerate(CITIES * 2)]
    con.executemany("INSERT INTO stores VALUES(?,?,?,?)", stores)

    products = []
    for cat, series_list in cfg["categories"].items():
        for s in series_list:
            for j in range(3):
                sku = f"{key[0].upper()}{len(products)+1:03d}"
                price = round(rnd.uniform(*cfg["price"]), 0)
                products.append((sku, f"{s}{cat}{j+1}号", cat, s, price))
    con.executemany("INSERT INTO products VALUES(?,?,?,?,?)", products)

    coupons = [("C01", "满300减50", 50, None), ("C02", "满199减20", 20, None)]
    first_cat = list(cfg["categories"])[2]
    coupons.append(("C03", f"{first_cat}专享券", 80, first_cat))
    con.executemany("INSERT INTO coupons VALUES(?,?,?,?)", coupons)

    attr_name, attr_vals = cfg["extra_attr"]
    members, orders, items, events, crecs = [], [], [], [], []
    oid = 100000
    for i in range(cfg["members"]):
        mid = f"M{i+1:05d}"
        life = rnd.choices(["active", "lapsing", "dormant", "new"], [50, 20, 18, 12])[0]
        reg = TODAY - timedelta(days=rnd.randint(20, 75) if life == "new" else rnd.randint(200, 800))
        value = rnd.lognormvariate(0, 0.6)  # 用户价值倾向
        level = LEVELS[0 if value < 1.0 else 1 if value < 1.66 else 2 if value < 2.68 else 3]
        bday = date(rnd.randint(1970, 2004), rnd.randint(1, 12), rnd.randint(1, 28))
        store = rnd.choice(stores)
        members.append((mid, rnd.choice(["女", "女", "女", "男"]) if key == "beauty" else rnd.choice(["女", "男"]),
                        bday.isoformat(), store[2], reg.isoformat(), rnd.choice(CHANNELS_REG), level,
                        int(value * 3000), store[0], 1 if rnd.random() < 0.01 else 0,
                        1 if rnd.random() < 0.92 else 0, 1 if rnd.random() < 0.06 else 0,
                        1 if rnd.random() < 0.45 else 0, 1 if rnd.random() < 0.35 else 0,
                        f'{{"{attr_name}": "{rnd.choice(attr_vals)}"}}'))

        # 购买时间线
        gap_med = cfg["median_gap"]
        last_allowed = {"active": TODAY, "lapsing": TODAY - timedelta(days=int(gap_med * 1.2)),
                        "dormant": TODAY - timedelta(days=int(gap_med * 2.2)), "new": TODAY}[life]
        d = reg + timedelta(days=rnd.randint(0, 30))
        while d <= last_allowed:
            oid += 1
            n_split = 2 if rnd.random() < 0.08 else 1
            base_amt = round(rnd.uniform(*cfg["price"]) * (0.6 + value * 0.5), 0)
            status = "cancelled" if rnd.random() < 0.04 else ("received" if rnd.random() < 0.93 else "paid")
            channel = rnd.choice(["门店", "小程序", "门店"])
            for k in range(n_split):
                o = f"O{oid}" + ("ABC"[k] if n_split > 1 else "")
                amt = round(base_amt / n_split, 0)
                refund = 0.0
                if status != "cancelled" and rnd.random() < 0.06:
                    refund = amt if rnd.random() < 0.5 else round(amt * 0.4, 0)
                ship = 0.0 if channel == "门店" else (10.0 if amt < 199 else 0.0)
                orders.append((o, f"O{oid}", mid, ts(d, rnd), status, "normal", channel,
                               store[0] if channel == "门店" else None, amt + 20, amt, refund, ship))
                p = rnd.choice(products)
                items.append((o, p[0], 1, amt))
            # 换货：一笔负向退回 + 一笔正向新购，挂在同一个主订单下
            if status == "received" and rnd.random() < 0.03:
                p = rnd.choice(products)
                orders.append((f"O{oid}X1", f"O{oid}", mid, ts(d + timedelta(days=5), rnd), "received", "exchange_return", channel, None, -base_amt, -base_amt, 0, 0))
                orders.append((f"O{oid}X2", f"O{oid}", mid, ts(d + timedelta(days=5), rnd), "received", "exchange_new", channel, None, base_amt, base_amt, 0, 0))
                items.append((f"O{oid}X2", p[0], 1, base_amt))
            d += timedelta(days=max(7, int(rnd.expovariate(1 / gap_med))))

        # 行为：活跃的人浏览多；正在流失的人最近浏览变少
        n_browse = {"active": 14, "lapsing": 5, "dormant": 1, "new": 8}[life]
        for _ in range(rnd.randint(0, n_browse)):
            when = TODAY - timedelta(days=rnd.randint(0, 89))
            p = rnd.choice(products)
            events.append((mid, "browse", ts(when, rnd), p[0]))
            if rnd.random() < 0.25:
                events.append((mid, "add_cart", ts(when, rnd), p[0]))

        # 券：11 月给一部分人发券，部分核销
        if rnd.random() < 0.35:
            c = rnd.choice(coupons)
            recv = date(2026, 11, rnd.randint(1, 30))
            used = None
            if rnd.random() < (0.5 if life == "active" else 0.15):
                used = ts(recv + timedelta(days=rnd.randint(1, 12)), rnd)
            crecs.append((mid, c[0], ts(recv, rnd), used, ts(recv + timedelta(days=45), rnd)))
            # 埋一个规律：领了券没用、但最近 7 天又来看过的人
            if used is None and life in ("active", "lapsing") and rnd.random() < 0.5:
                pool = [p for p in products if c[3] is None or p[2] == c[3]]
                p = rnd.choice(pool)
                events.append((mid, "browse", ts(TODAY - timedelta(days=rnd.randint(0, 6)), rnd), p[0]))

    con.executemany("INSERT INTO members VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", members)
    con.executemany("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", orders)
    con.executemany("INSERT INTO order_items VALUES(?,?,?,?)", items)
    con.executemany("INSERT INTO coupon_records VALUES(?,?,?,?,?)", crecs)
    con.executemany("INSERT INTO events VALUES(?,?,?,?)", events)
    for idx in ("orders(member_id)", "orders(pay_time)", "events(member_id)", "events(event_time)", "coupon_records(member_id)"):
        con.execute(f"CREATE INDEX IF NOT EXISTS ix_{abs(hash(idx))} ON {idx}")
    con.commit()
    print(key, "会员", len(members), "订单行", len(orders), "行为", len(events), "领券", len(crecs))
    con.close()


if __name__ == "__main__":
    for k, c in BRANDS.items():
        build(k, c)
