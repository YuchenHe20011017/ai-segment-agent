"""AI 起草的流程（LangGraph）。

route ──能套模板──▶ finalize
  │
  └──▶ llm ⇄ tools（查字段 / 查口径 / 预估人数）
         │
         ├─ submit_rule ─▶ validate ──通过──▶ finalize
         │                    └─不通过─▶ 带着错误回到 llm（最多重试 1 次）─▶ 仍失败 ▶ fallback
         └─ ask_clarification ─▶ 结束，等运营回答

四个版本用来复现迭代过程：
  v1  把表结构给模型，让它直接写 SQL
  v2  改成输出规则，程序检查字段后再转 SQL
  v3  加入字典和口径检索，金额、次数、业务说法必须按口径
  v4  时间说法统一规则，说不清必须追问
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from . import llm
from .rules import Catalog, compile_rule, explain, load_catalog, run_rule, validate
from .templates import match_template
from .tools import dumps, run_tool, tool_specs

MAX_LLM_STEPS = 8


class State(TypedDict, total=False):
    brand: str
    query: str
    dialog: list            # 之前的追问和回答 [{"role": "assistant"|"user", "content": str}]
    version: str
    use_templates: bool
    messages: list
    rule: dict
    assumptions: list
    sql: str
    errors: list
    retries: int
    steps: int
    clarify: dict
    status: str             # template | ok | clarify | fallback | error
    source: str
    tool_trace: list
    tokens: int
    pending_id: str


# ---------------------------------------------------------------- 提示词
def _brief(cat: Catalog, with_terms: bool) -> str:
    lines = [f"品牌：{cat.brand['brand']}。今天是 {cat.today.isoformat()}。", "会员属性："]
    for k, v in cat.attributes.items():
        vals = f" [{'、'.join(map(str, v['values']))}]" if v.get("values") else ""
        lines.append(f"- {k}（{v['label']}，{v['type']}）{vals}")
    lines.append("交易指标：" + "；".join(f"{k}（{v['label']}）" for k, v in cat.metrics.items()))
    lines.append("行为事件：" + "；".join(f"{k}（{v['label']}）" for k, v in cat.events.items()))
    lines.append("事件筛选：category 品类、series 系列、coupon_id 券、coupon_status（unused/used）、in_unused_coupon_scope（属于未使用券的适用商品）")
    lines.append(f"品类：{'、'.join(cat.brand['categories'])}；系列：{'、'.join(cat.brand['series'])}；券：{dumps(cat.brand['coupons'])}")
    if with_terms:
        lines.append("本品牌有定义的业务说法（用 kind=term 引用，定义用工具查）：" + "、".join(cat.brand["terms"]))
    return "\n".join(lines)


DDL = """members(member_id, gender, birthday, city, register_date, register_channel, member_level, points, home_store_id, is_employee, marketing_consent, sms_unsubscribed, wecom_friend, mini_sub_auth, extra_attr JSON)
stores(store_id, store_name, city, region)
products(sku, product_name, category, series, list_price)
orders(order_id, main_order_id, member_id, pay_time 'YYYY-MM-DD HH:MM', status[paid/received/cancelled], sale_type[normal/exchange_return/exchange_new], channel, store_id, amount_payable, amount_paid, refund_amount, shipping_fee)
order_items(order_id, sku, qty, price)
coupons(coupon_id, coupon_name, face_value, applicable_category)
coupon_records(member_id, coupon_id, receive_time, use_time, expire_time)
events(member_id, event_type[browse/add_cart], event_time, sku)"""

BASE_RULES = """你是营销云圈人模块里的“AI 起草”助手。运营用一句话描述想找的人，你把它转成人群规则。
- 只能使用给出的字段、指标、事件，不能编造。
- “排除/去掉/不要”用 negate:true。
- 用 submit_rule 提交规则。"""

V3_RULES = """
- 涉及消费金额、购买次数、客单价的，必须用 metric，不要用事件次数代替；口径先用工具查。
- 运营说到本品牌有定义的业务说法（如高价值、沉睡、新客），必须用 kind=term，不要自己定义。
- 运营给了具体数字或时间（如“半年没买”“消费满 1000”），按原话的数字来，不要替换成业务说法；只有原话用了业务说法的词才用 term。
- 不确定字段时先用 search_dictionary 查。
- estimate_count 最多用 2 次。人数是 0 也照样提交，在 assumptions 里说明可能是哪两个条件互相矛盾，不要反复改条件凑人数。"""

V4_RULES = """
- 时间说法统一这样转：
  · “上个月/上周/去年/今年/本月/本周”是自然周期，用 calendar；
  · “最近 N 天/近 N 周/近 N 个月/半年/一年内”是滚动天数，用 rolling_days（一周=7，一个月=30，三个月=90，半年=180，一年=365）；
  · 只说“最近”“近期”“前阵子”而没有数字的，不要猜，用 ask_clarification 问，选项给“最近 7 天 / 最近 30 天 / 最近 90 天”。
- “同款”“类似的”“相关的”含义不清，用 ask_clarification 问是同商品、同系列还是同品类；“领了券又来看过同款”这类，可直接用 in_unused_coupon_scope。
- 说了评价性的词但本品牌没有定义（如忠实、优质、活跃、潜力），用 ask_clarification 问按什么算，给出 2-3 个可选算法。
- 需要的数据字典里没有（如兴趣爱好、职业、收入），用 ask_clarification 并设 unsupported=true，说明缺哪个字段。
- “以上/以下/及以上/及以下”包含本数（500 元以上即 >= 500）；“超过/高于/不到/低于”不含本数。
- “最近 N 天没买/没浏览”用对应事件 op=not_exists（包含从没买过的人）；days_since_last_purchase 只用于“超过 N 天没回购”“距上次购买”这种说法。
- “老客”“会员”“客户”“人”这类泛称不需要追问，也不额外加条件。只有存在两种合理理解、而且圈出的人差别很大时才追问。
- 在 assumptions 里用运营能看懂的大白话写下你对时间、口径的每个理解（不要出现字段名、英文和 JSON），每条一句，最多 4 条。运营会看到。"""


def system_prompt(cat: Catalog, version: str) -> str:
    if version == "v1":
        return (f"你是数据分析助手。把运营的圈人需求写成 SQLite 查询，只返回会员编号（SELECT member_id ...），"
                f"只输出一段 SQL，放在 ```sql 代码块里。今天是 {cat.today.isoformat()}。\n表结构：\n{DDL}")
    p = BASE_RULES + "\n\n" + _brief(cat, with_terms=version != "v2")
    if version in ("v3", "v4"):
        p += V3_RULES
    if version == "v4":
        p += V4_RULES
    return p


# ---------------------------------------------------------------- 节点
def node_route(s: State) -> State:
    cat = load_catalog(s["brand"])
    if s.get("use_templates", True) and not s.get("dialog"):
        hit = match_template(s["query"], cat)
        if hit:
            tid, name, rule = hit
            return {"rule": rule, "status": "template", "source": f"模板 {tid} {name}", "assumptions": []}
    msgs = [{"role": "system", "content": system_prompt(cat, s["version"])}, {"role": "user", "content": s["query"]}]
    for d in s.get("dialog") or []:
        msgs.append({"role": d["role"], "content": d["content"]})
    return {"messages": msgs, "retries": 0, "steps": 0, "tool_trace": [], "tokens": 0, "source": "Agent"}


def node_llm(s: State) -> State:
    cat = load_catalog(s["brand"])
    msgs = list(s["messages"])
    version = s["version"]
    msg, usage = llm.chat(msgs, tools=None if version == "v1" else tool_specs(version))
    tokens = s.get("tokens", 0) + (usage.total_tokens if usage else 0)
    steps = s.get("steps", 0) + 1

    if version == "v1":
        text = msg.content or ""
        m = re.search(r"```sql\s*(.*?)```", text, re.S)
        sql = (m.group(1) if m else text).strip().rstrip(";")
        return {"sql": sql, "status": "ok", "tokens": tokens, "steps": steps, "messages": msgs}

    assistant = {"role": "assistant", "content": msg.content or ""}
    if msg.tool_calls:
        assistant["tool_calls"] = [{"id": t.id, "type": "function", "function": {"name": t.function.name, "arguments": t.function.arguments}}
                                   for t in msg.tool_calls]
    msgs.append(assistant)
    out: State = {"messages": msgs, "tokens": tokens, "steps": steps}
    trace = list(s.get("tool_trace", []))

    if not msg.tool_calls:
        msgs.append({"role": "user", "content": "请用 submit_rule 提交规则" + ("，或用 ask_clarification 追问。" if version == "v4" else "。")})
        out["status"] = "continue"
        return out

    pending_submit = None
    for t in msg.tool_calls:
        try:
            args = json.loads(t.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        name = t.function.name
        trace.append({"tool": name, "args": args})
        if name == "submit_rule":
            pending_submit = (t.id, args)
        elif name == "ask_clarification":
            out.update({"clarify": args, "status": "clarify", "tool_trace": trace})
            return out
        else:
            msgs.append({"role": "tool", "tool_call_id": t.id, "content": dumps(run_tool(cat, name, args))})
    out["tool_trace"] = trace
    if pending_submit:
        tid, args = pending_submit
        out.update({"rule": args.get("rule") or {}, "assumptions": args.get("assumptions") or [],
                    "status": "submitted"})
        # 其余同批的工具调用都已回复；submit 的回复在 validate 里补
        out["messages"] = msgs
        out["pending_id"] = tid
    else:
        out["status"] = "continue"
    return out


def node_validate(s: State) -> State:
    cat = load_catalog(s["brand"])
    rule = s.get("rule") or {}
    errs = validate(rule, cat) if s["version"] != "v1" else []
    if not errs:
        return {"errors": [], "status": "ok"}
    msgs = list(s["messages"])
    msgs.append({"role": "tool", "tool_call_id": s.get("pending_id", "x"),
                 "content": dumps({"检查不通过": errs, "请修改后重新 submit_rule": True})})
    retries = s.get("retries", 0)
    if retries >= 1:
        return {"errors": errs, "status": "fallback", "messages": msgs}
    return {"errors": errs, "status": "retry", "retries": retries + 1, "messages": msgs}


def node_fallback(s: State) -> State:
    """生成失败：v4 转成追问 / 推荐模板，不让运营卡住。"""
    if s["version"] == "v4":
        return {"status": "clarify", "clarify": {
            "question": "这句话我没能准确转成规则。可以换个说法，或者从相近的模板开始改：",
            "options": ["从人群模板开始", "转为手动圈选"], "fallback": True, "errors": s.get("errors", [])}}
    return {"status": "error"}


def node_finalize(s: State) -> State:
    return {}


def _after_llm(s: State) -> str:
    if s["version"] == "v1":
        return "finalize"
    st = s.get("status")
    if st == "clarify":
        return "end"
    if st == "submitted":
        return "validate"
    if s.get("steps", 0) >= MAX_LLM_STEPS:
        return "fallback"
    return "llm"


def _after_validate(s: State) -> str:
    return {"ok": "finalize", "retry": "llm", "fallback": "fallback"}[s["status"]]


def build_graph():
    g = StateGraph(State)
    g.add_node("route", node_route)
    g.add_node("llm", node_llm)
    g.add_node("validate", node_validate)
    g.add_node("fallback", node_fallback)
    g.add_node("finalize", node_finalize)
    g.set_entry_point("route")
    g.add_conditional_edges("route", lambda s: "finalize" if s.get("status") == "template" else "llm",
                            {"finalize": "finalize", "llm": "llm"})
    g.add_conditional_edges("llm", _after_llm, {"validate": "validate", "llm": "llm", "fallback": "fallback", "finalize": "finalize", "end": END})
    g.add_conditional_edges("validate", _after_validate, {"finalize": "finalize", "llm": "llm", "fallback": "fallback"})
    g.add_edge("fallback", END)
    g.add_edge("finalize", END)
    return g.compile()


_GRAPH = None


def draft(query: str, brand: str, version: str = "v4", dialog: list | None = None, use_templates: bool = True) -> dict[str, Any]:
    """对外入口：一句话 → 结果（规则 / SQL / 人数 / 依据 / 追问）。"""
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    t0 = time.time()
    s = _GRAPH.invoke({"brand": brand, "query": query, "version": version, "dialog": dialog or [],
                       "use_templates": use_templates}, {"recursion_limit": 40})
    cat = load_catalog(brand)
    res: dict[str, Any] = {"query": query, "brand": brand, "version": version, "status": s.get("status"),
                           "source": s.get("source"), "assumptions": s.get("assumptions", []),
                           "tool_trace": s.get("tool_trace", []), "tokens": s.get("tokens", 0)}
    if s.get("status") == "clarify":
        res["clarify"] = s.get("clarify")
    elif version == "v1" and s.get("sql"):
        res["sql"] = s["sql"]
        try:
            with cat.connect() as con:
                ids = {r[0] for r in con.execute(s["sql"])}
            res.update({"status": "ok", "members": ids, "count": len(ids)})
        except Exception as e:  # noqa: BLE001
            res.update({"status": "error", "errors": [f"SQL 执行失败：{e}"]})
    elif s.get("status") in ("ok", "template") and s.get("rule"):
        rule = s["rule"]
        res["rule"] = rule
        res["sql"] = compile_rule(rule, cat)
        ids = run_rule(rule, cat)
        res.update({"members": ids, "count": len(ids), "explain": explain(rule, cat)})
        if not ids:
            res["warning"] = "圈出 0 人。可能有条件互相矛盾（例如“高价值”按近期消费算，又要求很久没买），请检查依据里的口径。"
    else:
        res["errors"] = s.get("errors", [])
    res["seconds"] = round(time.time() - t0, 1)
    return res
