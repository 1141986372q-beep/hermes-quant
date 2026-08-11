# 量化模拟交易系统 — 服务器部署与知识传递文档

> 目标：让另一台服务器上的 AI 在最短时间内达到本机（2026-08-11 v5.9）同等水平。
> 本文件包含：环境部署 + 配置清单 + 全部已知坑 + 优化成果 + 验收标准。
> 生成时间：2026-08-11（v5.9 完成日：全链路修复 + 全功能分析 + 智能止损 + 四路投票）

---

## 0. 部署速览（3 个变量搞定）

```bash
export QUANT_ROOT=/path/to/quant          # 项目根目录(本机=F:/Hermes-Projects)
export QUANT_PYTHON=/path/to/python       # Python 3.11+ (本机=venv/Scripts/python)
export CLASH_BIN=/path/to/clash           # 可选, 仅消息面Wikipedia需要
export CLASH_PORT=7890
```

所有脚本内部**禁止硬编码路径**——统一用 `os.path.dirname(os.path.abspath(__file__))` 相对定位或 `$QUANT_ROOT` 环境变量。

---

## 1. 环境依赖

```bash
pip install pandas numpy scipy matplotlib scikit-learn xgboost lightgbm
pip install akshare yfinance   # akshare仅作降级, 主力用腾讯/Sina直连
```

- Python ≥ 3.10（本机 3.11.15）
- 数据库：`quant/data/market.db`（5205 只 × 2020-06~2026-08，SQLite WAL 模式）
- 首次部署：`python setup.py`（建库 + 装依赖）

---

## 2. 文件清单（核心 12 个）

| 文件 | 职责 | v5.9 状态 |
|------|------|------|
| `paper_engine.py` | 交易引擎(T+1/涨跌停/止损止盈/智能止损) | ✅ 含智能止损 |
| `auto_trader.py` | 选股管线(预筛→深扫→四路投票→执行) | ✅ 含四路投票 |
| `score.py` | 评分引擎(去拉伸/风险扣分生效) | ✅ |
| `proxy_manager.py` | 代理管理(ProxySession一次开全部) | ✅ v3.0 |
| `debate.py` | 七分析师辩论 + 六维博弈 | ✅ |
| `models.py` | GARCH/蒙特卡洛/Kalman统计模型 | ✅ |
| `adaptation.py` | 自适应学习(胜率/IC/XGBoost重训) | ✅ 已接线 |
| `scripts/full_analysis.py` | **全功能分析入口(23模块)** | ✅ 新增 |
| `scripts/intraday_patrol.py` | 盘中高频巡检(10分钟) | ✅ 新增 |
| `scripts/daily_learn.py` | 每日学习聚合(IC/XGB/权重) | ✅ 新增 |
| `scripts/backup_account.py` | 账户每日备份(30天) | ✅ 新增 |
| `scripts/acceptance_test.py` | 37项验收 | ✅ |

---

## 3. 定时任务（5 个，对应本机 cron）

| 时间 | 任务 | 命令/脚本 |
|------|------|------|
| 9:31 工作日 | 早盘交易 | `from quant.auto_trader import daily_run` |
| 每10分钟 | 盘中巡检 | `python $QUANT_ROOT/quant/scripts/intraday_patrol.py` (no_agent静默) |
| 15:00 工作日 | 收盘复盘 | LLM驱动 |
| 15:05 工作日 | 数据更新+学习 | `python .../fast_update.py --days 5 --threads 20` 然后 `python .../daily_learn.py` |
| 15:06 工作日 | 账户备份 | `python .../backup_account.py` |

**cron 配置要点**：巡检/备份/学习用 `no_agent=true` + `script` 参数（stdout 非空才推送，空=静默）；脚本放 `~/.hermes/scripts/` 用相对文件名。

---

## 4. 🔴 全部已知坑（血泪清单 — 每个都是真实事故）

### 4.1 代理管理（最容易翻车）
1. **Clash 启动时自动写系统注册表 ProxyEnable=1** → 进程被杀后残留死代理 → 全系统 10061。退出必须 `_set_system_proxy_off()` 清注册表
2. **代理残留是第一排查项**：`powershell Get-ItemProperty 'HKCU:\...\Internet Settings' | Select ProxyEnable`，=1 但 Clash 没跑 → 置 0
3. **深扫循环禁止副作用**：60 只 × `with ProxyGuard()` = 反复拉起 Clash（实测 5 个实例）。用 `ProxySession` 开一次 + `_clash_start_attempted` 进程级标志
4. **代理只用 Python 环境变量**（HTTP_PROXY），不污染系统；Sina/腾讯不需要代理

### 4.2 交易引擎
5. **测试污染真实账户**：`PaperEngine()` 默认加载真实 account.json，测试 buy 会覆盖！**必须 `PaperEngine(50000, db_dir=临时目录)`**
6. **涨跌停检查价 ≠ 成交价**：信号价没触板但盘口卖一在涨停价 → 成交后必须用实际成交价重查
7. **信号价过期追单**：盘口 vs 信号价偏离 >3% → 拒绝（华电辽能 +4.66% 案例）
8. **trail_peak 必须持久化**（Position 字段 + _save/_load），否则巡检跨进程峰值丢失 → 移动止盈失效
9. **快照同日去重**：从后往前找同日覆盖（保留初始快照），否则 48 个盘中点污染夏普/回撤

### 4.3 评分
10. **评分拉伸掩盖风险扣分**：`[0,60]→[15,80] + raw>50→×1.15` 会把 67.9 推到 100 → 扣分失效。用 `[0,60]→[15,75]` 去拉升
11. **改评分必须采样验证分布**：≥60 分占 59%（不空仓）+ 区分度
12. **一票否决=唯指标至上**：禁止"六维博弈<0 就拦截"，用四路投票（评分+博弈+辩论+形态），2票轻仓/3票标准/4票满配

### 4.4 数据
13. **早盘量比失真**：盘中量比必须按已交易时间折算（A股 240 分钟）
14. **盘前 price=0**：用 prev_close 兜底
15. **新浪板块接口已死(404)** + akshare 被 TLS 封 → 用腾讯 `proxy.finance.qq.com`
16. **batch_quotes 批量拉行情**：2273 只逐只 HTTP = 180s 超时，批量 = 0.8s

### 4.5 定时任务
17. **cron last_status=ok 不可信**：import 失败静默退出也报 ok（周一 0 交易事故）。汇报必须核查实际产出
18. **hermes/scripts 副本同步**：改 quant/scripts/ 后必须 cp 到 hermes/scripts/，否则 cron 跑旧版
19. **15:05 必须接 daily_learn**：refit_xgboost/check_ic_update/optimize_weights 曾有定义无调用（"自适应学习"名不副实 2 周）

### 4.6 接口签名（full_analysis 发现的）
20. `compute_enhanced_metrics(df, yahoo, fins, chip, price)` 5 参数
21. `stress_test(df)` 只收 df
22. `pattern_summary(df=df)` 用关键字
23. `compute_all_factors` 返回 DataFrame
24. `bull_bear_debate` 的 pe/pb 必须 float（get_financial_summary 返回字符串）

---

## 5. 决策机制（v5.9 最终版）

```
2273只主板 → 预筛Top60(量比+涨幅+热门板块) → 并行深扫8线程(23模块/只)
  → 评分(去拉伸, 风险扣分生效)
  → 四路投票: 评分≥阈值 + 六维博弈≥30 + 辩论牛≥熊 + 形态看多
     4票→×1.2满配 / 3票→×1.0标准 / 2票→×0.6轻仓试探
  → 33%单票上限(MAX_POSITION_PCT=0.33) + 5只上限 + 空仓梯度(每天-2分)
  → 智能止损: -8%诊断性质(错杀暂缓/恶化止损) + -12%硬止损
  → 动能感知止盈: 盈利≥10%启动, 强12%/中8%/弱5%回撤容忍(六维博弈判定)
  → 自我学习: 每笔SELL更新胜率/连亏熔断, 每周IC+XGBoost, 周日权重网格
```

---

## 6. 验收标准（部署后必须全过）

```bash
python $QUANT_ROOT/quant/scripts/acceptance_test.py   # 37/37
python $QUANT_ROOT/quant/scripts/full_analysis.py 600519  # 23模块0报错
python -c "from quant.auto_trader import daily_run; print(daily_run())"  # 不静默失败
```

**全链路试运行**（模块测试≠整机）：模拟一次 daily_run 完整流程，确认有真实成交记录 + 快照 + benchmark。

---

## 7. 知识传递要求（给服务器 AI 的指令）

部署完成后，服务器 AI 必须：
1. **先读本文件全部 4-6 节**（坑清单 + 决策机制），再动代码
2. 每次修改后写 `quant.sync_guard.write_entry(source, files, summary)` 同步日志（多端协作必需）
3. 修改后输出摘要（文件/改动/原因/验收），不吭声改完=不合格
4. 分析股票用 `full_analysis.py`，禁止凭记忆手动调用模块
5. 复杂任务先列方案 → 用户确认 → 执行 → "等等"审计（主动检查遗漏项）
6. 汇报定时任务结果必须核查实际产出，不信 last_status
