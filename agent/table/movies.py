from datetime import datetime
from enum import Enum
from typing import Optional
from datetime import date
import os
from sqlalchemy import JSON, Text, inspect, Date, BIGINT
from sqlalchemy.dialects.postgresql import JSONB,TSVECTOR
from sqlmodel import SQLModel, Field, select, Column, Session
import sqlalchemy as sa

class Genres(str, Enum):
    Adventure = 'Adventure'
    Animation = 'Animation'
    Children = 'Children'
    Comedy = 'Comedy'
    Fantasy = 'Fantasy'
    Romance = 'Romance'
    Drama = 'Drama'
    Action = 'Action'
    Crime = 'Crime'
    Thriller = 'Thriller'
    Horror = 'Horror'
    Mystery = 'Mystery'
    SciFi = 'Sci-Fi'
    IMAX = 'IMAX'
    Documentary = 'Documentary'
    War = 'War'
    Musical = 'Musical'
    Western = 'Western'
    FilmNoir = 'Film-Noir'


class GenreTable(SQLModel, table=True):
    __tablename__ = 'genres'
    __table_args__ = {'extend_existing': True,'schema': 'public'}
    id: Optional[int] = Field(primary_key=True,default = None,sa_column_kwargs={"server_default": "nextval('users_id_seq')"})
    name: str = Field(nullable=False, unique=True, description='电影类别')

class UserTable(SQLModel, table=True):
    __tablename__ = 'users'
    __table_args__ = {'extend_existing': True,'schema': 'public'}
    id: Optional[int] = Field(primary_key=True,default = None, sa_column_kwargs={"server_default": "nextval('users_id_seq')"})
    name : str = Field(nullable=False,unique=True,max_length=20)
    # 私有密码字段，使用不同的列名
    password: str = Field(
        max_length=100,
        nullable=False,
        sa_column_kwargs={
            "name": "password",  # 映射到数据库的 password 列
            "collation": "pg_catalog.default"
        }
    )
    email: str = Field(max_length=20)
    # 属性方法，控制密码访问
    @property
    def password(self):
        raise AttributeError("密码不可读")

class Preference(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: int = Field(primary_key=True)
    user_id: str = Field(description='用户id ，用来唯一的标识用户')
    genre_id: int = Field(description="类别id", foreign_key='public.genres.id')
    score: float = Field(description="用来标识对这个标签的喜爱程度")


class UserProfile(SQLModel,table=True):
    __table_args__ = {"extend_existing": True,'schema': 'public'}
    id: str = Field(default=None,primary_key=True) #主键
    user_id: int = Field(index=True,description="用户的id",foreign_key="public.users.id")
    userProfile: str = Field(description="这是一个用户的近期的用户画像，用来描述用户的品味和喜好",default="这是一个未知的新用户")
    profile_tags: dict = Field(default_factory=dict, description="结构化标签数组，包含 tag, tag_hash, source, confidence, merge_count, merged_at, last_session_id", sa_column=Column(JSONB))

class Movie(SQLModel, table=True):
    __tablename__ = 'movies'
    __table_args__ = {'extend_existing': True,'schema': 'public'}
    id: Optional[int] = Field(primary_key=True,default=None)
    title : str = Field(nullable=False, index=True)
    year : int = Field(description='年份')


class GenreMovie(SQLModel, table=True):
    __tablename__ = "genre_movies"
    __table_args__ = {'schema': 'public','extend_existing': True}

    genre_id: int = Field(foreign_key="public.genres.id", primary_key=True)
    movie_id: int = Field(foreign_key="public.movies.id", primary_key=True)
    # SQLModel 自动处理外键约束

class Ratings(SQLModel,table=True):
    __tablename__ = 'ratings'
    __table_args__ = {'extend_existing': True,'schema': 'public'}
    user_id: int = Field(foreign_key="public.users.id", primary_key=True)
    movie_id: int = Field(foreign_key="public.movies.id", primary_key=True)
    rating_score: float = Field(nullable=False)
    time:Optional[datetime] = Field(default_factory=datetime.utcnow)

class TopK(SQLModel, table=True):
    __tablename__ = 'top'
    __table_args__ = {'extend_existing': True,'schema': 'public'}
    genre_id: int = Field(primary_key=True,foreign_key="public.genres.id")
    rank: int = Field(primary_key=True)

    movie_id: int = Field(foreign_key="public.movies.id")
    time: datetime = Field(default_factory=datetime.utcnow)

class movieRecommendation(SQLModel, table=True):
    __tablename__ = "movierecommendation"
    __table_args__ = {"extend_existing": True}

    user_id: int = Field(foreign_key="public.users.id",primary_key=True)
    movie_rank: int = Field(primary_key=True)

    movie_id: int = Field(foreign_key="public.movies.id")

    rating: Optional[float] = Field(
        default=None,nullable=True
    )

    movie_version: str

    gen_time: datetime

# class MovieDetails(SQLModel, table=True):
#     __table_args__ = {"extend_existing": True}
#     id: int = Field(default=None,primary_key=True)
#     title: str = Field(nullable=False)
#     overview: str = Field(nullable=False,sa_type=Text)
#     release_date:date  = Field(default=None,nullable=True)
#     genres:list = Field(sa_column=Column(JSONB))
#     actors:list = Field(sa_column=Column(JSONB))
#     directors:list = Field(sa_column=Column(JSONB))

class MovieDetails(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: int = Field(default=None,primary_key=True)
    title: str = Field(nullable=False)
    overview: str = Field(nullable=False,sa_type=Text)
    release_date:date  = Field(default=None,nullable=True)
    genres:list = Field(sa_column=Column(JSONB))
    actors:list = Field(sa_column=Column(JSONB))
    directors:list = Field(sa_column=Column(JSONB))

    # 全文搜索向量
    search_vector: Optional[str] = Field(default=None, sa_column=sa.Column(TSVECTOR))

    # ========== 评分相关列 ==========
    avg_rating: float = Field(default=0.0, description="平均评分，由 Go 端定时刷新更新")
    rating_count: int = Field(default=0, description="评分数量")
    popularity_score: float = Field(default=0.0, description="热门度评分 = LOG(1 + rating_count)")
    rating_updated_at: Optional[datetime] = Field(default=None, description="评分数据最后更新时间")
    # =====================================

class GTag(SQLModel, table=True):
    __tablename__ = "g_tags"
    __table_args__ = {"extend_existing": True,'schema': 'public'}

    id: Optional[int] = Field(default=None, primary_key=True,)
    name: str = Field(
        sa_column=sa.Column(sa.Text, nullable=False, unique=True),
        description="tag的名称",
    )

class GTagScore(SQLModel, table=True):
    __tablename__ = "g_tag_scores"
    __table_args__ = {"extend_existing": True,'schema': 'public'}

    movie_id: int = Field(foreign_key="public.movies.id",description='tag对应的电影',primary_key=True)
    g_tag_id: int = Field(foreign_key="public.g_tags.id",description='gtag id',primary_key=True)
    relevance: float = Field(nullable=False,default='相关性')


if __name__ == '__main__':
    from sqlmodel import create_engine, SQLModel, Session
    from .config.settings import DB_URL

    engin = create_engine(DB_URL)
    SQLModel.metadata.create_all(engin)
    with Session(engin) as session:
        movies = session.exec(select(MovieDetails).where(MovieDetails.id.in_([9]))).all()
    print(movies)