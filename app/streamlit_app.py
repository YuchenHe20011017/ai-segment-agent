"""AI 营销助手（公开版）：仿营销云圈人页面里的“AI 起草”。

运行：streamlit run app/streamlit_app.py
数据全部虚构。
"""
from __future__ import annotations

import copy
import json
import os
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.rules import BRANDS, compile_rule, explain, load_catalog, run_rule, validate  # noqa: E402

# 部署环境里没有数据库时，按固定种子现场生成（1 秒内，结果与本地一致）
if not all((ROOT / "data" / f"{b}.db").exists() for b in BRANDS):
    import subprocess
    subprocess.run([sys.executable, str(ROOT / "data" / "generate.py")], check=True)

APP = ROOT / "app"
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
SESSION_LIMIT = 15  # 每个访问者最多调用大模型的次数

st.set_page_config(page_title="AI 起草 · 人群圈选", layout="wide")
st.markdown("""
<style>
:root { --mint:#b8f5d0; --ink:#111; --muted:#666; --line:#e6e6e6; }
.block-container { padding-top: 1.6rem; max-width: 1180px; }
h1, h2, h3 { letter-spacing: -0.01em; }
.cond { border:1px solid var(--line); border-radius:10px; padding:10px 14px; margin-bottom:8px; background:#fff; }
[data-testid='stBaseButton-secondary'] p { white-space: nowrap; }
.cond b { font-weight:600; }
.cond .basis { color:var(--muted); font-size:0.86rem; margin-top:2px; }
.cond.d1 { margin-left:22px; }
.tag { display:inline-block; font-size:0.78rem; padding:1px 8px; border-radius:99px; background:var(--mint); color:#0b3d22; margin-right:6px; }
.tag.grey { background:#eee; color:#444; }
.note { background:#f6f7f6; border-radius:10px; padding:10px 14px; color:#333; font-size:0.9rem; }
.big { font-size:2rem; font-weight:700; line-height:1.1; }
.small { color:var(--muted); font-size:0.85rem; }
@media (prefers-color-scheme: dark) {
  .cond { background:transparent; border-color:#333; } .note { background:#1d1f1e; color:#ddd; }
  .tag { background:#12402a; color:#c9f7da; } .tag.grey { background:#333; color:#ccc; }
}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------- 公共
@st.cache_resource
def catalog(brand: str):
    return load_catalog(brand)


@st.cache_data
def examples() -> dict:
    p = APP / "examples.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


@st.cache_data
def demo_logs() -> list[dict]:
    p = APP / "demo_logs.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def has_key() -> bool:
    try:
        for k in ("LLM_API_KEY", "DEEPSEEK_API_KEY"):
            if k in st.secrets:
                os.environ.setdefault(k, st.secrets[k])
    except Exception:  # noqa: BLE001  没有 secrets 文件时忽略
        pass
    if os.environ.get("LLM_API_KEY") or os.environ.get("DEEPSEEK_API_KEY"):
        return True
    return (ROOT / ".env").exists()


ss = st.session_state
ss.setdefault("brand", "beauty")
ss.setdefault("calls", 0)
ss.setdefault("saved", {b: [] for b in BRANDS})
ss.setdefault("session_logs", [])

BRAND_NAMES = {b: catalog(b).brand["brand"] for b in BRANDS}
with st.sidebar:
    st.markdown("### 营销云 · 演示租户")
    ss.brand = st.selectbox("品牌", BRANDS, format_func=lambda b: BRAND_NAMES[b], index=BRANDS.index(ss.brand))
    st.caption("两个品牌的字段相同，口径不同。比如“高价值”：美妆按近 180 天消费前 20%，服饰按金卡和黑卡。")


def log(entry: dict):
    entry = {"time": datetime.now().strftime("%Y-%m-%d %H:%M"), "brand": ss.brand, **entry}
    ss.session_logs.append(entry)
    with open(LOGS / "requests.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def run_draft(query: str, dialog: list | None = None):
    key = f"{ss.brand}|{query}"
    if not dialog and key in examples():
        res = copy.deepcopy(examples()[key])
        res["cached"] = True
    else:
        if not has_key():
            st.error("当前环境没有配置大模型 Key，只能使用上方的示例。")
            return
        if ss.calls >= SESSION_LIMIT:
            st.warning(f"每位访问者最多调用 {SESSION_LIMIT} 次大模型。示例按钮不受限制。")
            return
        from agent.graph import draft
        with st.spinner("AI 正在起草（查字段、查口径、检查规则）…"):
            try:
                res = draft(query, ss.brand, version="v4", dialog=dialog)
            except Exception as e:  # noqa: BLE001
                st.error(f"调用失败：{e}")
                return
        ss.calls += 1
        res.pop("members", None)
    ss.query = query
    ss.result_brand = ss.brand
    ss.dialog = dialog or []
    ss.result = res
    ss.rule = copy.deepcopy(res.get("rule")) if res.get("rule") else None
    ss.original_rule = copy.deepcopy(ss.rule)
    log({"event": "draft", "query": query, "status": res.get("status"), "source": res.get("source"),
         "cached": res.get("cached", False), "seconds": res.get("seconds")})


def count_changes(a: dict | None, b: dict | None) -> int:
    if not a or not b:
        return 0
    ca = [json.dumps(c, sort_keys=True, ensure_ascii=False) for c in a.get("conditions", [])]
    cb = [json.dumps(c, sort_keys=True, ensure_ascii=False) for c in b.get("conditions", [])]
    n = len(set(ca) ^ set(cb))
    return n + (a.get("logic") != b.get("logic"))


# ---------------------------------------------------------------- 页面：人群圈选
def page_segment():
    cat = catalog(ss.brand)
    st.markdown(f"## 人群圈选 <span class='tag grey'>{BRAND_NAMES[ss.brand]}</span>", unsafe_allow_html=True)
    if ss.get("flash"):
        st.success(ss.pop("flash"))
    left, main = st.columns([1, 3.6], gap="medium")

    with left:
        st.markdown("**已保存的人群**")
        preset = {"beauty": ["本月生日会员", "沉睡会员", "高价值会员"], "apparel": ["新客", "高价值会员", "上周加购未下单"]}[ss.brand]
        for n in preset:
            st.markdown(f"<div class='small'>· {n}</div>", unsafe_allow_html=True)
        for item in ss.saved[ss.brand]:
            st.markdown(f"<div class='small'>· {item['name']} <span class='tag'>AI 起草</span></div>", unsafe_allow_html=True)
        st.markdown("&nbsp;")
        st.caption("仿营销云的演示页面，数据全部虚构。模型只看字段说明和口径，看不到会员数据。")

    with main:
        st.markdown("#### AI 起草")
        q = st.text_input("用一句话描述你想找的人", key="q_input", placeholder="例如：上个月领了券没用、这周又来看过券能用的商品的人", label_visibility="collapsed")
        c1, c2 = st.columns([1, 5])
        if c1.button("起草", type="primary", use_container_width=True) and q.strip():
            run_draft(q.strip())
        c2.caption(f"示例（提前跑好，不消耗额度）· 已调用大模型 {ss.calls}/{SESSION_LIMIT} 次")
        exs = [k.split("|", 1)[1] for k in examples() if k.startswith(ss.brand + "|")]
        cols = st.columns(2)
        for i, e in enumerate(exs):
            if cols[i % 2].button(e, key=f"ex{i}", use_container_width=True):
                run_draft(e)

        res = ss.get("result")
        if not res or ss.get("result_brand") != ss.brand:
            return
        st.divider()
        st.markdown(f"<b>运营说：</b>{ss.query}", unsafe_allow_html=True)
        src = res.get("source") or ""
        tags = f"<span class='tag'>{'模板' if src.startswith('模板') else 'Agent'}</span>"
        if res.get("cached"):
            tags += "<span class='tag grey'>示例缓存</span>"
        if res.get("seconds") is not None:
            tags += f"<span class='tag grey'>{res['seconds']} 秒</span>"
        st.markdown(tags + (f"<span class='small'>{src}</span>" if src.startswith("模板") else ""), unsafe_allow_html=True)

        if res.get("status") == "clarify":
            cl = res["clarify"] or {}
            st.markdown("#### 需要你确认一下")
            if cl.get("unsupported"):
                st.markdown("<span class='tag grey'>字典里没有需要的字段</span>", unsafe_allow_html=True)
            st.write(cl.get("question", ""))
            opts = cl.get("options") or []
            ocols = st.columns(max(1, min(len(opts), 2)))
            for i, o in enumerate(opts):
                if ocols[i % len(ocols)].button(o, key=f"opt{i}", use_container_width=True):
                    if cl.get("fallback"):
                        st.info("已转为手工配置：请在规则编辑器中从模板开始。")
                    else:
                        run_draft(ss.query, dialog=ss.dialog + [{"role": "assistant", "content": cl.get("question", "")},
                                                               {"role": "user", "content": o}])
                        st.rerun()
            other = st.text_input("或者直接补充说明", key="clar_other")
            if st.button("补充后重新起草") and other.strip():
                run_draft(ss.query, dialog=ss.dialog + [{"role": "assistant", "content": cl.get("question", "")},
                                                       {"role": "user", "content": other.strip()}])
                st.rerun()
            return

        if res.get("status") not in ("ok", "template") or not ss.get("rule"):
            st.error("没能生成规则：" + "；".join(res.get("errors") or ["未知原因"]))
            return

        render_rule_editor(cat)


def render_rule_editor(cat):
    rule = ss.rule
    errs = validate(rule, cat)
    st.markdown("#### 规则编辑器")
    logic = st.radio("条件之间", ["and", "or"], index=0 if rule.get("logic", "and") == "and" else 1, horizontal=True,
                     format_func=lambda x: "满足全部（且）" if x == "and" else "满足任一（或）", key=f"logic_{id(rule)}")
    if logic != rule.get("logic", "and"):
        rule["logic"] = logic
        st.rerun()
    if errs:
        st.error("规则检查不通过：" + "；".join(errs))
    else:
        ex = explain(rule, cat)
        idx = 0
        for i, c in enumerate(rule["conditions"]):
            items = [ex[idx]]
            idx += 1
            if c.get("kind") == "group":
                items += ex[idx: idx + len(c["conditions"])]
                idx += len(c["conditions"])
            a, b = st.columns([5, 1], vertical_alignment="center")
            html = ""
            for it in items:
                basis = f"<div class='basis'>依据：{it['basis']}</div>" if it.get("basis") else ""
                html += f"<div class='cond d{it['depth']}'><b>{it['text']}</b>{basis}</div>"
            a.markdown(html, unsafe_allow_html=True)
            if b.button("删除", key=f"del{i}_{len(rule['conditions'])}", help="删除这个条件", use_container_width=True):
                rule["conditions"].pop(i)
                st.rerun()

    if ss.result.get("assumptions"):
        with st.expander("AI 的理解（时间、口径怎么算的）", expanded=True):
            for a in ss.result["assumptions"]:
                st.markdown(f"- {a}")

    with st.expander("直接编辑规则（JSON）"):
        txt = st.text_area("规则", json.dumps(rule, ensure_ascii=False, indent=1), height=220, label_visibility="collapsed")
        if st.button("应用修改"):
            try:
                ss.rule = json.loads(txt)
                st.rerun()
            except json.JSONDecodeError as e:
                st.error(f"JSON 格式不对：{e}")

    if errs:
        return
    ids = run_rule(rule, cat)
    c1, c2 = st.columns([1, 2.4])
    with c1:
        st.markdown(f"<div class='small'>预估人数</div><div class='big'>{len(ids):,}</div>", unsafe_allow_html=True)
        st.caption(f"占全部会员 {len(ids) / total_members(cat.key):.1%}")
        if ss.result.get("warning") or not ids:
            st.warning("圈出 0 人。可能有条件互相矛盾，请检查依据里的口径。")
    with c2:
        st.markdown("<div class='small'>样例会员（随机 5 位，编号已脱敏）</div>", unsafe_allow_html=True)
        st.dataframe(sample_members(cat, ids), hide_index=True, use_container_width=True)

    with st.expander("程序生成的 SQL（口径由程序套用，不是模型写的）"):
        st.code(compile_rule(rule, cat), language="sql")
    if ss.result.get("tool_trace"):
        with st.expander("Agent 调用了哪些工具"):
            for t in ss.result["tool_trace"]:
                st.markdown(f"- `{t['tool']}` {json.dumps(t['args'], ensure_ascii=False)[:160]}")

    n_changes = count_changes(ss.original_rule, rule)
    st.markdown("&nbsp;")
    s1, s2, s3 = st.columns([2.2, 1, 1])
    name = s1.text_input("人群名称", value=ss.query[:20], label_visibility="collapsed")
    if s2.button("保存人群", type="primary", use_container_width=True):
        outcome = "直接保存" if n_changes == 0 else ("改 1 处后保存" if n_changes == 1 else "改多处后保存")
        ss.saved[ss.brand].append({"name": name, "rule": rule, "count": len(ids)})
        log({"event": "save", "query": ss.query, "outcome": outcome, "changes": n_changes, "count": len(ids)})
        ss.flash = f"已保存“{name}”，{len(ids):,} 人。{outcome}。"
        ss.result = None
        st.rerun()
    if s3.button("放弃", use_container_width=True):
        log({"event": "abandon", "query": ss.query})
        ss.result = None
        st.rerun()
    if n_changes:
        st.caption(f"你改动了 {n_changes} 处，保存时会记进日志，用来改进下一版。")


@st.cache_data
def total_members(brand: str) -> int:
    with catalog(brand).connect() as con:
        return con.execute("SELECT COUNT(*) FROM members").fetchone()[0]


def sample_members(cat, ids: set) -> pd.DataFrame:
    if not ids:
        return pd.DataFrame()
    pick = sorted(ids)[:: max(1, len(ids) // 5)][:5]
    q = ("SELECT member_id, city, member_level, register_channel, "
         "(SELECT MAX(pay_time) FROM orders o WHERE o.member_id = m.member_id) AS last_pay "
         f"FROM members m WHERE member_id IN ({','.join('?' * len(pick))})")
    with cat.connect() as con:
        rows = con.execute(q, pick).fetchall()
    df = pd.DataFrame(rows, columns=["会员", "城市", "等级", "注册渠道", "最近购买"])
    df["会员"] = df["会员"].str[:2] + "***" + df["会员"].str[-1:]
    return df


# ---------------------------------------------------------------- 页面：口径管理
def page_metrics():
    cat = catalog(ss.brand)
    b = cat.brand
    st.markdown(f"## 字典和口径 <span class='tag grey'>{b['brand']} · 口径版本 {b['version']}</span>", unsafe_allow_html=True)
    st.caption("每个品牌一套口径。AI 起草时按意思检索这里的内容；规则转 SQL 时由程序套用，所以同一个指标只有一种算法。")
    st.markdown("#### 业务说法")
    st.table(pd.DataFrame([{"说法": k, "本品牌定义": v["description"]} for k, v in b["terms"].items()]).set_index("说法"))
    st.markdown("#### 指标口径")
    st.markdown(f"<div class='note'>有效订单：{b['valid_order']['description']}</div>", unsafe_allow_html=True)
    rows = [{"指标": f"{cat.metrics[k]['label']}（{k}）", "口径": v["description"]} for k, v in b["metric_sql"].items()]
    rows += [{"指标": "距上次购买天数（days_since_last_purchase）", "口径": "今天减去最近一笔有效订单的日期；从没买过的人不在范围内"}]
    st.table(pd.DataFrame(rows).set_index("指标"))
    st.markdown("#### 口径版本记录")
    st.dataframe(pd.DataFrame(b["changelog"]).rename(columns={"version": "版本", "date": "日期", "change": "改动"}),
                 hide_index=True, use_container_width=True)
    st.markdown("#### 标签字典")
    rows = [{"字段": k, "名称": v["label"], "类型": v["type"], "可选值": "、".join(map(str, v.get("values", []))), "说明": v.get("note", "")}
            for k, v in cat.attributes.items()]
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    with st.expander("模型实际看到的说明（不含任何会员数据）"):
        st.code(cat.describe(), language="text")


# ---------------------------------------------------------------- 页面：使用日志
def page_logs():
    st.markdown("## 使用日志")
    st.caption("每次起草、保存、放弃都会记录：用了模板还是 Agent、是否追问、运营改了几处。运营改过的规则每周审一次，合格的补进测试集。")
    st.markdown("#### 本次访问")
    if ss.session_logs:
        st.dataframe(pd.DataFrame(ss.session_logs), hide_index=True, use_container_width=True)
    else:
        st.caption("还没有记录。去“人群圈选”页试一下。")
    st.markdown("#### 灰度 4 周日志 <span class='tag grey'>示例数据</span>", unsafe_allow_html=True)
    df = pd.DataFrame([r for r in demo_logs() if r["source"] != "manual_before"])
    if not df.empty:
        df["brand"] = df["brand"].map(BRAND_NAMES)
        df["changes"] = df["changes"].map(lambda x: "、".join(x) if x else "")
        st.dataframe(df.rename(columns={"time": "时间", "brand": "品牌", "source": "来源", "clarified": "追问过", "complex": "复杂需求",
                                        "outcome": "结果", "changes": "改了什么", "minutes": "耗时（分钟）"}),
                     hide_index=True, use_container_width=True, height=380)


# ---------------------------------------------------------------- 页面：效果
def page_effect():
    st.markdown("## 上线效果怎么看 <span class='tag grey'>示例数据</span>", unsafe_allow_html=True)
    st.markdown("<div class='note'>公开版没有真实客户，这一页用模拟的 4 周日志演示指标的定义和算法。真实灰度结果见简历和面试说明。</div>", unsafe_allow_html=True)
    logs = demo_logs()
    ai = [r for r in logs if r["source"] != "manual_before"]
    man = [r for r in logs if r["source"] == "manual_before"]
    adopted = [r for r in ai if r["outcome"] in ("直接保存", "改 1 处后保存")]
    c = st.columns(4)
    c[0].metric("采纳率", f"{len(adopted) / len(ai):.0%}", help="生成后直接保存，或只改 1 个条件就保存")
    c[1].metric("配置耗时中位数", f"{median(r['minutes'] for r in ai if r['minutes']):.0f} 分钟",
                help="从点开“AI 起草”到保存；对比灰度前 4 周手工拼条件的同类人群")
    c[1].caption(f"灰度前手工拼条件：{median(r['minutes'] for r in man):.0f} 分钟")
    c[2].metric("走模板的比例", f"{sum(r['source'] == 'template' for r in ai) / len(ai):.0%}")
    c[3].metric("追问过的比例", f"{sum(r.get('clarified', False) for r in ai) / len(ai):.0%}")
    st.markdown("#### 结果分布")
    oc = Counter(r["outcome"] for r in ai)
    st.bar_chart(pd.DataFrame({"次数": oc}).reindex(["直接保存", "改 1 处后保存", "改多处后保存", "放弃，转手工"]), horizontal=True, color="#1f7a4d", sort=False)
    st.markdown("#### 运营最常改什么")
    ch = Counter(x for r in ai for x in r["changes"])
    st.bar_chart(pd.DataFrame({"次数": ch}), horizontal=True, color="#1f7a4d", sort="-次数")
    st.markdown("#### 复杂需求的采纳率明显更低")
    for flag, label in ((False, "普通需求"), (True, "复杂需求（三个以上条件、混着“或”）")):
        sub = [r for r in ai if r["complex"] == flag]
        st.markdown(f"- {label}：{sum(r['outcome'] in ('直接保存', '改 1 处后保存') for r in sub) / len(sub):.0%}")


# ---------------------------------------------------------------- 页面：评测
def page_eval():
    st.markdown("## 评测")
    st.markdown("""<div class='note'>120 条测试题按 5 类需求和 3 类边界情况编写，标准答案由人手写成规则。
把模型的规则和标准答案都在测试库里执行，圈出的会员完全一致才算对；边界题必须追问，硬出结果算错。
盲测 30 条在 v4 定版后才写，只跑一次。</div>""", unsafe_allow_html=True)
    res_dir = ROOT / "eval" / "results"
    rows = []
    for v in ("v1", "v2", "v3", "v4"):
        p = res_dir / f"main_{v}.jsonl"
        if not p.exists():
            continue
        data = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
        nb = [r for r in data if not r["type"].startswith("边界")]
        b = res_dir / f"blind_{v}.jsonl"
        blind = [json.loads(x) for x in b.read_text(encoding="utf-8").splitlines()] if b.exists() else []
        rows.append({"版本": v, "做法": {"v1": "把表结构给模型，直接写 SQL", "v2": "改成输出规则，程序检查后转 SQL",
                                       "v3": "加入字典和口径检索", "v4": "时间说法统一规则，说不清必须追问"}[v],
                     "120 条": f"{sum(r['correct'] for r in data) / len(data):.0%}",
                     "不含边界题": f"{sum(r['correct'] for r in nb) / len(nb):.0%}",
                     "盲测 30 条": f"{sum(r['correct'] for r in blind) / len(blind):.0%}" if blind else "—"})
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    st.caption("v1–v3 没有追问能力，20 道边界题必然判错，所以另列“不含边界题”。v4 的 120 条成绩包含看过错题后加的通用规则，可信的是盲测。")
    p = res_dir / "main_v1.jsonl"
    if p.exists():
        st.markdown("#### v1 直接写 SQL 时的典型错误")
        data = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
        pick = [r for r in data if not r["correct"] and r.get("sql") and r["type"] in ("价值分层", "排除和对比")][:4]
        for r in pick:
            with st.expander(f"{r['query']}　模型 {r['count']} 人 / 标准 {r['gold_count']} 人"):
                st.code(r["sql"], language="sql")


pg = st.navigation([st.Page(page_segment, title="人群圈选", default=True), st.Page(page_metrics, title="字典和口径"),
                    st.Page(page_logs, title="使用日志"), st.Page(page_effect, title="上线效果"), st.Page(page_eval, title="评测")])
pg.run()
