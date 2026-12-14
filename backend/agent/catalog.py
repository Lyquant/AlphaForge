"""What each module's assistant is allowed to do.

The catalog is the single list of tools: the Settings UI renders it as
checkboxes, an agent definition stores the enabled names, and the turn loop
only ever exposes the intersection. Adding a tool means adding it here, to the
builder in `assistant.py`, and to a default agent definition — a test asserts
the three agree.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ToolInfo:
    name: str
    label: str
    description: str
    scope_kind: str  # "strategy" | "chart" | "draft" | "any"
    group: str  # "read" | "write" | "data" | "memory"


TOOLS: tuple[ToolInfo, ...] = (
    # Strategy workbench
    ToolInfo("get_strategy", "读取策略", "读取当前策略的定义、代码与参数", "strategy", "read"),
    ToolInfo("list_versions", "列出版本", "列出已保存的源码版本", "strategy", "read"),
    ToolInfo("get_version", "读取版本", "读取某一个源码版本", "strategy", "read"),
    ToolInfo(
        "read_source",
        "读取源码",
        "分块读取当前版本或历史版本的完整源码",
        "strategy",
        "read",
    ),
    ToolInfo(
        "edit_source",
        "局部修改",
        "对当前代码做精确替换并保存新版本（适合长文件）",
        "strategy",
        "write",
    ),
    ToolInfo("save_source", "保存新版本", "修改代码/表达式/参数并追加一个新版本", "strategy", "write"),
    ToolInfo("run_backtest", "跑回测", "用当前版本排队一次回测", "strategy", "write"),
    ToolInfo("run_sweep", "参数扫描", "按参数网格排队多次回测", "strategy", "write"),
    ToolInfo("list_runs", "查看回测", "列出回测及其指标", "strategy", "read"),
    ToolInfo("get_run", "读取回测", "读取单次回测的指标、净值与成交", "strategy", "read"),
    ToolInfo(
        "get_batch",
        "读取扫描",
        "列出一组参数扫描的全部回测：每组的参数与指标，可按指标排序",
        "strategy",
        "read",
    ),
    ToolInfo(
        "compare_runs",
        "对比回测",
        "对比 2-5 次回测，给出与第一个的指标差值",
        "strategy",
        "read",
    ),
    ToolInfo("job_status", "查询任务", "查询任务状态", "strategy", "read"),
    ToolInfo("wait_job", "等待任务", "阻塞等待任务完成（最多 120 秒）", "strategy", "read"),
    ToolInfo("preview_holdings", "预览持仓", "当前版本在最新一根 K 线上的持仓", "strategy", "read"),
    ToolInfo("list_markets", "查看市场", "市场、股票池与周期", "strategy", "data"),
    ToolInfo("note", "记录笔记", "往策略的活动日志里写一条", "strategy", "write"),
    ToolInfo("read_contract", "编写契约", "策略代码的 API 契约（入口、context、可用函数）", "strategy", "code"),
    ToolInfo("list_templates", "策略模板", "内置的可运行模板及其代码", "strategy", "code"),
    ToolInfo("check_code", "代码检查", "编译 + 规范体检一段策略代码（不保存）", "strategy", "code"),
    # New-strategy session: the interview collects a definition, then one write.
    ToolInfo(
        "get_market_catalog",
        "市场目录",
        "可用的品种（市场）、标的池、周期及其状态",
        "draft",
        "data",
    ),
    ToolInfo("list_factor_pools", "因子池列表", "可选因子池及其范围", "draft", "data"),
    ToolInfo(
        "create_strategy",
        "创建策略",
        "要素齐全后创建策略，返回 strategy_id（此后这个会话就是该策略的会话）",
        "draft",
        "write",
    ),
    # Chart tab
    ToolInfo("get_bars", "读取 K 线", "读取当前标的的复权 K 线与统计", "chart", "read"),
    ToolInfo("get_indicator", "计算指标", "为当前标的计算一个指标", "chart", "read"),
    ToolInfo("list_indicators", "指标库", "内置指标及其参数", "chart", "read"),
    ToolInfo("get_quote", "实时报价", "当前标的的最新报价", "chart", "data"),
    ToolInfo("get_coverage", "数据覆盖", "已存储的 K 线数量与起止日期", "chart", "data"),
    ToolInfo(
        "chart_action",
        "调整图表",
        "在图表上添加/移除指标、切换区间、对比标的、因子与复权模式",
        "chart",
        "write",
    ),
    # Analysis and knowledge are available to both modules.
    ToolInfo("analyze_series", "序列分析", "对一段行情计算收益、波动、回撤、分位数与相关性", "any", "data"),
    ToolInfo("search_knowledge", "检索资料", "检索本项目上传的研究笔记与文档", "any", "data"),
    # Both
    ToolInfo("search_instruments", "搜索标的", "按代码或名称搜索标的", "any", "data"),
    # Skills and the web: available to every module
    ToolInfo("list_skills", "技能库", "列出这个 agent 可加载的技能", "any", "skill"),
    ToolInfo("use_skill", "加载技能", "加载一个技能的完整说明", "any", "skill"),
    ToolInfo(
        "propose_skill",
        "提议技能",
        "把一段可复用的工作流提议为新技能，等待审批后进入技能库",
        "any",
        "skill",
    ),
    ToolInfo(
        "search_sessions",
        "检索历史会话",
        "在自己的历史会话里检索做过的研究、结论和代码",
        "any",
        "data",
    ),
    ToolInfo("web_search", "网络搜索", "搜索公开资料，返回标题/链接/摘要", "any", "data"),
    ToolInfo("fetch_url", "抓取网页", "读取一个网页的正文（只允许公网地址）", "any", "data"),
    # Memory (every project has one)
    ToolInfo("remember", "记住", "把一条结论写进这个项目的记忆", "any", "memory"),
    ToolInfo("recall", "回忆", "按关键词检索这个项目的记忆", "any", "memory"),
    ToolInfo("forget", "忘记", "删除一条记忆", "any", "memory"),
)

BY_NAME = {tool.name: tool for tool in TOOLS}


def for_scope(kind: str) -> list[ToolInfo]:
    return [tool for tool in TOOLS if tool.scope_kind in (kind, "any")]


def names(kind: str) -> list[str]:
    return [tool.name for tool in for_scope(kind)]


def memory_tools() -> list[str]:
    return [tool.name for tool in TOOLS if tool.group == "memory"]


def skill_tools() -> list[str]:
    return [tool.name for tool in TOOLS if tool.group == "skill"]


def get(name: str) -> ToolInfo | None:
    return BY_NAME.get(name)


def as_dicts() -> list[dict]:
    return [
        {
            "name": tool.name,
            "label": tool.label,
            "description": tool.description,
            "scope_kind": tool.scope_kind,
            "group": tool.group,
        }
        for tool in TOOLS
    ]


__all__ = [
    "BY_NAME",
    "TOOLS",
    "ToolInfo",
    "as_dicts",
    "for_scope",
    "get",
    "memory_tools",
    "names",
    "skill_tools",
]
