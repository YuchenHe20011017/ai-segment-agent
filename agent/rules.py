"""人群规则：格式、检查、转 SQL、生成依据。

模型只输出下面这种 JSON 规则，不写 SQL。SQL 由本文件按品牌口径生成，
所以口径只有一份，模型无法“算错”金额或订单数。

规则格式
--------
{"logic": "and" | "or", "conditions": [条件 | 条件组]}      # 最多两层

条件：
  {"kind": "attribute", "field": "city", "op": "in", "value": ["杭州"]}
  {"kind": "metric", "metric": "spend_amount", "window": W, "op": ">=", "value": 1000}
  {"kind": "metric", "metric": "spend_amount", "window": W, "op": "top_pct", "value": 20}
  {"kind": "event", "event": "browse", "window": W, "op": "exists", "filters": {"category": ["面霜"]}}
  {"kind": "term", "term": "高价值"}                           # 品牌业务说法，按品牌定义展开
  任何条件可加 "negate": true 表示排除。
条件组：{"kind": "group", "logic": "and" | "or", "conditions": [...]}

时间窗 W：
  {"type": "rolling_days", "days": 30}                 # 今天往前 30 天
  {"type": "calendar", "unit": "month", "offset": -1}  # 上个自然月；unit 可为 week / month / year
  {"type": "absolute", "start": "2026-11-01", "end": "2026-11-30"}
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

ATTR_OPS = {
    "enum": {"in", "not_in", "=", "!="},
    "number": {"=", "!=", ">", ">=", "<", "<=", "between"},
    "date": {"within", "before", "after", "between"},
    "bool": {"is_true", "is_false"},
    "month": {"in"},
}
METRIC_OPS = {"=", "!=", ">", ">=", "<", "<=", "between", "top_pct", "bottom_pct"}
EVENT_OPS = {"exists", "not_exists", "count_gte", "count_lte"}


# ---------------------------------------------------------------- 品牌目录
@dataclass
class Catalog:
    key: str
    brand: dict
    dictionary: dict
    today: date = field(default=date(2026, 12, 15))

    @property
    def attributes(self) -> dict:
        return {**self.dictionary["attributes"], **self.brand.get("extra_attributes", {})}

    @property
    def metrics(self) -> dict:
        return self.dictionary["metrics"]

    @property
    def events(self) -> dict:
        return self.dictionary["events"]

    @property
    def db_path(self) -> Path:
        return DATA / self.brand["db"]

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def describe(self) -> str:
        """给模型看的字段说明（不含任何会员数据）。"""
        lines = [f"品牌：{self.brand['brand']}（口径版本 {self.brand['version']}）", "", "【会员属性 attribute】"]
        for k, v in self.attributes.items():
            extra = f" 可选值：{'、'.join(map(str, v['values']))}" if "values" in v else ""
            note = f"（{v['note']}）" if v.get("note") else ""
            lines.append(f"- {k}：{v['label']}，类型 {v['type']}{extra}{note}")
        lines.append("\n【交易指标 metric】（按本品牌口径计算）")
        for k, v in self.metrics.items():
            desc = self.brand["metric_sql"].get(k, {}).get("description", v.get("note", ""))
            lines.append(f"- {k}：{v['label']}（{v['unit']}）{'，需要时间窗' if v['needs_window'] else ''}。口径：{desc}")
        lines.append(f"- 有效订单：{self.brand['valid_order']['description']}")
        lines.append("\n【行为事件 event】")
        for k, v in self.events.items():
            lines.append(f"- {k}：{v['label']}。{v.get('note', '')}")
        lines.append(f"- 品类可选：{'、'.join(self.brand['categories'])}；系列可选：{'、'.join(self.brand['series'])}")
        lines.append(f"- 券：{'、'.join(f'{k}={v}' for k, v in self.brand['coupons'].items())}")
        lines.append("\n【本品牌业务说法 term】（遇到这些说法直接用 term，不要自己定义）")
        for k, v in self.brand["terms"].items():
            lines.append(f"- {k}：{v['description']}")
        lines.append(f"\n今天是 {self.today.isoformat()}。")
        return "\n".join(lines)


def load_catalog(key: str) -> Catalog:
    brand = yaml.safe_load((DATA / "brands" / key / "brand.yaml").read_text(encoding="utf-8"))
    dictionary = yaml.safe_load((DATA / "dictionary.yaml").read_text(encoding="utf-8"))
    return Catalog(key, brand, dictionary)


BRANDS = ["beauty", "apparel"]


# ---------------------------------------------------------------- 时间窗
def resolve_window(w: dict, today: date) -> tuple[date, date]:
    """返回 [start, end)，end 不含。"""
    t = w.get("type")
    if t == "rolling_days":
        return today - timedelta(days=int(w["days"]) - 1), today + timedelta(days=1)
    if t == "calendar":
        unit, off = w["unit"], int(w.get("offset", 0))
        if unit == "week":
            start = today - timedelta(days=today.weekday()) + timedelta(weeks=off)
            return start, start + timedelta(days=7)
        if unit == "month":
            y, m = today.year, today.month + off
            while m <= 0:
                y, m = y - 1, m + 12
            while m > 12:
                y, m = y + 1, m - 12
            start = date(y, m, 1)
            nxt = date(y + (m == 12), m % 12 + 1, 1)
            return start, nxt
        if unit == "year":
            return date(today.year + off, 1, 1), date(today.year + off + 1, 1, 1)
    if t == "absolute":
        return date.fromisoformat(w["start"]), date.fromisoformat(w["end"]) + timedelta(days=1)
    raise ValueError(f"无法识别的时间窗：{w}")


def window_text(w: dict, today: date) -> str:
    s, e = resolve_window(w, today)
    e = e - timedelta(days=1)
    t = w["type"]
    if t == "rolling_days":
        name = f"最近 {w['days']} 天（含今天，滚动）"
    elif t == "calendar":
        unit = {"week": "周", "month": "月", "year": "年"}[w["unit"]]
        off = int(w.get("offset", 0))
        name = {0: f"本{unit}", -1: f"上{'个' if unit == '月' else ''}{unit}"}.get(off, f"{off:+d} 个自然{unit}")
        name += "（自然" + unit + "）"
    else:
        name = "指定日期"
    return f"{name}：{s.isoformat()} 至 {e.isoformat()}"


# ---------------------------------------------------------------- 检查
def validate(rule: dict, cat: Catalog) -> list[str]:
    """返回错误清单；空表示通过。错误用大白话，会原样反馈给模型重试。"""
    errs: list[str] = []
    if not isinstance(rule, dict) or "conditions" not in rule:
        return ["规则必须是带 conditions 的对象"]
    if rule.get("logic", "and") not in ("and", "or"):
        errs.append("logic 只能是 and 或 or")
    if not rule["conditions"]:
        errs.append("规则里没有任何条件")
    for c in rule["conditions"]:
        if c.get("kind") == "group":
            if c.get("logic", "and") not in ("and", "or"):
                errs.append("条件组的 logic 只能是 and 或 or")
            for cc in c.get("conditions", []):
                if cc.get("kind") == "group":
                    errs.append("条件最多两层，条件组里不能再套条件组")
                else:
                    errs += _check_cond(cc, cat)
        else:
            errs += _check_cond(c, cat)
    return errs


def _check_window(w, errs, where):
    if not isinstance(w, dict) or w.get("type") not in ("rolling_days", "calendar", "absolute"):
        errs.append(f"{where} 缺少时间窗或格式不对")
        return
    try:
        resolve_window(w, date(2026, 12, 15))
    except Exception as e:  # noqa: BLE001
        errs.append(f"{where} 时间窗无法解析：{e}")


def _check_cond(c: dict, cat: Catalog) -> list[str]:
    errs: list[str] = []
    kind = c.get("kind")
    if kind == "term":
        if c.get("term") not in cat.brand["terms"]:
            errs.append(f"业务说法“{c.get('term')}”不在本品牌定义里，可用：{'、'.join(cat.brand['terms'])}")
        return errs
    if kind == "attribute":
        f = c.get("field")
        if f not in cat.attributes:
            return [f"字段 {f} 不存在。请只使用字典里的字段"]
        spec = cat.attributes[f]
        op = c.get("op")
        if op not in ATTR_OPS[spec["type"]]:
            errs.append(f"字段 {f}（{spec['type']}）不支持比较方式 {op}，可用：{'、'.join(sorted(ATTR_OPS[spec['type']]))}")
        if spec["type"] == "enum" and op in ("in", "not_in", "=", "!="):
            vals = c.get("value")
            vals = vals if isinstance(vals, list) else [vals]
            bad = [v for v in vals if v not in spec["values"]]
            if bad:
                errs.append(f"字段 {f} 没有取值 {bad}，可选：{'、'.join(spec['values'])}")
        if spec["type"] == "date" and op == "within":
            _check_window(c.get("window"), errs, f"字段 {f}")
        if spec["type"] == "month":
            for v in c.get("value", []) if isinstance(c.get("value"), list) else [c.get("value")]:
                if not (v in ("current_month", "next_month") or (isinstance(v, int) and 1 <= v <= 12)):
                    errs.append("生日月份取值应为 1-12、current_month 或 next_month")
        return errs
    if kind == "metric":
        m = c.get("metric")
        if m not in cat.metrics:
            return [f"指标 {m} 不存在。可用：{'、'.join(cat.metrics)}"]
        if c.get("op") not in METRIC_OPS:
            errs.append(f"指标比较方式 {c.get('op')} 不支持")
        if cat.metrics[m]["needs_window"]:
            _check_window(c.get("window"), errs, f"指标 {m}")
        if c.get("op") in ("top_pct", "bottom_pct") and not (0 < float(c.get("value", 0)) < 100):
            errs.append("排名百分比应在 0 到 100 之间")
        if c.get("value") is None:
            errs.append(f"指标 {m} 缺少取值")
        return errs
    if kind == "event":
        e = c.get("event")
        if e not in cat.events:
            return [f"事件 {e} 不存在。可用：{'、'.join(cat.events)}"]
        if c.get("op", "exists") not in EVENT_OPS:
            errs.append(f"事件比较方式 {c.get('op')} 不支持")
        _check_window(c.get("window"), errs, f"事件 {e}")
        if c.get("op") == "not_exists" and c.get("negate"):
            errs.append(f"事件 {e} 同时用了 not_exists 和 negate:true，等于双重否定，变成了“有{cat.events[e]['label']}”。“没有/排除”只用其中一种")
        if c.get("filters") is not None and not isinstance(c.get("filters"), dict):
            return errs + ["filters 必须是对象，例如 {\"category\": [\"面霜\"]}"]
        for fk, fv in (c.get("filters") or {}).items():
            if fk not in cat.dictionary["event_filters"]:
                errs.append(f"事件筛选项 {fk} 不存在")
            elif fk == "category":
                bad = [v for v in (fv if isinstance(fv, list) else [fv]) if v not in cat.brand["categories"]]
                if bad:
                    errs.append(f"品类 {bad} 不存在，可选：{'、'.join(cat.brand['categories'])}")
            elif fk == "series":
                bad = [v for v in (fv if isinstance(fv, list) else [fv]) if v not in cat.brand["series"]]
                if bad:
                    errs.append(f"系列 {bad} 不存在，可选：{'、'.join(cat.brand['series'])}")
            elif fk == "coupon_status" and fv not in ("unused", "used"):
                errs.append("coupon_status 只能是 \"unused\" 或 \"used\"（字符串，不是列表）")
            elif fk == "coupon_id":
                bad = [v for v in (fv if isinstance(fv, list) else [fv]) if v not in cat.brand["coupons"]]
                if bad:
                    errs.append(f"券 {bad} 不存在")
        return errs
    return [f"无法识别的条件类型 {kind}"]


# ---------------------------------------------------------------- 转 SQL
ATTR_EXPR = {
    "home_store_city": "(SELECT s.city FROM stores s WHERE s.store_id = members.home_store_id)",
    "marketable": "(marketing_consent = 1 AND sms_unsubscribed = 0)",
    "age": "(CAST(strftime('%Y', :today) AS INT) - CAST(strftime('%Y', birthday) AS INT) - (strftime('%m-%d', :today) < strftime('%m-%d', birthday)))",
}


def _q(v):
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def _cmp(expr: str, op: str, value) -> str:
    if op in ("in", "not_in"):
        vals = value if isinstance(value, list) else [value]
        return f"{expr} {'NOT IN' if op == 'not_in' else 'IN'} ({', '.join(_q(v) for v in vals)})"
    if op == "between":
        lo, hi = value
        return f"{expr} BETWEEN {_q(lo)} AND {_q(hi)}"
    sym = {"=": "=", "!=": "!="}.get(op, op)
    return f"{expr} {sym} {_q(value)}"


def compile_rule(rule: dict, cat: Catalog) -> str:
    """规则 → SQL（返回会员编号）。调用前应先通过 validate。"""
    body = _compile_group(rule.get("logic", "and"), rule["conditions"], cat)
    return f"SELECT member_id FROM members WHERE {body}"


def _compile_group(logic: str, conds: list, cat: Catalog) -> str:
    parts = []
    for c in conds:
        if c.get("kind") == "group":
            sql = "(" + _compile_group(c.get("logic", "and"), c["conditions"], cat) + ")"
        else:
            sql = _compile_cond(c, cat)
        if c.get("negate"):
            sql = f"NOT ({sql})"
        parts.append(sql)
    return f" {logic.upper()} ".join(parts) if len(parts) > 1 else parts[0]


def _compile_cond(c: dict, cat: Catalog) -> str:
    today = cat.today
    kind = c["kind"]
    if kind == "term":
        return "(" + _compile_cond(cat.brand["terms"][c["term"]]["rule"], cat) + ")"
    if kind == "attribute":
        f = c["field"]
        spec = cat.attributes[f]
        col = ATTR_EXPR.get(f, spec["column"])
        if spec.get("json_key"):
            col = f"json_extract(extra_attr, '$.{spec['json_key']}')"
        col = col.replace(":today", _q(today.isoformat()))
        op = c["op"]
        if spec["type"] == "bool":
            return f"{col} = {1 if op == 'is_true' else 0}"
        if spec["type"] == "month":
            months = []
            for v in c["value"] if isinstance(c["value"], list) else [c["value"]]:
                if v == "current_month":
                    v = today.month
                elif v == "next_month":
                    v = today.month % 12 + 1
                months.append(f"{int(v):02d}")
            return f"strftime('%m', birthday) IN ({', '.join(_q(m) for m in months)})"
        if spec["type"] == "date":
            if op == "within":
                s, e = resolve_window(c["window"], today)
                return f"({col} >= '{s}' AND {col} < '{e}')"
            if op == "between":
                return f"{col} BETWEEN {_q(c['value'][0])} AND {_q(c['value'][1])}"
            return f"{col} {'<' if op == 'before' else '>'} {_q(c['value'])}"
        return _cmp(col, op, c["value"])

    vo = cat.brand["valid_order"]["where"]
    if kind == "metric":
        m, op, val = c["metric"], c["op"], c["value"]
        if m in ("days_since_last_purchase", "days_since_first_purchase"):
            agg = "MAX" if m == "days_since_last_purchase" else "MIN"
            inner = (f"SELECT member_id, julianday('{today}') - julianday(date({agg}(pay_time))) AS v "
                     f"FROM orders WHERE {vo} AND sale_type='normal' GROUP BY member_id")
            return f"member_id IN (SELECT member_id FROM ({inner}) WHERE {_cmp('v', op, val)})"
        s, e = resolve_window(c["window"], today)
        expr = cat.brand["metric_sql"][m]["sql"]
        agg = (f"SELECT member_id, {expr} AS v FROM orders WHERE {vo} "
               f"AND pay_time >= '{s}' AND pay_time < '{e}' GROUP BY member_id")
        if op in ("top_pct", "bottom_pct"):
            order = "DESC" if op == "top_pct" else "ASC"
            return (f"member_id IN (SELECT member_id FROM (SELECT member_id, "
                    f"PERCENT_RANK() OVER (ORDER BY v {order}) AS pr FROM ({agg}) WHERE v > 0) WHERE pr < {float(val) / 100})")
        # 没有订单的人按 0 计，这样“消费少于 500”包含窗口内没买的人
        return (f"member_id IN (SELECT m.member_id FROM members m LEFT JOIN ({agg}) a "
                f"ON a.member_id = m.member_id WHERE {_cmp('COALESCE(a.v, 0)', op, val)})")

    if kind == "event":
        ev, op = c["event"], c.get("op", "exists")
        s, e = resolve_window(c["window"], today)
        f = c.get("filters") or {}
        prod = []
        if "category" in f:
            prod.append(_cmp("p.category", "in", f["category"]))
        if "series" in f:
            prod.append(_cmp("p.series", "in", f["series"]))
        if "sku" in f:
            prod.append(_cmp("p.sku", "in", f["sku"]))
        scope = ""
        if f.get("in_unused_coupon_scope"):
            scope = (" AND EXISTS (SELECT 1 FROM coupon_records r JOIN coupons cp ON cp.coupon_id = r.coupon_id "
                     "WHERE r.member_id = x.member_id AND r.use_time IS NULL "
                     "AND (cp.applicable_category IS NULL OR cp.applicable_category = p.category))")
        pf = (" AND " + " AND ".join(prod)) if prod else ""
        if ev in ("browse", "add_cart"):
            src = (f"SELECT x.member_id FROM events x JOIN products p ON p.sku = x.sku "
                   f"WHERE x.event_type = '{ev}' AND x.event_time >= '{s}' AND x.event_time < '{e}'{pf}{scope}")
        elif ev == "purchase":
            src = (f"SELECT x.member_id FROM orders x JOIN order_items i ON i.order_id = x.order_id "
                   f"JOIN products p ON p.sku = i.sku WHERE x.{vo.split()[0]} {' '.join(vo.split()[1:])} "
                   f"AND x.sale_type = 'normal' AND x.amount_paid - x.refund_amount > 0 "
                   f"AND x.pay_time >= '{s}' AND x.pay_time < '{e}'{pf}")
        elif ev == "coupon_receive":
            cf = ""
            if "coupon_id" in f:
                cf += " AND " + _cmp("x.coupon_id", "in", f["coupon_id"])
            if f.get("coupon_status") == "unused":
                cf += " AND x.use_time IS NULL"
            elif f.get("coupon_status") == "used":
                cf += " AND x.use_time IS NOT NULL"
            src = f"SELECT x.member_id FROM coupon_records x WHERE x.receive_time >= '{s}' AND x.receive_time < '{e}'{cf}"
        elif ev == "coupon_use":
            cf = (" AND " + _cmp("x.coupon_id", "in", f["coupon_id"])) if "coupon_id" in f else ""
            src = f"SELECT x.member_id FROM coupon_records x WHERE x.use_time >= '{s}' AND x.use_time < '{e}'{cf}"
        else:
            raise ValueError(ev)
        if op == "exists":
            return f"member_id IN ({src})"
        if op == "not_exists":
            return f"member_id NOT IN ({src})"
        n = int(c.get("value", 1))
        cmp = ">=" if op == "count_gte" else "<="
        if op == "count_lte":
            return (f"member_id IN (SELECT m.member_id FROM members m LEFT JOIN (SELECT member_id, COUNT(*) n FROM ({src}) "
                    f"GROUP BY member_id) t ON t.member_id = m.member_id WHERE COALESCE(t.n, 0) {cmp} {n})")
        return f"member_id IN (SELECT member_id FROM ({src}) GROUP BY member_id HAVING COUNT(*) {cmp} {n})"
    raise ValueError(kind)


def run_rule(rule: dict, cat: Catalog) -> set[str]:
    with cat.connect() as con:
        return {r[0] for r in con.execute(compile_rule(rule, cat))}


# ---------------------------------------------------------------- 依据
OP_TEXT = {"in": "是", "not_in": "不是", "=": "等于", "!=": "不等于", ">": "大于", ">=": "不少于", "<": "小于",
           "<=": "不超过", "between": "介于", "top_pct": "排名前", "bottom_pct": "排名后", "exists": "有", "not_exists": "没有",
           "count_gte": "次数不少于", "count_lte": "次数不超过", "is_true": "是", "is_false": "不是"}


def explain(rule: dict, cat: Catalog) -> list[dict]:
    """每个条件一条依据：说的是什么、按什么口径、时间范围。"""
    out = []

    def walk(conds, depth=0):
        for c in conds:
            if c.get("kind") == "group":
                out.append({"text": f"以下条件满足{'全部' if c.get('logic', 'and') == 'and' else '任一'}", "basis": "", "depth": depth})
                walk(c["conditions"], depth + 1)
                continue
            out.append({**_explain_one(c, cat), "depth": depth})

    walk(rule["conditions"])
    return out


def _explain_one(c: dict, cat: Catalog) -> dict:
    neg = "排除：" if c.get("negate") else ""
    k = c["kind"]
    if k == "term":
        t = cat.brand["terms"][c["term"]]
        return {"text": f"{neg}{c['term']}", "basis": f"按本品牌定义：{t['description']}"}
    if k == "attribute":
        spec = cat.attributes[c["field"]]
        v = c.get("value")
        if spec["type"] == "bool":
            return {"text": f"{neg}{spec['label']}：{'是' if c['op'] == 'is_true' else '否'}", "basis": spec.get("note", "")}
        if spec["type"] == "date" and c["op"] == "within":
            return {"text": f"{neg}{spec['label']}在{window_text(c['window'], cat.today)}", "basis": ""}
        vt = "、".join(map(str, v)) if isinstance(v, list) else str(v)
        vt = vt.replace("current_month", f"本月（{cat.today.month} 月）").replace("next_month", f"下月（{cat.today.month % 12 + 1} 月）")
        return {"text": f"{neg}{spec['label']} {OP_TEXT.get(c['op'], c['op'])} {vt}", "basis": spec.get("note", "")}
    if k == "metric":
        spec = cat.metrics[c["metric"]]
        desc = cat.brand["metric_sql"].get(c["metric"], {}).get("description", spec.get("note", ""))
        unit = "%" if c["op"] in ("top_pct", "bottom_pct") else spec["unit"]
        win = window_text(c["window"], cat.today) if c.get("window") else ""
        v = c["value"]
        vt = f"{v[0]} 至 {v[1]}" if isinstance(v, list) else str(v)
        basis = f"口径：{desc}" if desc else ""
        if c["op"] in ("top_pct", "bottom_pct"):
            basis += "；只在这段时间有消费的人里排名"
        return {"text": f"{neg}{spec['label']} {OP_TEXT[c['op']]} {vt}{unit}" + (f"（{win}）" if win else ""),
                "basis": basis + (f"；有效订单：{cat.brand['valid_order']['description']}" if c['metric'] != 'refund_amount' else "")}
    if k == "event":
        spec = cat.events[c["event"]]
        f = c.get("filters") or {}
        fl = []
        if "category" in f:
            fl.append("品类 " + "、".join(f["category"] if isinstance(f["category"], list) else [f["category"]]))
        if "series" in f:
            fl.append("系列 " + "、".join(f["series"] if isinstance(f["series"], list) else [f["series"]]))
        if "coupon_id" in f:
            ids = f["coupon_id"] if isinstance(f["coupon_id"], list) else [f["coupon_id"]]
            fl.append("、".join(cat.brand["coupons"][i] for i in ids))
        if f.get("coupon_status"):
            fl.append({"unused": "未使用", "used": "已使用"}[f["coupon_status"]])
        if f.get("in_unused_coupon_scope"):
            fl.append("属于他未使用的券能用的商品")
        n = f" {c.get('value')} 次" if c.get("op", "exists").startswith("count") else ""
        return {"text": f"{neg}{OP_TEXT[c.get('op', 'exists')]}{spec['label']}{n}" + (f"（{'，'.join(fl)}）" if fl else ""),
                "basis": window_text(c["window"], cat.today)}
    return {"text": json.dumps(c, ensure_ascii=False), "basis": ""}
