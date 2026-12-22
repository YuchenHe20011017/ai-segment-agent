"""Agent 能调用的 5 个工具：查字段、查口径、生成规则、预估人数、追问。"""
from __future__ import annotations

import json

from .rules import Catalog, compile_rule, run_rule, validate


# ---------------------------------------------------------------- 检索（RAG）
def _bigrams(s: str) -> set[str]:
    s = s.lower()
    return {s[i:i + 2] for i in range(len(s) - 1)} | set(s)


def _entries(cat: Catalog) -> list[dict]:
    out = []
    for k, v in cat.attributes.items():
        txt = f"{v['label']} {v.get('note', '')} {' '.join(map(str, v.get('values', [])))}"
        out.append({"kind": "attribute", "key": k, "label": v["label"], "type": v["type"], "values": v.get("values"),
                    "note": v.get("note", ""), "_t": txt + " " + k})
    for k, v in cat.metrics.items():
        desc = cat.brand["metric_sql"].get(k, {}).get("description", v.get("note", ""))
        out.append({"kind": "metric", "key": k, "label": v["label"], "unit": v["unit"], "needs_window": v["needs_window"],
                    "口径": desc, "_t": f"{v['label']} {desc} 金额 钱 次数 {k}"})
    for k, v in cat.events.items():
        out.append({"kind": "event", "key": k, "label": v["label"], "note": v.get("note", ""), "_t": f"{v['label']} {v.get('note', '')} {k}"})
    for k, v in cat.brand["terms"].items():
        out.append({"kind": "term", "key": k, "定义": v["description"], "_t": f"{k} {v['description']}"})
    return out


def search_dictionary(cat: Catalog, query: str, top_k: int = 8) -> list[dict]:
    q = _bigrams(query)
    scored = []
    for e in _entries(cat):
        t = _bigrams(e["_t"])
        score = len(q & t) / (len(q) ** 0.5 + 1)
        if e["kind"] == "term" and e["key"] in query:
            score += 5
        scored.append((score, e))
    scored.sort(key=lambda x: -x[0])
    return [{k: v for k, v in e.items() if k != "_t"} for s, e in scored[:top_k] if s > 0]


def get_metric_definition(cat: Catalog, name: str) -> dict:
    if name in cat.brand["terms"]:
        t = cat.brand["terms"][name]
        return {"term": name, "定义": t["description"], "用法": {"kind": "term", "term": name}}
    if name in cat.metrics:
        return {"metric": name, "口径": cat.brand["metric_sql"].get(name, {}).get("description", cat.metrics[name].get("note", "")),
                "有效订单": cat.brand["valid_order"]["description"], "需要时间窗": cat.metrics[name]["needs_window"]}
    return {"error": f"没有“{name}”的定义。可查：{'、'.join(list(cat.metrics) + list(cat.brand['terms']))}"}


def estimate_count(cat: Catalog, rule: dict) -> dict:
    errs = validate(rule, cat)
    if errs:
        return {"errors": errs}
    return {"count": len(run_rule(rule, cat))}


# ---------------------------------------------------------------- 工具定义
RULE_SCHEMA_DOC = (
    "人群规则 JSON。格式：{logic: and|or, conditions: [...]}，最多两层（条件组里不能再套组）。"
    "条件 kind 可为：attribute（field, op, value；date 类型用 op=within + window）、"
    "metric（metric, window, op, value；op 可为 > >= < <= = between top_pct bottom_pct）、"
    "event（event, window, op=exists|not_exists|count_gte|count_lte, value, filters）、"
    "term（term，本品牌的业务说法）、group（logic, conditions）。任何条件可加 negate:true 表示排除。"
    "时间窗 window：{type: rolling_days, days: N} 或 {type: calendar, unit: week|month|year, offset: 0 本期 / -1 上期} "
    "或 {type: absolute, start: YYYY-MM-DD, end: YYYY-MM-DD}。"
)


def tool_specs(version: str) -> list[dict]:
    submit = {"type": "function", "function": {
        "name": "submit_rule", "description": "提交最终的人群规则。" + RULE_SCHEMA_DOC,
        "parameters": {"type": "object", "properties": {
            "rule": {"type": "object", "description": "人群规则 JSON"},
            "assumptions": {"type": "array", "items": {"type": "string"}, "description": "你做的理解和假设，用中文短句，例如“上个月按自然月”"},
        }, "required": ["rule"]}}}
    specs = [submit]
    if version in ("v3", "v4"):
        specs += [
            {"type": "function", "function": {
                "name": "search_dictionary", "description": "按意思检索本品牌的字段、指标、事件和业务说法，返回说明和口径。",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
            {"type": "function", "function": {
                "name": "get_metric_definition", "description": "查某个指标或业务说法在本品牌的口径定义。",
                "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}},
            {"type": "function", "function": {
                "name": "estimate_count", "description": "在测试库里预估规则能圈出多少人，用来检查结果是否合理。",
                "parameters": {"type": "object", "properties": {"rule": {"type": "object"}}, "required": ["rule"]}}},
        ]
    if version == "v4":
        specs.append({"type": "function", "function": {
            "name": "ask_clarification",
            "description": "需求有歧义、缺关键信息，或需要的字段不存在时调用，不要硬猜。给出一个具体问题和 2-4 个可点的选项；字段不存在时 unsupported=true 并说明缺什么。",
            "parameters": {"type": "object", "properties": {
                "question": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}},
                "unsupported": {"type": "boolean"}}, "required": ["question"]}}})
    return specs


def run_tool(cat: Catalog, name: str, args: dict):
    if name == "search_dictionary":
        return search_dictionary(cat, args.get("query", ""))
    if name == "get_metric_definition":
        return get_metric_definition(cat, args.get("name", ""))
    if name == "estimate_count":
        return estimate_count(cat, args.get("rule", {}))
    return {"error": f"未知工具 {name}"}


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False)


def sql_preview(rule: dict, cat: Catalog) -> str:
    return compile_rule(rule, cat)
