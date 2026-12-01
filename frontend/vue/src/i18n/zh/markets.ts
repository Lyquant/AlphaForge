export const zh: Record<string, string> = {
  'New chart': '新建图表',
  'Close chart': '关闭图表',
  'Instrument availability; panel integrity lives in Settings → Data → Data quality': '标的可用性；数据完整性见 设置 → 数据 → 数据质量',
  'Tradable symbols and stored bars per market; panel integrity lives in Settings → Data → Data quality': '各市场可交易标的与已存储K线；数据完整性见 设置 → 数据 → 数据质量',
  'Tradable symbols and stored bars per market': '各市场可交易标的与已存储K线',
  'Instrument coverage': '标的覆盖',
  'Select a symbol in Explore first': '请先在探索页选择一个标的',
  '{n} symbols in this market': '该市场 {n} 个标的',
  'Back-adjusted daily close': '前复权日收盘价',
  'Close (adj.)': '收盘（复权）',
  'Rank the universe by a factor or expression': '按因子或表达式对股票池排序',
  'Stored bars and universes per market': '各市场已存储的K线与股票池',
  'Symbols you want to revisit': '想再次查看的标的',
  'Symbol search · K-line and volume': '代码搜索 · K线与成交量',
  'code or name': '代码或名称',
  'Amount': '成交额',
  'Close': '收盘价',
  'Rank': '排名',
  'Signal': '信号值',
  'adjusted prices': '复权价格',
  '{n} shown / {total} eligible · {universe} in universe': '显示 {n} / 共 {total} 个 · 股票池 {universe} 个',
  'Set an expression or factor and run the screen.': '设置表达式或因子后运行筛选。',
  'No symbols matched.': '没有符合条件的标的。',
  'Could not run the screener': '无法运行筛选',
  'Screening…': '筛选中…',
  'Run screen': '运行筛选',
  'Min amount': '最小成交额',
  'Top N': '前 N 名',
  'Lowest first': '从低到高',
  'Highest first': '从高到低',
  'Direction': '方向',
  '— expression above —': '— 使用上方表达式 —',
  'Or use a registered factor': '或使用已注册因子',
  'Expression': '表达式',
  'Universe': '股票池',
  'Rank the current universe by a factor expression at the latest bar': '按因子表达式对当前股票池的最新截面排序',
  'Cross-sectional screener': '横截面筛选',
  'Screener': '筛选器',
  'Could not load the market catalog': '无法加载市场目录',
  'Could not load the chart': '无法加载图表',
  'Added to watchlist': '已加入自选列表',
  'Could not add to the watchlist': '无法加入自选列表',
  'Could not remove from the watchlist': '无法从自选列表移除',
  'Symbol search · watchlist · K-line workbench': '代码搜索 · 自选列表 · K线工作台',
  Symbols: '标的',
  'code, name or pinyin': '代码、名称或拼音',
  '+ Add': '+ 添加',
  'No symbols yet.': '还没有标的。',
  'No matching instruments': '没有匹配的标的',
  'No instruments in this market': '该市场还没有标的',
  Last: '最新',
  Change: '涨跌',
  Bars: 'K线根数',
  'K-line': 'K线',
  Volume: '成交量',
  'Choose a symbol': '选择标的',
  'Choose a symbol to load the chart.': '请选择一个标的以加载图表。',
}

Object.assign(zh, { 'Live quote': '实时' })

Object.assign(zh, { Close: '收盘', 'Day change': '日涨跌' })

Object.assign(zh, {
  'Live (raw)': '实时（原始价）',
  'Realtime raw price; the chart is back-adjusted': '实时原始价；图表为后复权价格，不可直接比较',
  "Workbench": "工作台",
  "Explore": "探索",
  "Data coverage": "数据覆盖",
  "Market workbench": "行情工作台",
  "Watchlist": "自选",
  "Coverage": "覆盖范围",
})

Object.assign(zh, {
  'Fetching history…': '正在拉取历史行情…',
  'History fetch failed': '历史行情拉取失败',
  'History fetch timed out': '历史行情拉取超时',
  'Fetch history': '拉取历史',
  'A-share history is maintained by the Data module.': 'A 股历史由数据模块维护，请在数据管理中同步。',
  'Could not fetch history from the provider: {error}': '无法从数据源拉取历史行情：{error}',
})

Object.assign(zh, {
  'History range': '历史区间',
  '1Y': '1年',
  '3Y': '3年',
  '5Y': '5年',
  'All': '全部',
  'Adjusted / raw prices': '复权 / 原始价',
  'Raw': '原始',
  'Adj': '复权',
  'Raw prices': '原始价',
  'Unadjusted (no corporate actions)': '不复权（无公司行为）',
  'Back-adjusted': '后复权',
  'Corporate actions': '公司行为',
  'Export CSV': '导出 CSV',
  'Compare…': '对比…',
  'Clear comparison': '清除对比',
  'Could not load the comparison symbol': '无法加载对比标的',
  'rebased': '归一',
  'Stats': '统计',
  'Total return': '总收益',
  'Annualized vol': '年化波动',
  'Max drawdown': '最大回撤',
  'Skew': '偏度',
  'Excess kurtosis': '超额峰度',
  'Autocorr (1)': '自相关(1)',
  'Bars': 'K线数',
  'Compared with': '对比标的',
  'sampled': '抽样',
  'Bars are aggregated into buckets for display': '显示时按桶聚合K线',
})

Object.assign(zh, {
  'cross above': '上穿',
  'cross below': '下穿',
  'reference series': '参考序列',
  'price': '价格',
  'bar interval': 'K线周期',
})

Object.assign(zh, {
  'Timeframe': '周期',
  'Chart timeframe': '跟随图表周期',
  'Could not compute the higher-timeframe indicator': '无法计算高周期指标',
})

Object.assign(zh, {
  'Backtest': '回测',
  'Overlay a completed backtest run': '叠加已完成的回测',
  'Overlay a backtest run': '叠加回测',
  'No completed runs for this symbol.': '该标的暂无已完成回测。',
  'Could not load the backtest overlay': '无法加载回测叠加',
  'Run': '回测',
  'Return': '收益',
  'Period': '区间',
})

Object.assign(zh, {
  'Factor…': '因子…',
  'Clear factor': '清除因子',
  'Could not load the factor': '无法加载因子',
})

Object.assign(zh, {
  'Strategy': '策略',
  'Create a strategy from this chart': '从当前图表新建策略',
  'Could not create a strategy from this chart': '无法从当前图表新建策略',
})

Object.assign(zh, {
  'Logarithmic price axis': '对数价格轴',
  'Data table': '数据表',
  'Open the factor screener': '打开因子筛选器',
  'Buy 100': '买入 100 股',
  'Sell all': '全部卖出',
  'Cash': '现金',
  'Shares': '股数',
  'Date': '日期',
})

Object.assign(zh, {
  'Percent axis rebased to the first bar': '百分比轴（以首根K线为基准）',
  'At most 40 indicators on one chart': '单张图表最多 40 个指标',
  'Drawing tool': '画线工具',
  'Draw off': '关闭画线',
  'Horizontal line': '水平线',
  'Trend line': '趋势线',
  'Rectangle': '矩形',
  'Undo drawing': '撤销画线',
  'Clear drawings': '清除画线',
  'Pick the second point of the drawing': '请点击画线的第二个点',
  'Gaps': '缺口',
  'Stale': '陈旧',
  'Sessions': '交易日',
  'rows': '根',
  'Missing': '缺失',
  'Stale days': '陈旧天数',
  'Bad factor rows': '异常复权行',
})

Object.assign(zh, {
  'variables': '变量与命名输出',
})
