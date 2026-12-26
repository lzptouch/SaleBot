from __future__ import annotations

from enum import Enum


class SalesPhase(str, Enum):
    """销售阶段枚举 (Jason 业务标准)"""
    ACQUISITION = "ACQUISITION"                     # 初步接触，建立基础信任
    TRUST_BUILDING = "TRUST_BUILDING"               # 信任深化、展示核心价值
    INITIAL_CONVERSION = "INITIAL_CONVERSION"       # 首次转化、指令执行
    VALUE_EXPANSION = "VALUE_EXPANSION"             # 价值提升、深度服务
    HIGH_STAKES = "HIGH_STAKES"                     # 高频沟通、高价值互动
    RETENTION = "RETENTION"                         # 留存、关系维护


class PrimaryIntent(str, Enum):
    """主要意图枚举（Jason 任务阶段2标准）"""
    OBJECTION_MONEY = "objection_money"          # 资金异议
    SHOW_INTEREST = "show_interest"              # 显示兴趣
    DISTRUST = "distrust"                        # 不信任
    READY_TO_ACTIVATE = "ready_to_activate"      # 准备激活
    OFF_TOPIC = "off_topic"                      # 偏离主题
    CONSULT = "consult"                          # 咨询
    COMPLAINT = "complaint"                      # 投诉
    CHIT_CHAT = "chit_chat"                      # 闲聊
    PURCHASE = "purchase"                        # 购买意向
    ACCOUNT_INFO = "account_info"                # 账户查询
    UNKNOWN = "unknown"                          # 未知


class Emotion(str, Enum):
    """情绪枚举"""
    FRUSTRATED = "frustrated"    # 沮丧
    HESITANT = "hesitant"        # 犹豫
    EXCITED = "excited"          # 兴奋
    NEUTRAL = "neutral"          # 中性
    ANGRY = "angry"              # 愤怒
    HAPPY = "happy"              # 开心
    WORRIED = "worried"          # 担心
    CONFIDENT = "confident"      # 自信


class KeyObjection(str, Enum):
    """关键异议枚举"""
    NO_LIQUIDITY = "no_liquidity"        # 没有流动性
    RISK_CONCERN = "risk_concern"        # 风险担忧
    NEED_TIME = "need_time"              # 需要时间
    PRICE_OBJECTION = "price_objection"  # 价格异议
    PRODUCT_DOUBT = "product_doubt"      # 产品怀疑
    TRUST_ISSUE = "trust_issue"          # 信任问题
    NONE = "none"                        # 无异议


class ProductRelevance(str, Enum):
    """产品相关性枚举"""
    HIGH = "high"        # 高
    MEDIUM = "medium"    # 中
    LOW = "low"          # 低
    NONE = "none"        # 无


class Gender(str, Enum):
    """性别枚举"""
    MALE = "male"
    FEMALE = "female"
    UNKNOWN = "unknown"


class RiskTolerance(str, Enum):
    """风险承受力枚举"""
    CONSERVATIVE = "conservative"  # 保守
    MODERATE = "moderate"          # 中等
    AGGRESSIVE = "aggressive"      # 激进
    UNKNOWN = "unknown"


class ConversationStrategyIntent(str, Enum):
    """对话策略意图枚举（基于对话分析优化）"""
    INFORMATION_QUERY = "information_query"      # 信息查询型：询问收益、平台、策略等具体信息
    PARTICIPATION_GUIDE = "participation_guide"  # 参与引导型：表达参与意愿，寻求指导
    DOUBT_RESOLUTION = "doubt_resolution"       # 疑惑解答型：对差异或矛盾信息提出疑问
    DECISION_SUPPORT = "decision_support"        # 决策支持型：需要帮助做出投资决策
    UNKNOWN = "unknown"                          # 未知


class EngagementLevel(str, Enum):
    """用户参与度枚举（基于对话分析优化）"""
    LOW = "low"          # 低参与度：被动回复、简短回答、缺乏主动性
    MEDIUM = "medium"    # 中参与度：正常互动、有问有答、适度参与
    HIGH = "high"        # 高参与度：主动提问、详细回复、积极转化
    UNKNOWN = "unknown"  # 未知


class InvestmentPreference(str, Enum):
    """投资偏好枚举"""
    STOCK = "stock"           # 股票
    FUND = "fund"             # 基金
    FINANCIAL = "financial"   # 理财
    BOND = "bond"             # 债券
    MIXED = "mixed"           # 混合
    UNKNOWN = "unknown"


class PersuasionStrategy(str, Enum):
    """说服策略 —— MVP 仅保留两条 ROI 最高的策略"""
    SOCIAL_PROOF = "SOCIAL_PROOF"             # 社会证明：类似用户的成功案例
    PRODUCT_COMPARISON = "PRODUCT_COMPARISON"  # 产品对比：数据化优势展示
    EMOTIONAL_VALIDATION = "EMOTIONAL_VALIDATION"  # 情感验证：SERVICE_ASSOCIATE 专属策略


class ConversionStrategy(str, Enum):
    """Phase 3 转化策略"""
    DIRECTIVE_ACTION = "DIRECTIVE_ACTION"           # 指令性行动：直接下达操作步骤
    FOLLOW_UP_TRACKING = "FOLLOW_UP_TRACKING"       # 跟进追踪：督促执行 + 收集结果


class ExpansionStrategy(str, Enum):
    """Phase 4 价值提升策略"""
    PROFIT_REINVESTMENT = "PROFIT_REINVESTMENT"   # 利润再投资：用已有收益驱动追加
    TIER_UPGRADE = "TIER_UPGRADE"                   # 层级升级：推动服务层级提升
    CAPITAL_SCALING = "CAPITAL_SCALING"            # 资金放大：扩大仓位规模
    OPPORTUNITY_DRIVEN = "OPPORTUNITY_DRIVEN"      # 机会驱动：基于新机会推动


class HighStakesStrategy(str, Enum):
    """Phase 5 高额成交策略"""
    URGENCY_CLOSE = "URGENCY_CLOSE"                # 紧迫感促成：强调机会窗口关闭
    OBJECTION_RESOLVE = "OBJECTION_RESOLVE"        # 异议化解：针对性处理价格/风险异议
    PEER_VALIDATION = "PEER_VALIDATION"            # 同伴验证：用类似高额用户成功案例强化信心
    RISK_AMPLIFICATION = "RISK_AMPLIFICATION"      # 风险放大：强调不行动的机会成本
    COMMITMENT_LOCK = "COMMITMENT_LOCK"            # 承诺锁定：推动最终决策确认


class RetentionStrategy(str, Enum):
    """Phase 6 留存策略"""
    PERFORMANCE_REVIEW = "PERFORMANCE_REVIEW"       # 业绩复盘：回顾用户交易表现与差距
    VALUE_REINFORCEMENT = "VALUE_REINFORCEMENT"     # 价值强化：重申已交付价值与服务成果
    ENGAGEMENT_SUSTAIN = "ENGAGEMENT_SUSTAIN"       # 参与维持：保持用户活跃度与执行纪律
    CONCERN_PREVENTION = "CONCERN_PREVENTION"       # 顾虑预防：识别并化解潜在流失信号
    LOYALTY_REWARD = "LOYALTY_REWARD"               # 忠诚奖励：兑现长期合作权益


# 销售策略枚举联合（Phase 2-6 策略决策与 RAG 路由共用）
SalesStrategy = (
    PersuasionStrategy | ConversionStrategy | ExpansionStrategy
    | HighStakesStrategy | RetentionStrategy
)


# ========== 新闻类型枚举（原 app.schemas.news.news_type） ==========

