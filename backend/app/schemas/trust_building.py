"""Phase 2/3 交互记录 — Pydantic 模型定义

统一的交互日志模型，支持 Phase 2（信任构建）和 Phase 3（初始转化）两个阶段。
"""

from typing import Optional

from pydantic import BaseModel


class ValueProposition(BaseModel):
    """核心价值主张 —— Primary Advisor 要向用户展示的卖点"""
    asset_class: str           # 资产类别（如 "AI 板块", "货币基金", "纳斯达克指数"）
    key_benefit: str           # 核心收益点（如 "稳健增值", "捕捉高增长红利"）
    supporting_point: str      # 支撑论据（如 "目标价 +20%", "近 3 月跑赢大盘 8%"）


class ConversionActionPlan(BaseModel):
    """Phase 3 转化行动计划 —— Primary Advisor 向用户下达的操作指令"""
    target_action: str          # 目标动作（如 "下载交易App并注资"）
    step_1: str                 # 第一步操作描述
    step_2: str                 # 第二步操作描述
    step_3: str                 # 第三步操作描述
    urgency_reason: str = ""     # 紧迫性理由（如 "当前标的技术突破中"）
    barrier_prediction: str = ""  # 预判可能的障碍（如 "用户可能担心资金安全"）


class ExpansionPlan(BaseModel):
    """Phase 4 价值提升方案 —— 推动用户升级服务层级或追加资金"""
    current_performance: str               # 当前持仓收益表现（如 "Your $1,000 position returned 18% in 8 days"）
    upgrade_target: str                     # 升级目标（如 "Premium tier with daily alerts"）
    expected_benefit: str                   # 预期收益（如 "Potential 40%+ returns with larger capital"）
    urgency_reason: str                     # 紧迫理由（如 "Market window closing in 48 hours"）
    capital_threshold: Optional[str] = None  # 资金门槛（可选，如 "$5,000 minimum for premium tier"）


class HighStakesPlan(BaseModel):
    """Phase 5 高额成交方案 —— 推动用户在紧迫窗口内完成大额承诺"""
    urgency_trigger: str                    # 紧迫感触发点（市场窗口/机会稀缺）
    market_signal: str                      # 市场信号（如 "Stock XYZ up 80% in 5 days"）
    objection_type: Optional[str] = None    # 主要异议类型（若有，如 "price_concern"）
    evidence: str                           # 支撑证据（如类似用户成功案例）
    commitment_level: str                   # 用户承诺级别（low/medium/high）
    confirmed_action: Optional[str] = None  # 已确认行动（若有，如 "user_agreed_to_review"）
    next_action_directive: str              # 下一步行动指令（如 "Confirm $5k position within 24 hours"）


class RetentionPlan(BaseModel):
    """Phase 6 留存方案 —— 通过业绩复盘与价值强化推动用户重新承诺"""
    performance_summary: str                # 业绩复盘（执行率/盈亏/对比预期）
    value_delivered: str                    # 已交付价值（如 "78% win rate"）
    engagement_signal: str                  # 参与度信号（low/medium/high）
    risk_indicators: Optional[str] = None   # 流失风险信号（若有，如 "user delaying decisions"）
    recommended_action: str                 # 推荐改进行动（如 "Set phone alarm for next alert"）
    next_check_in: str                      # 下次回访时间（如 "48h"）


