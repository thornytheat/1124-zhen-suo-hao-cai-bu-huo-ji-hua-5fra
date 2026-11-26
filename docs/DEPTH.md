# 可复核的模型和处置边界

分类 AI/ML / 传统ML。

## 功能模块

| 模块 | 业务步骤 | 输出 | 核心实现 | 独立契约与边界测试 |
|---|---|---|---|---|
| M1 | 领用流水 | UsageTicket处理证据 | `src/clinicstock/usage_receipts/contracts.py` `src/clinicstock/usage_receipts/algorithm.py` `src/clinicstock/usage_receipts/service.py` `src/clinicstock/usage_receipts/movement_ledger.py` | `tests/test_usage_receipts.py` `tests/test_movement_ledger.py` |
| M2 | 可售修复 | DailyShelf处理证据 | `src/clinicstock/outage_today/contracts.py` `src/clinicstock/outage_today/algorithm.py` `src/clinicstock/outage_today/service.py` `src/clinicstock/outage_today/stockout_review.py` | `tests/test_outage_today.py` `tests/test_stockout_review.py` |
| M3 | 用量建模 | DemandDay处理证据 | `src/clinicstock/demand_smoothing/contracts.py` `src/clinicstock/demand_smoothing/algorithm.py` `src/clinicstock/demand_smoothing/service.py` | `tests/test_demand_smoothing.py` |
| M4 | 残差区间 | ValidationDemand处理证据 | `src/clinicstock/reorder_bands/contracts.py` `src/clinicstock/reorder_bands/algorithm.py` `src/clinicstock/reorder_bands/service.py` | `tests/test_reorder_bands.py` |
| M5 | 间歇领用守护 | NextIssueGuard处理证据 | `src/clinicstock/intermittent_guard/contracts.py` `src/clinicstock/intermittent_guard/algorithm.py` `src/clinicstock/intermittent_guard/service.py` | `tests/test_intermittent_guard.py` `tests/test_intermittent_pipeline.py` |
| M6 | 整箱分配 | PurchaseRequest处理证据 | `src/clinicstock/carton_budget/contracts.py` `src/clinicstock/carton_budget/algorithm.py` `src/clinicstock/carton_budget/service.py` `src/clinicstock/carton_budget/purchase_portfolio.py` | `tests/test_carton_budget.py` `tests/test_purchase_portfolio.py` |
| M7 | 消耗复盘 | ConsumptionClose处理证据 | `src/clinicstock/consumption_review/contracts.py` `src/clinicstock/consumption_review/algorithm.py` `src/clinicstock/consumption_review/service.py` `src/clinicstock/consumption_review/holdout_comparison.py` | `tests/test_consumption_review.py` `tests/test_holdout_comparison.py` |

## 边界登记

| 陷阱 | 业务输入 | 处理位置 | 验证锚点 |
|---|---|---|---|
| TRAP-14 | 同一凭证同修订的领用和退回冲突单独留证 | `src/clinicstock/usage_receipts/algorithm.py` | `tests/test_usage_receipts.py::test_returns_and_issues_cannot_share_a_revision` |
| TRAP-19 | 优先保障紧缺目录，输入反转后分配不变 | `src/clinicstock/carton_budget/algorithm.py` | `tests/test_carton_budget.py::test_critical_supply_receives_tie_break_even_if_later_identifier` |
| TRAP-26 | 晚到旧记账修订不会覆盖新流水 | `src/clinicstock/usage_receipts/algorithm.py` | `tests/test_usage_receipts.py::test_revision_supersedes_original_amount_without_order_dependence` |
| TRAP-33 | 验证窗口非整除尾段和中间断供不计入完整训练窗口 | `src/clinicstock/reorder_bands/algorithm.py` | `tests/test_reorder_bands.py::test_nonoverlap_validation_blocks_drop_incomplete_intervals` |
| TRAP-42 | 未来正常用量不能修复早期被截尾需求 | `src/clinicstock/outage_today/algorithm.py` | `tests/test_outage_today.py::test_later_day_never_corrects_earlier_censored_demand` |
| TRAP-43 | 没有已核完整窗口时覆盖率留空 | `src/clinicstock/reorder_bands/algorithm.py` | `tests/test_reorder_bands.py::test_group_without_enough_closed_windows_leaves_buffer_unknown` |
| TRAP-53 | 另一个诊室的预测批次不会改变原诊室预测 | `src/clinicstock/demand_smoothing/algorithm.py` | `tests/test_demand_smoothing.py::test_different_store_does_not_change_forecast` |
| TRAP-54 | 模型平滑系数变化时拟合标识改变 | `src/clinicstock/demand_smoothing/algorithm.py` | `tests/test_demand_smoothing.py::test_different_smoothing_parameter_invalidates_fingerprint` |
| TRAP-61 | 七日预测为零的间歇耗材按事件节奏复核，节奏清晰且本周期再次领用才补一箱 | `src/clinicstock/intermittent_guard/algorithm.py` `src/clinicstock/carton_budget/algorithm.py` | `tests/test_intermittent_guard.py::test_regular_episode_cadence_predicts_next_issue_inside_cycle` `tests/test_carton_budget.py::test_guard_never_buys_more_than_one_case_even_if_gap_is_large` |
| TRAP-62 | 闭店与断供日是缺失而非零需求，不进入领用事件节奏判断 | `src/clinicstock/intermittent_guard/algorithm.py` | `tests/test_intermittent_guard.py::test_closed_day_inside_a_burst_keeps_one_episode_when_absent` `tests/test_intermittent_pipeline.py::test_closed_and_supply_outage_days_are_not_treated_as_zero_demand` |
| TRAP-63 | 节奏不规则或事件记录不足时不自动采购，保留人工审查 | `src/clinicstock/intermittent_guard/algorithm.py` | `tests/test_intermittent_guard.py::test_irregular_cadence_does_not_commit_a_purchase` `tests/test_intermittent_pipeline.py::test_sparse_history_item_remains_manual_instead_of_auto_buying` |
| TRAP-64 | 晚到领用凭证重算后修正典型领用规模与下一次领用判断，同额度结果确定一致 | `src/clinicstock/intermittent_guard/algorithm.py` | `tests/test_intermittent_pipeline.py::test_guard_judgment_changes_when_a_late_issue_receipt_arrives` `tests/test_intermittent_guard.py::test_evaluation_is_order_independent_and_deterministic` |
| TRAP-65 | 预算竞争中关键耗材优先于间歇守护行，守护行未中标只能是预算受限 | `src/clinicstock/carton_budget/algorithm.py` | `tests/test_carton_budget.py::test_critical_guard_line_outranks_standard_line_under_the_same_budget` `tests/test_intermittent_pipeline.py::test_critical_lines_keep_priority_over_guard_lines_under_tight_budget` |
