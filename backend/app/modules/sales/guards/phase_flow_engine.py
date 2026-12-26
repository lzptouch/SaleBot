"""统一阶段流程引擎：一份阶段 YAML 同时供给 Strategist Pattern 清单与 Actor 当前动作。"""

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from app.modules.sales.guards.phase_registry import _REGISTRY, PhaseData, _phase_to_number, _to_sales_phase
from app.schemas.enums import SalesPhase
from app.shared.logger import get_logger
from app.shared.prompts import PROMPT_DIR

logger = get_logger(__name__)

# 缓存阶段 YAML 配置
_phase_yaml_cache: Dict[str, Dict[str, Any]] = {}

# 证据文本截断长度上限
EVIDENCE_MAX_LEN = 500

def _pattern_flow(yaml_config: Dict[str, Any], phase: SalesPhase) -> Dict[str, Any]:
    """阶段 YAML 的 Pattern 块：顶键由注册表**显式声明**。

    改造前这里是 ``(config.patterns_block if config else "") or _DEFAULT_PATTERNS_BLOCK``
    —— 未注册的阶段会静默落到默认顶键，而默认顶键恰好对 Phase 1 是对的，
    于是"漏注册"这个错误被**默认值掩盖**（T-005）。
    现在注册表已覆盖全部 6 个阶段，缺失即为**配置错误**：记 error 日志并返回空，
    让上层拿到"没有可选 Pattern"而不是"错误的 Pattern"。
    """
    config = _REGISTRY.get(phase)
    if config is None:
        logger.error(
            "[PhaseFlowEngine] 阶段未在注册表中登记，无法确定 Pattern 块: phase=%s",
            phase.value if isinstance(phase, SalesPhase) else phase,
        )
        return {}
    block = config.patterns_block
    flow = yaml_config.get(block) or {}
    return flow if isinstance(flow, dict) else {}


@dataclass
class StepContext:
    """从阶段 YAML 中提取的当前步骤上下文"""
    step_key: str               # e.g. "step_1"
    step_name: str              # e.g. "Action Directive"
    step_script: str            # YAML script / guidance
    branching: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PhaseContextData:
    """阶段专用的动态数据（统一为 dict 存储，新增 Phase 零改动）

    使用 get/set 访问各 Phase 数据，内部用 dict[SalesPhase, PhaseData] 存储。
    to_dict/from_dict 用于 state 序列化/反序列化。
    """
    phases: dict[SalesPhase, PhaseData] = field(default_factory=dict)

    def get(self, phase: SalesPhase) -> PhaseData:
        """获取某 Phase 的数据（无数据返回空 PhaseData）"""
        return self.phases.get(phase, PhaseData())

    def set(self, phase: SalesPhase, data: PhaseData) -> None:
        """写入某 Phase 的数据（空数据自动跳过）"""
        if data.strategy or data.plan_json or data.evidence_text:
            self.phases[phase] = data

    def to_dict(self) -> dict[str, Any]:
        """序列化为 state 可存储的 dict"""
        return {
            phase.value: {
                "strategy": d.strategy,
                "plan": json.loads(d.plan_json) if d.plan_json else None,
                "evidence": d.evidence_text,
            }
            for phase, d in self.phases.items()
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PhaseContextData":
        """从 state 反序列化"""
        ctx = cls()
        for phase_str, phase_data in (data or {}).items():
            phase = _to_sales_phase(phase_str)
            if phase is None:
                continue
            plan = phase_data.get("plan")
            ctx.set(phase, PhaseData(
                strategy=phase_data.get("strategy", ""),
                plan_json=json.dumps(plan, ensure_ascii=False) if plan else "",
                evidence_text=phase_data.get("evidence", ""),
            ))
        return ctx


class PhaseFlowEngine:
    """统一的阶段流程引擎

    核心职责：
    1. 从阶段 YAML 中提取当前应执行的步骤
    2. 将步骤 script 转换为 Actor 可直接使用的 context 文本
    3. 对 [DYNAMIC:...] 类型的 script，用 PhaseContextData 填充
    """

    def __init__(self, prompts_dir: Optional[Path] = None):
        if prompts_dir is None:
            self.prompts_dir = PROMPT_DIR / "sales"
        else:
            self.prompts_dir = prompts_dir

    # ===== 公共 API =====

    def extract_step_by_reference(
        self,
        phase: SalesPhase,
        role_type: str,
        step_ref: str,
        completed_actions: Optional[Dict[str, Any]] = None,
    ) -> Optional[StepContext]:
        """根据 Strategist 输出的 pattern 引用提取对应模式

        Args:
            phase: 当前销售阶段
            role_type: 角色类型 (PRIMARY_ADVISOR / SERVICE_ASSOCIATE)
            step_ref: 模式引用，格式如 "[Pattern: pattern_name]"
            completed_actions: 已完成动作状态字典，用于去重校验。
                当 phase != ACQUISITION 且 handover_completed=true 时，
                拦截 handover 类 step（pattern_handover / assistant_handover / how_to_start）。

        Returns:
            StepContext 或 None（被守卫拦截时返回 None）
        """
        yaml_config = self._load_phase_yaml(phase, role_type)
        if not yaml_config:
            return None

        flow = _pattern_flow(yaml_config, phase)
        if not flow:
            return None

        step_key = self._parse_step_reference(step_ref, flow)
        if not step_key or step_key not in flow:
            logger.warning(f"[PhaseFlowEngine] 无法解析 step 引用: {step_ref}")
            return None

        if (
            phase != SalesPhase.ACQUISITION
            and completed_actions
            and self._is_handover_completed(completed_actions)
            and self._is_handover_step(step_key)
        ):
            logger.warning(
                f"[PhaseFlowEngine] 拦截 handover 重复推送: phase={phase.value}, "
                f"step_key={step_key}, handover_completed=true"
            )
            return None

        step = flow[step_key]
        return StepContext(
            step_key=step_key,
            step_name=step.get("name", step_key),
            step_script=step.get("script", "") or step.get("guidance") or "",
            branching=step.get("branching", {}),
        )

    @staticmethod
    def _is_handover_completed(completed_actions: Dict[str, Any]) -> bool:
        """判断 handover 是否已完成（兼容字符串/布尔值，大小写不敏感）"""
        value = completed_actions.get("handover_completed")
        if value is None:
            return False
        # 兼容 True / 'True' / 'true' / 'TRUE' 等多种形式
        return str(value).strip().lower() == "true"

    @staticmethod
    def _is_handover_step(step_key: str) -> bool:
        """判断是否为 handover 类步骤（子串匹配覆盖所有命名变体）"""
        key_lower = step_key.lower()
        return any(kw in key_lower for kw in ("handover", "how_to_start"))

    def build_step_context_injection(
        self,
        step: StepContext,
        context_data: Optional[PhaseContextData] = None,
        phase: Optional[SalesPhase] = None,
        language: str = "en",
    ) -> str:
        """将步骤 script 转换为 Actor 可直接使用的 context 文本

        Args:
            language: ISO 639-1 语言代码，用于指示 LLM 将脚本翻译为对应语言输出
        """
        contract = self.build_action_contract(
            step,
            context_data=context_data,
            phase=phase,
            language=language,
        )
        parts = [
            f"Current Step: {contract['objective']}",
            str(contract["instruction"]),
        ]
        if contract.get("language_policy"):
            parts.append(f"\n{contract['language_policy']}")

        # 添加 branching 逻辑
        branches = contract.get("branches") or []
        if branches:
            parts.append("\nBranching logic:")
            for branch in branches:
                parts.append(
                    f"IF {branch['condition']} then: {branch['instruction']}"
                )

        return "\n".join(parts)

    def build_action_contract(
        self,
        step: StepContext,
        *,
        context_data: Optional[PhaseContextData] = None,
        phase: Optional[SalesPhase] = None,
        language: str = "en",
    ) -> Dict[str, Any]:
        """把阶段示例编译成 Actor 只需消费的当前动作接口。

        Strategist 负责选择 ``action_id``；Actor 只执行该 contract，不再接收整份
        pattern 目录。这是应用层 progressive disclosure 的边界。
        """
        instruction = self._expand_phase_context(step.step_script, phase, context_data)

        branches: List[Dict[str, str]] = []
        for branch_key, branch_value in (step.branching or {}).items():
            if not isinstance(branch_value, dict):
                continue
            branch_instruction = self._expand_phase_context(
                str(branch_value.get("script", "")), phase, context_data
            )
            branches.append(
                {
                    "branch_id": str(branch_key),
                    "condition": str(branch_value.get("condition", "")),
                    "instruction": branch_instruction,
                }
            )

        language_policy = ""
        if language and language != "en":
            language_policy = (
                f"Adapt the reference instruction to ISO language '{language}'. "
                "Keep names, links, and numbers unchanged."
            )
        combined_instruction = " ".join(
            [instruction, *(branch["instruction"] for branch in branches)]
        )
        question_policy = (
            "at_most_one"
            if re.search(
                r"[?¿？]|\bask\b|\bquestion\b|\bfind out\b",
                combined_instruction,
                flags=re.IGNORECASE,
            )
            else "none"
        )
        return {
            "interface": "actor.action.v1",
            "action_id": step.step_key,
            "objective": step.step_name,
            "instruction": instruction,
            "branches": branches,
            "language_policy": language_policy,
            "question_policy": question_policy,
        }

    def get_available_patterns(
        self,
        phase: SalesPhase,
        role_type: str,
        completed_actions: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, str]:
        """返回指定角色/阶段可被 Strategist 选择的 Pattern。

        Pattern 列表直接来自 Actor 使用的阶段 YAML，避免 Strategist Prompt
        再维护一份容易漂移的硬编码清单。返回值为 ``{key: display_name}``。
        SERVICE_ASSOCIATE 不使用 Pattern，返回空字典。
        """
        yaml_config = self._load_phase_yaml(phase, role_type)
        if not yaml_config:
            return {}

        flow = _pattern_flow(yaml_config, phase)
        if not flow:
            return {}

        return {
            str(key): str(value.get("name") or key)
            for key, value in flow.items()
            if isinstance(value, dict)
        }

    # ===== 内部方法 =====

    @staticmethod
    def _expand_phase_context(script: str, phase: Optional[SalesPhase], context_data: Optional[PhaseContextData]) -> str:
        """把 [Phase N Context] 换成 rag evidence，无数据则删占位符。"""
        if not context_data or not phase:
            return script
        evidence = context_data.get(phase).evidence_text
        replacement = f"[Verified data: {evidence[:EVIDENCE_MAX_LEN]}]" if evidence else ""
        phase_num = _phase_to_number(phase)
        return re.sub(rf"\[Phase {phase_num} Context[^\]]*\]", replacement, script)

    def _load_phase_yaml(self, phase: SalesPhase, role_type: str) -> Optional[Dict[str, Any]]:
        """加载阶段 YAML 配置（带缓存）

        注意：SERVICE_ASSOCIATE 使用统一提示词，不使用 step 注入机制，直接返回 None。
        """
        if role_type == "SERVICE_ASSOCIATE":
            return None

        role_dir_map = {
            "primary_advisor": "primary_advisor",
            "service_associate": "service_associate",
            "peer_advocate": "peer_advocate",
        }
        dir_name = role_dir_map.get(role_type.lower())
        if not dir_name:
            return None

        phase_file_map = {
            SalesPhase.ACQUISITION: "phase_1_acquisition.yaml",
            SalesPhase.TRUST_BUILDING: "phase_2_trust_building.yaml",
            SalesPhase.INITIAL_CONVERSION: "phase_3_initial_conversion.yaml",
            SalesPhase.VALUE_EXPANSION: "phase_4_value_expansion.yaml",
            SalesPhase.HIGH_STAKES: "phase_5_high_stakes.yaml",
            SalesPhase.RETENTION: "phase_6_retention.yaml",
        }

        filename = phase_file_map.get(phase)
        if not filename:
            return None

        from app.modules.sales.guards.phase_profiles import get_phase_profile


        profile = get_phase_profile()
        cache_key = f"{profile.yaml_subdir}/{dir_name}/{filename}"
        _cache_enabled = os.getenv("PROMPT_CACHE_ENABLED", "true").lower() == "true"
        if _cache_enabled and cache_key in _phase_yaml_cache:
            return _phase_yaml_cache[cache_key]

        file_path = self.prompts_dir / profile.yaml_subdir / dir_name / filename
        if not file_path.is_file():
            file_path = self.prompts_dir / "sales" / "private_chat" / dir_name / filename
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f)
            if _cache_enabled:
                _phase_yaml_cache[cache_key] = config
            return config
        except Exception as e:
            logger.warning(f"[PhaseFlowEngine] 加载阶段 YAML 失败: {file_path}: {e}")
            return None

    def _parse_step_reference(self, step_ref: str, flow: Dict[str, Any]) -> Optional[str]:
        """解析 Strategist 输出的 pattern 引用

        支持格式：
        - "[Pattern: pattern_name]" -> 模式引用
        - "pattern_name" -> 直接 key 匹配
        """
        if not step_ref:
            return None

        # [Pattern: pattern_name] 模式引用
        m = re.search(r'\[Pattern:\s*(\w+)\s*\]', step_ref, re.DOTALL)
        if m:
            pattern_name = m.group(1)
            # 直接匹配（flow 键带前缀或裸键与 LLM 输出一致）
            if pattern_name in flow:
                return pattern_name
            # 添加 pattern_ 前缀（LLM 输出裸键，flow 键带前缀）
            candidate = f"pattern_{pattern_name}" if not pattern_name.startswith("pattern_") else pattern_name
            if candidate in flow:
                return candidate
            # 去除 pattern_ 前缀（LLM 输出带前缀，flow 键为裸键 — Phase 2-6 advisor_*_patterns 块）
            if pattern_name.startswith("pattern_"):
                stripped = pattern_name[len("pattern_"):]
                if stripped in flow:
                    return stripped

        # 直接是 pattern_key
        if step_ref in flow:
            return step_ref

        return None
