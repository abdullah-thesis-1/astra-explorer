"""Rule-based query-type classifier (free, no API calls), for English and Chinese questions.

classify(question, dataset) -> {"type": "...", "family": "...", "language": "en"|"zh"}

The 20 types match the website's Query types page. Rules are checked in a fixed order, most specific first,
so "By how much did enrolment decline?" is a Difference, not a Lookup.
"""

import re

TYPES = [
    # (type, family)
    ("Lookup", "Lookup"),
    ("Hierarchical lookup", "Lookup"),
    ("List / retrieval", "Lookup"),
    ("Comparison", "Comparison"),
    ("Superlative", "Comparison"),
    ("Ranking / top-k", "Comparison"),
    ("Sum", "Aggregation"),
    ("Average", "Aggregation"),
    ("Count", "Aggregation"),
    ("Difference", "Arithmetic"),
    ("Ratio / percent", "Arithmetic"),
    ("Percent change", "Arithmetic"),
    ("Conditional filter", "Comparison"),
    ("Yes / no", "Verification"),
    ("Trend", "Other"),
    ("Units and scale", "Arithmetic"),
    ("Multi-step", "Arithmetic"),
    ("Structure", "Lookup"),
    ("Multi-table join", "Other"),
    ("Unanswerable", "Other"),
]
FAMILY = dict(TYPES)

_CJK = re.compile(r"[一-鿿]")


def _any(text, words):
    return any(w in text for w in words)


def _re(text, pattern):
    return re.search(pattern, text) is not None


def language(question: str) -> str:
    return "zh" if _CJK.search(question or "") else "en"


def classify(question: str, dataset: str = "") -> dict:
    q = (question or "").strip()
    lang = language(q)
    t = q.lower()
    qtype = _classify_zh(q) if lang == "zh" else _classify_en(t)
    if dataset == "mmqa" and qtype in ("Lookup", "Hierarchical lookup"):
        qtype = "Multi-table join"
    return {"type": qtype, "family": FAMILY[qtype], "language": lang}


CHANGE_WORDS = ("change", "increase", "decrease", "growth", "grow", "grew", "drop", "dropped", "rise", "rose",
                "fell", "fall", "decline", "declined", "reduction", "gain")
COND_WORDS = r"(more than|less than|fewer than|greater than|at least|at most|above|below|over|under|exceed|higher than|lower than)"


def _classify_en(t: str) -> str:
    n_ops = sum(bool(_re(t, p)) for p in (r"\b(total|sum|combined)\b", r"\b(average|mean)\b", r"\b(difference|more|less|fewer)\b",
                                          r"\b(percent|percentage|ratio|proportion|share)\b", COND_WORDS))
    if _re(t, r"\bor\b") and _re(t, r"\b(more|less|fewer|higher|lower|greater|larger|bigger|smaller|better|worse)\b") \
            and not t.startswith("true or false"):
        return "Comparison"
    if _re(t, r"^(is|are|was|were|did|does|do|has|have|had|can|could|will|would|should)\b") or t.startswith("true or false"):
        return "Yes / no"
    if _re(t, r"\b(trend|over time|over the years|pattern)\b") or _re(t, r"how did .+ (change|evolve|develop)"):
        return "Trend"
    if _re(t, r"\b(percent|percentage|%)\b|%") and _re(t, r"\b(" + "|".join(CHANGE_WORDS) + r")"):
        return "Percent change"
    if _re(t, r"\b(percent|percentage|proportion|ratio|share|fraction|rate of)\b|%"):
        # "what percentage of X reported Y?" usually reads a stored percentage: a lookup, not a calculation
        if _re(t, r"^(what|which)\b.{0,40}\b(percent|percentage|proportion|share)\b") and not _re(
                t, r"\b(total|sum|average|mean|combined|difference|ratio of|divided|compared|than)\b"):
            return "Lookup"
        return "Ratio / percent"
    if _re(t, r"\b(difference|how much (more|less|higher|lower|bigger|smaller)|how many (more|fewer|less)|by how (much|many)|gap between)\b"):
        return "Difference"
    if n_ops >= 2 and _re(t, r"\b(total|sum|average|mean)\b") and _re(t, COND_WORDS):
        return "Multi-step"
    if _re(t, r"\b(average|mean|avg)\b"):
        return "Average"
    if _re(t, r"^how many\b") and _re(t, COND_WORDS) and not _re(t, r"\bhow many (more|fewer|less)\b"):
        return "Count"
    if _re(t, r"^(how many|how much|what (was|is|were) the total)\b") and _re(t, r"\b(19|20)\d{2}\b.*\band\b.*\b(19|20)\d{2}\b"):
        return "Sum"
    if _re(t, r"\b(top \d+|top (two|three|four|five)|rank(ed|ing)?|second (highest|largest|most|lowest)|third)\b"):
        return "Ranking / top-k"
    t_sup = re.sub(r"\bat (least|most)\b", "", t)
    if _re(t_sup, r"\b(highest|lowest|most|least|largest|smallest|maximum|minimum|max|min|biggest|best|worst|greatest|fewest|peak)\b"):
        return "Superlative"
    if _re(t, r"\b(total|sum|combined|altogether|in all|overall)\b") or _re(t, r"\bboth\b.+\band\b"):
        return "Sum"
    if _re(t, r"^how many\b") and _re(t, COND_WORDS + r"|\b(with|where|that|which had|whose)\b"):
        return "Count"
    if _re(t, r"\b(number of|count)\b") and not _re(t, r"\bwhat (is|was) the number of\b.+\bin\b"):
        return "Count"
    if _re(t, r"\b(compare|compared|versus|vs\.?)\b") or (_re(t, r"\bor\b") and _re(t, r"\b(more|less|higher|lower|greater|larger|bigger|smaller|better)\b")):
        return "Comparison"
    if _re(t, r"^(which|what|list|name)\b") and _re(t, COND_WORDS):
        return "Conditional filter"
    if _re(t, r"\b(list|name all|what are all|which .+ all|enumerate)\b") or _re(t, r"^(which|what) \w+ (are|were)\b"):
        return "List / retrieval"
    if _re(t, r"\bwhat (columns|categories|statistics|stats|fields|items|sub-?categories)\b") and _re(t, r"\b(under|included|listed|recorded)\b"):
        return "Structure"
    if _re(t, r"\bin (thousands|millions|billions)\b"):
        return "Units and scale"
    constraints = len(re.findall(r"\b(19|20)\d{2}\b", t)) + len(re.findall(r"\b(in|for|of|at|from|under|among)\b", t))
    return "Hierarchical lookup" if constraints >= 3 else "Lookup"


def _classify_zh(q: str) -> str:
    if _any(q, ("是否", "是不是", "有没有", "对吗", "吗？", "吗?")) or q.endswith("吗"):
        return "Yes / no"
    if _any(q, ("趋势", "走势", "变化情况", "如何变化")):
        return "Trend"
    if _any(q, ("增长率", "增幅", "降幅", "变化率", "同比", "环比")):
        return "Percent change"
    if _any(q, ("占比", "比例", "百分比", "比率", "比重", "%")):
        return "Ratio / percent"
    if _any(q, ("相差", "差额", "差多少", "多多少", "少多少", "差值", "高出", "低多少", "减少了多少", "增加了多少")):
        return "Difference"
    if "平均" in q:
        return "Average"
    if _re(q, r"(前[0-9一二三四五]+|排名|第二|第三)"):
        return "Ranking / top-k"
    if _any(q, ("最高", "最低", "最大", "最小", "最多", "最少", "最长", "最短", "最早", "最晚")):
        return "Superlative"
    if _any(q, ("总和", "合计", "总计", "一共", "总共", "之和", "总额", "总数", "累计")):
        return "Sum"
    if _re(q, r"(有多少|多少)(个|家|条|笔|项|名|种|人|份|次|位|家公司)") or _any(q, ("几个", "几家", "几种", "数量")) \
            or ("有多少" in q and not _any(q, ("多少钱", "金额", "多少元", "余额"))):
        return "Count"
    if _re(q, r"(大于|小于|超过|低于|高于|不少于|不超过|以上|以下)") and _any(q, ("哪些", "列出", "哪")):
        return "Conditional filter"
    if _any(q, ("比较", "哪个更", "哪一个更", "谁更", "较高", "较低")) or _re(q, r"比.{1,12}(多|少|高|低|大|小)"):
        return "Comparison"
    if _any(q, ("列出", "哪些", "所有", "分别")):
        return "List / retrieval"
    if _any(q, ("包含哪些项目", "有哪些项目", "哪些类别", "哪些字段")):
        return "Structure"
    if _any(q, ("万元", "亿元", "千元")):
        return "Units and scale"
    return "Lookup"
