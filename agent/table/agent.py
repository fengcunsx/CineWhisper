from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import SQLModel, Field, Column

# 我们的消息表应该一个用户一张表
# 字段应该有 message context, role(human,ai,summarize), context id(用来标识一个对话的顺序)
class RoleEnum(str,Enum):
    User = "user"
    AI = 'ai'
    # System = 'system'

class Theme(SQLModel,table=True):
    __table_args__ = {"extend_existing": True,'schema': 'public'}
    __tablename__ = "theme"
    id: Optional[int] = Field(default=None,primary_key=True,description='主键',sa_column_kwargs={"autoincrement": True})
    session_id: int = Field(index=True,default=None)
    user_id: str = Field(index=True,default=None)
    theme:str = Field(default=None,description='一次会话的主题')
    created_at: Optional[datetime] = Field(
        default=datetime.now(),
        nullable=False,
        description="创建时间"
    )

    updated_at: Optional[datetime] = Field(
        default=datetime.now(),
        nullable=False,
        description="最后更新时间"
    )


class SessionProfile(SQLModel, table=True):
    """会话画像表 - 存储每个会话的用户画像"""
    __table_args__ = {"extend_existing": True, 'schema': 'public'}
    __tablename__ = "session_profile"

    id: int = Field(default=None, primary_key=True, sa_column_kwargs={"autoincrement": True})
    session_id: int = Field(index=True, description='会话ID')
    user_id: str = Field(index=True, description='用户ID')
    profile_tags: dict = Field(
        default_factory=dict,
        sa_column=Column(JSONB, server_default="{}")
    )
    profile_text: str = Field(
        default="",
        description="会话画像的纯文本描述"
    )
    created_at: Optional[datetime] = Field(
        default=datetime.now(),
        nullable=False,
        description="创建时间"
    )
    updated_at: Optional[datetime] = Field(
        default=datetime.now(),
        nullable=False,
        description="最后更新时间"
    )

class ConversationHistory(SQLModel,table=True):
    __table_args__ = {"extend_existing": True,'schema': 'public'}
    id: str = Field(default=None,primary_key=True) #主键
    theme_id:int = Field(default=None,foreign_key='public.theme.id')
    message:str = Field(description="对话的历史信息")
    role:RoleEnum = Field(description="是谁发起的对话")
    idx : int = Field(description="用来标识一个会话的对话顺序")
    tag : bool = Field(default=False,description='标识是否是summary的message')

if __name__ == '__main__':
    from sqlmodel import create_engine, SQLModel, Session
    from config.settings import MSG_URL

    engin = create_engine(MSG_URL)
    SQLModel.metadata.create_all(engin)