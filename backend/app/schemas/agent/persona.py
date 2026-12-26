from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class ContactInfo(BaseModel):
    """
    联系信息
    """
    model_config = ConfigDict(extra="ignore")
    link: Optional[str] = Field(None, description="联系链接")
    phone: Optional[str] = Field(None, description="电话号码")


class Persona(BaseModel):
    """
    人设数据
    """
    model_config = ConfigDict(extra="ignore")
    persona_id: str = Field(..., description="人设唯一标识")
    role_type: str = Field(..., description="角色类型")
    name: str = Field(..., description="人设名称")
    team_id: Optional[str] = Field(None, description="服务团队ID")
    language: str = Field(default="en-US", description="人设语言")
    contact_info: Optional[ContactInfo] = Field(None, description="联系信息")
    timezone_or_country: Optional[str] = Field(None, description="时区或国家")
    traits: List[str] = Field(default_factory=list, description="人设特征列表")
    core_responsibilities: List[str] = Field(default_factory=list, description="角色核心职责列表")
    expertise_areas: List[str] = Field(default_factory=list, description="专业领域列表")
    backstory: Optional[str] = Field(None, description="背景故事")
    tone_style: Optional[str] = Field(None, description="对话语气风格")
    style_guide: Optional[str] = Field(None, description="口语风格")
    role_definition: Optional[str] = Field(default=None, description="角色定义，英文描述性文本，描述该角色的性格、立场与行为特征")
    reply_example: Optional[str] = Field(default=None, description="回复示例，供LLM参考输出格式")
    created_at: datetime = Field(default_factory=datetime.now, description="创建时间")
    updated_at: datetime = Field(default_factory=datetime.now, description="更新时间")

    # 数据库扩展字段（与 team.json 中 persona 结构对齐）
    id: Optional[int] = Field(default=None, description="角色数据库ID")
    phone: Optional[str] = Field(default=None, description="角色电话号码")
    status: Optional[int] = Field(default=1, description="角色状态 (1=启用)")
    pid: Optional[int] = Field(default=None, description="项目ID")
    created_time: Optional[str] = Field(default=None, description="创建时间")
    role: Optional[str] = Field(default=None, description="Peer Advocate 子角色类型: Devoted-student / Senior-Student")
   

