# 我们创建一个 agent 来生成推荐
import asyncio
import json
import time
import uuid
import logging
#我们创建 reflect agent来评判我们的推荐策略
import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import List, Optional, Literal, Union, Set, Callable
import os

import requests
from dateutil.relativedelta import relativedelta
from langchain.agents import create_agent
from langchain_classic.retrievers import ContextualCompressionRetriever
from langchain_classic.retrievers.document_compressors import CrossEncoderReranker
from llm import create_chat_model
from langchain_community.cross_encoders import HuggingFaceCrossEncoder
from langchain_community.document_compressors import FlashrankRerank
from langchain_community.vectorstores import FAISS
from langchain_core.messages import HumanMessage, BaseMessage, AIMessage, SystemMessage
from langchain_core.prompts import PromptTemplate
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.constants import START, END
from langgraph.graph import StateGraph
from pydantic import BaseModel
from rapidfuzz import process, fuzz
from sqlalchemy.dialects.postgresql import ARRAY,TEXT
from sqlmodel import SQLModel, Field, select, Session, create_engine, desc
from enum import Enum
from langchain_core.documents import Document
from sqlalchemy import func, exists, and_, cast, literal_column
import pandas as pd

from middleware.StructOutputMiddleware import StructOutMiddleware
from subagent.emotionRecognition import Emotions, Emotion, EmotionClass
from timing import timer

from reptile.RAG import EmbeddingMovies
from table.movies import Ratings, UserTable, Genres, MovieDetails
from config.settings import DB_URL, MSG_URL, ZHIPU_API_KEY

os.environ.setdefault("ZHIPUAI_API_KEY", ZHIPU_API_KEY)
os.environ.setdefault('TRANSFORMERS_OFFLINE', '1')
os.environ.setdefault('HF_HUB_OFFLINE', '1')

logger = logging.getLogger(__name__)


class GenreFilter(BaseModel):
    action: Literal['Include', 'Exclude', 'None'] = Field(description='包含或者不包含')
    genres: list[Genres] = Field(description='筛选的类别', default=[])
    confidence: Union[int, str] = Field(description='置信度', default=5, le=10, ge=0)


class ActorFilter(BaseModel):
    action: Literal['Include', 'Exclude', 'None'] = Field(description='包含或者不包含')
    actors: list[str] = Field(description='筛选的演员', default=[])
    confidence: Union[int, str] = Field(description='置信度', default=5, le=10, ge=0)


class DirectorFilter(BaseModel):
    action: Literal['Include', 'Exclude', 'None'] = Field(description='包含或者不包含')
    directors: list[str] = Field(description='导演筛选条件', default=[])
    confidence: Union[int, str] = Field(description='置信度', default=5, le=10, ge=0)


class RatingFilter(BaseModel):
    action: Literal['Greater', 'Less', 'Among', 'None'] = Field(description='评分筛选条件', default='None')
    rateScore: list[float] = Field(description='电影评分，在0-5之间', default=[0])
    confidence: Union[int, str] = Field(description='置信度', default=5, le=10, ge=0)

class DataFilter(BaseModel):
    action: Literal['Greater', 'Less', 'Among', 'None'] = Field(description='日期的操作，早晚', default='None')
    data: list[date] = Field(description='操作的日期', default=[datetime(2001, 6, 27)])
    confidence: Union[int, str] = Field(description='置信度', default=5, le=10, ge=0)


class MovieFilter(BaseModel):
    '''一个movieFilter里边的筛选条件都是 and 的'''
    dataFilter: list[DataFilter] = Field(description='日期筛选条件', default=[])
    genreFilter: list[GenreFilter] = Field(description='筛选合适的电影类别', default=[])
    actorFilter: list[ActorFilter] = Field(description='筛选合适的演员参演的电影', default=[])
    directorFilter: list[DirectorFilter] = Field(description='筛选导演', default=[])
    ratingFilter: list[RatingFilter] = Field(description='电影评分筛选条件', default=[])


class MovieFilters(BaseModel):
    filters: list[MovieFilter] = Field(description='多个过滤条件，他们之间是或关系')


@dataclass
class CandidateMovie:
    movie_id: int
    sources: set[str]  # {'als', 'rag', 'condition'}
    raw_scores: dict[str, float]  # {'als': 0.83, 'rag': 0.71}
    merge_score: float  # 初步融合分
    filter_score: float  # 过滤分
    rerank_score: float  # 总分
    prediction_score: float  # 预测评分，这里avg
    popularity_score: float  # log(1+ranting_count)
    movieDetails: Optional[MovieDetails]


class RecommendState(BaseModel):
    messages: list[BaseMessage] = Field(default_factory=list, description='历史对话消息')
    user_id: str = Field(description="用户ID")
    userProfile: str = Field(description='用户画像描述', default='这是一个未知的用户')
    emotion: Emotions = Field(description='用户心情描述')
    summary_msg: str = Field(description='总结的消息，为了限制有限的上下文', default='')
    rag_movies: dict[int, float] = Field(description='rag推荐的电影', default=None)
    mcp_movies: dict[int, float] = Field(description='mcp als推荐的电影', default=None)
    movies: dict[int, CandidateMovie] = Field(description='合并之后的movie id', default=None)
    filteredMovies: dict[int, CandidateMovie] = Field(description='nlp筛选过后的 movie id', default=None)
    rerankMovies: list[CandidateMovie] = Field(description='nlp筛选过后的 movie id', default=[])
    conditionRecall: list[MovieDetails] = Field(description='二次补全的电影', default=[])
    recommend: list[MovieDetails] = Field(description='推荐的电影', default=None)

    #filter
    filter: Optional[MovieFilters] = Field(default=None, description='筛选条件,多个movieFilter之间是或的')
    filter_successful: bool = Field(default=True, description='是否成功应用全部筛选条件')
    unsuccessful_filter: Optional[MovieFilters] = Field(default=None, description='未成功的筛选条件都有哪些')


class RecommendAgentBuilder:
    def __init__(self, movieUrl: str, engine=None, rag=None, alsClient=None,
                 alsUrl: str = "http://localhost:8000/mcp", alsTransport: str = "streamable_http",
                 ConditionRecallMoviesLen: int = 5, model=None, rag_movie_count: int = 10,
                 lightWindow: int = 3, debug: bool = False, outMovie: int = 5):
        '''
        :param movieUrl: movie db url
        :param engine: 数据库 engine（可选，复用池中的）
        :param rag: FAISS 索引（可选，复用池中的）
        :param alsClient: MCP ALS client（可选，复用池中的）
        :param alsUrl: als mcp tool url
        :param alsTransport: als mcp tool form,default stramable_http
        :param ConditionRecallMoviesLen: if use a group of filter,the length of movie short than ConditionRecallMoviesLen,flag the group failed
        :param model: zhipu model
        :param rag_movie_count: rag recall movie count
        :param lightWindow: light msg count
        :param debug: show debug info
        :param outMovie: recommend movie count
        '''
        # 复用池中的 engine，或创建新的
        self.engine = engine if engine else create_engine(movieUrl)
        # 复用池中的 rag，或创建新的
        self.rag: FAISS = rag if rag is not None else EmbeddingMovies().run()
        # 复用池中的 als client，或创建新的
        if alsClient is not None:
            self._alsClient = alsClient
        else:
            self._alsClient = asyncio.run(self.mcpClientInitial(url=alsUrl, transport=alsTransport))
        # rerank
        # rag推荐的电影数量
        self.rag_movie_count = rag_movie_count
        # 当filter过后电影数量，小于多少，出发ConditionRecall
        self.conditionRecallMoviesLen = ConditionRecallMoviesLen
        # 轻量消息
        self.lightWindow = lightWindow

        # als client ，这里只有Toolcall
        self._alsClient = asyncio.run(self.mcpClientInitial(url=alsUrl, transport=alsTransport))

        # intent agent,用来生成过滤条件的参数
        self.__intentSystemPrompt = f'''
        请不要生成和用户对话，生成电影。请不要和用户对话推荐电影。
        你是一个 电影推荐系统的用户意图识别agent。根据用户的历史对话，生成 "推荐系统推荐的电影" 的过滤条件，和对应条件的置信度(0-10之间整数)。
        ** "confidence" 为 0-10之间整数,0表示不确定，10表示非常确定**
        你仅仅能生成 五种基本的电影过滤条件 或 这四种基本过滤条件的组合，基本过滤条件包括：
        1. 电影的上映日期
            日期为： yyyy-mm-dd
            操作为：
                Less    ：指定日期之前
                Greater ：指定日期之后
                Among   ：指定日期之间
        2. 电影的类别
            电影类别仅仅只能是 {' , '.join([g.value for g in Genres])}  当中的一种或多种
            操作为：
                Include ：包含的电影类别
                Exclude ：排除的电影类别
        3. 电影的导演
            电影导演为 list['导演1'，’导演2‘]，请将导演名称翻译成英文小写字母的形式；此外建议额外输出导演的中文名称，别名作为补充条件
            操作为：
                Include ：包含的电影导演
                Exclude ：排除的电影导演
        4. 电影的演员
            电影演员为 list['演员1'，’演员2‘]，请将演员名称翻译成英文小写字母的形式；此外建议额外输出演员的中文名称，别名作为补充条件
            操作为：
                Include ：包含的电影演员
                Exclude ：排除的电影演员

        5. 电影的评分
            电影的评分为 list[float] 评分在0-5之间，大于5的截断为5
            操作为
                Greater ：大于指定分数
                Less    ：小于指定分数
                Among   ：指定分数之间
        
        **如果出现一个人名，不确定他是导演还是演员，没有明确指明他是导演还是演员，请即作为导演也作为演员，并且将他们设为或关系**

        一组过滤条件是上边五种基本过滤条件当中的一个或多个组合，一组过滤条件内部是 “且” 关系 ： 条件A 且 条件B
        多组过滤条件之间是 “或”关系 ：条件组A 或 条件组B
        输出一组或多组过滤条件，例如：
            给我推荐一些喜剧或者4.5分以上的科幻电影：
                条件组1：喜剧
                条件组2：4.5以上科幻电影

        '''
        # 这里应该用一个好一点的模型
        outputMiddleWare = StructOutMiddleware(output_examples={
            '为我推出一些2019年的电影吧': MovieFilters(
                filters=[
                    MovieFilter(
                        dataFilter=[DataFilter(action='Among', data=[datetime(year=2019, month=1, day=1),
                                                                     datetime(year=2019, month=12, day=31)],
                                               confidence=8), ]
                    )
                ]
            ),
            '我喜欢新奇的东西，我渴望一段未知的旅行': MovieFilters(
                filters=[
                    MovieFilter(
                        genreFilter=[GenreFilter(action='Include', genres=[Genres.Adventure], confidence=8)]
                    )
                ]
            ),
            'jonh Lasseter这个人导演的电影烂透了，永远都是一个调调，每次看都昏昏欲睡': MovieFilters(
                filters=[
                    MovieFilter(
                        directorFilter=[DirectorFilter(action='Exclude', directors=['jonh Lasseter'], confidence=10)],
                    )
                ]
            ),
            '每次看到 Tom Handks的脸我都激动的不行 ': MovieFilters(
                filters=[
                    MovieFilter(
                        actorFilter=[ActorFilter(action='Include', actors=['Tom Hanks'], confidence=10)],
                    )
                ]
            ),
            '不包含 jams\n 思考：不好含jams。没有指明是导演还是演员，都排除':MovieFilters(
                filters=[MovieFilter(
                        actorFilter=[ActorFilter(action='Exclude', actors=['jams'], confidence=10)],
                        directorFilter=[DirectorFilter(action='Exclude', directors=['jams'], confidence=10)],
                    )]
            ),
            '我不喜欢 Meg Ryan.\t\t 思考： 用户不喜欢Meg Ryan，但不知道这个人是导演，还是演员，我们都排除': MovieFilters(
                filters=[
                    MovieFilter(
                        actorFilter=[ActorFilter(action='Exclude', actors=['Meg Ryan'], confidence=10)],
                        directorFilter=[DirectorFilter(action='Exclude', directors=['Meg Ryan'], confidence=10)],
                    )
                ]
            ),
            '今天看点什么电影好那？\t\t 思考：用户没有明确指定筛选条件，不做筛选': MovieFilters(filters=[]),
            '''
                            input:
                                    为我推荐一些新的电影，或者经典的老电影也可以，老电影的话最好是成龙演的电影
                            reason:
                                    用户希望新电影，这是一个且条件组，我应该调用工具，查看今天的日期，筛选条件为三个月之内的电影
                                    用户说老电影，最好是成龙演的，这是第二个且条件组；老电影应该是一年之前的电影，成龙是演员名称，我应该将他翻译成英文，仅仅使用小写字母表示
                                    调用工具查看今天的日期；这里为了举例子，我们假设今天是为2025-12-31
                            ''': MovieFilters(
                filters=[
                    MovieFilter(
                        dataFilter=[
                            DataFilter(action='Greater', data=[datetime(year=2025, month=9, day=1)], confidence=6)]
                    ),
                    MovieFilter(
                        actorFilter=[ActorFilter(action='Include', actors=['Jackie Chan'], confidence=10)],
                    )
                ]
            )
        }, format_model=MovieFilters)

        self._intentAgent = create_agent(
            create_chat_model(model=model, timeout=120),
            system_prompt=self.__intentSystemPrompt, debug=False,
            tools=[self.__getTimeBuilder(), self.__timeCalculate()], middleware=[outputMiddleWare])

        # 最后推荐多少电影
        self.outMovie = outMovie
        self.recommender = StateGraph(RecommendState)
        self.recommender.add_node('rag', self._ragBuilder())
        self.recommender.add_node('mcp', self._alsSparkBuilder())
        self.recommender.add_node('merge', self._mergeBuilder())
        self.recommender.add_node('intent', self._intentRecognitionBuilder())
        self.recommender.add_node('rerank', self._reRankBuilder())
        self.recommender.add_node('filter', self._filterBuilder())
        self.recommender.add_node('reRecall', self._ConditionRecallBuilder())
        self.recommender.add_node('outPipline', self._OutBuilder())
        self.recommender.add_edge(START, 'rag')
        self.recommender.add_edge(START, 'mcp')
        self.recommender.add_edge(START, 'intent')
        self.recommender.add_edge('intent', 'merge')
        self.recommender.add_edge('rag', 'merge')
        self.recommender.add_edge('mcp', 'merge')
        self.recommender.add_edge('merge', 'filter')
        self.recommender.add_edge('filter', 'rerank')

        # 条件边，如果电影不够了，重新召回
        self.recommender.add_conditional_edges('rerank', lambda state: 'rerecall'
        if len(state.rerankMovies) < outMovie else 'outPipline', {
                                                   'rerecall': 'reRecall',
                                                   'outPipline': 'outPipline',
                                               })

        self.recommender.add_edge('reRecall', 'outPipline')
        self.recommender.add_edge('outPipline', END)
        self.graph = self.recommender.compile(debug=debug)

    async def run(self, state: RecommendState):
        return await self.graph.ainvoke(state)

    @staticmethod
    async def mcpClientInitial(url: str = "http://localhost:8000/mcp",
                               transport: str = "streamable_http") -> MultiServerMCPClient:
        recommendClient = MultiServerMCPClient(
            {
                "recommend": {
                    "url": url,
                    "transport": transport,
                },
            }
        )
        # mcp 推荐的tool
        mcpTools = await recommendClient.get_tools()
        return recommendClient

    @staticmethod
    def __getTimeBuilder():
        def getTime() -> str:
            '''返回今天的日期 yyyy-mm-dd格式'''
            dateTime = datetime.now()
            return f'{dateTime.year}-{dateTime.month}-{dateTime.day}'

        return getTime

    @staticmethod
    def __timeCalculate():
        def timeCalculate(time: str, action: str, year_gap: str = None, month_gap: str = None,
                          day_gap: str = None) -> str:
            '''
            计算距离time这个日期gap时间的新的日期
            :param time: 要计算的日期 'yyyy-mm-dd'格式
            :param action: 只能是 'before' 或者 'after' before返回 time-gap ,after返回 time+gap
            :param year_gap: 年日期差，没有为None
            :param month_gap: 月日期差，没有为None
            :param day_gap: 日日期差，没有为None
            :return: 新的日期
            '''
            t = time.split('-')
            year = int(t[0])
            month = int(t[1])
            day = int(t[2])
            _d: int = 0 if day_gap is None else int(day_gap)
            _m: int = 0 if month_gap is None else int(month_gap)
            _y: int = 0 if year_gap is None else int(year_gap)
            d = datetime(year, month, day)
            if action == 'before':
                new_d = d - relativedelta(years=_y, months=_m, days=_d)
            elif action == 'after':
                new_d = d + relativedelta(years=_y, months=_m, days=_d)
            else:
                new_d = d
            return f'{new_d.year}-{new_d.month}-{new_d.day}'

        return timeCalculate

    def __ragPromptTool(self,state:RecommendState)->str:
        '''
        生成rag的输入
        :param state:
        :return:
        '''
        ragPrompt = PromptTemplate.from_template('''
            用户的观影偏好为：{user_profile}
            用户的心情为：{emotions}
            用户的历史对话为：{history_msg}
        ''')
        content = ragPrompt.format(
            user_profile=state.userProfile,
            emotions=';'.join(
                [emotion.emotion.value + f'confidence: {emotion.score}' for emotion in state.emotion.emotions]),
            history_msg='\n\n'.join(
                [f"{'user' if isinstance(msg, HumanMessage) else 'ai'} : {msg.content}" if not msg.id.startswith(
                    'recommend') else '' for msg in state.messages]),
        )
        return content

    def __ragRerankTool(self,id:list[int],docs: list[str],query: str)->pd.DataFrame:
        '''
        对文档进行rerank ，返回归一化分数的df
        :param docs: docs
        :param query: query question
        :return: [(idx,score) ],max_score,min_score
        '''
        max_score = None
        min_score = None
        url = "https://open.bigmodel.cn/api/paas/v4/rerank"
        api = os.environ["ZHIPUAI_API_KEY"]
        headers = {
            "Authorization": f"{api}",
            "Content-Type": "application/json"
        }
        payload = {
            "request_id": str(uuid.uuid4()),  # 唯一标识
            "model": 'Rerank',
            "query": query,
            "documents": docs,
            "return_raw_scores": True
        }
        response = requests.post(url, json=payload, headers=headers)
        result = response.json().get("results", [])
        ans = {}
        for item in result:
            ans[item["index"]]=item["relevance_score"]
            max_score = item["relevance_score"] if max_score is None else max(max_score, item["relevance_score"])
            min_score = item["relevance_score"] if min_score is None else min(min_score, item["relevance_score"])
        df = pd.DataFrame({'id':id})
        score = pd.Series(ans)
        df['score'] = score
        df.set_index('id',inplace=True)
        df = (max_score-df)/(max_score-min_score+1e-7)
        return df

    def _ragBuilder(self):
        async def RAGRecommend(state: RecommendState):
            with timer("RecommendAgent.rag"):
                '''将用户的对话和用户画像来rag的推荐电影'''
                content = self.__ragPromptTool(state)
                moviesDocuments = self.rag.similarity_search(content, self.rag_movie_count)
                movies_id = []
                movies_doc = []
                for m in moviesDocuments:
                    movies_id.append(m.metadata['id'])
                    movies_doc.append(f'''演员 {' '.join(m.metadata.get('actor') or [])} \n 导演 {' '.join(m.metadata.get('director') or [])} \n 电影详情{m.page_content}''')
                moviesDF=self.__ragRerankTool(movies_id, movies_doc,content)
                # 过滤掉已经看过的电影
                with Session(self.engine) as session:
                    stat = select(Ratings.movie_id).where(Ratings.user_id == state.user_id)
                    moviesRatted = session.exec(stat).all()
                moviesIdx :set[int]= set(moviesDF.index.to_list()) - set(moviesRatted)
                moviesDF = moviesDF.loc[list(moviesIdx),:]
                return {'rag_movies': moviesDF['score'].to_dict()}
        return RAGRecommend

    def _alsSparkBuilder(self):
        async def SparkRecommend(state: RecommendState):
            with timer("RecommendAgent.mcp"):
                ''' 根据用户id mcp als来推荐电影 '''
                # 这里也可以写成rpc
                async with self._alsClient.session("recommend") as session:
                    movieRec = await session.call_tool('recommend', {"userID": state.user_id})
                movies = movieRec.structuredContent.get('result', [])
                movies = {k: v for k, v in movies}
                return {'mcp_movies': movies}

        return SparkRecommend

    def _mergeBuilder(self, w_score=0.5, w_bound=0.05):
        '''
        :param w_score: 多种推荐方式的融合权重
        :param w_bound: bound权重
        :return:
        '''
        '''合并多种推荐方式的结果'''

        async def mergeRecommend(state: RecommendState):
            with timer("RecommendAgent.merge"):
                candidates: dict[int, CandidateMovie] = {}
                # als
                for movie_id, score in state.mcp_movies.items():
                    c = candidates.setdefault(movie_id,
                                              CandidateMovie(movie_id=movie_id, sources=set(), raw_scores={},
                                                             merge_score=0.0, filter_score=0.0, movieDetails=None,
                                                             popularity_score=0.0, prediction_score=0.0, rerank_score=0.0)
                                              )
                    c.sources.add('als')
                    c.raw_scores['als'] = score
                # rag
                for movie_id, score in state.rag_movies.items():
                    c = candidates.setdefault(movie_id,
                                              CandidateMovie(movie_id=movie_id, sources=set(), raw_scores={},
                                                             merge_score=0.0, filter_score=0.0, movieDetails=None,
                                                             popularity_score=0.0, prediction_score=0.0, rerank_score=0.0)
                                              )
                    c.sources.add('rag')
                    c.raw_scores['rag'] = score
                # 计算merge score
                for movie_id, movies in candidates.items():
                    for _, v in movies.raw_scores.items():
                        candidates[movie_id].merge_score += w_score * v
                    candidates[movie_id].merge_score += w_bound * (len(movies.raw_scores) - 1)

                # select form db
                stat = select(MovieDetails).where(MovieDetails.id.in_(candidates.keys()))
                with Session(self.engine) as session:
                    mds = session.exec(stat).all()
                for m in mds:
                    candidates[m.id].movieDetails = m

                # prediction_score(avg score) & popularity_score
                all_movies = candidates.keys()
                stmt = select(
                    MovieDetails.id,
                    MovieDetails.avg_rating,
                    MovieDetails.rating_count,
                    MovieDetails.popularity_score
                ).where(MovieDetails.id.in_(all_movies))
                with Session(self.engine) as session:
                    movieInfo = session.exec(stmt).all()
                for info in movieInfo:
                    movie_id, avg_score, count,popularity = info
                    candidates[movie_id].prediction_score = avg_score
                    candidates[movie_id].popularity_score = popularity
                return {'rag_movies': {}, 'mcp_movies': {}, 'movies': candidates}

        return mergeRecommend

    def _intentRecognitionBuilder(self):
        '''识别用户的自然语言的电影筛选条件'''

        # 可以筛选电影的上映时间，电影类别，导演，演员
        async def intentRecognitionRecommend(state: RecommendState):
            with timer("RecommendAgent.intent_recognition"):
                '''使用nlp为后边的筛选函数，筛选出合适的参数'''
                # 添加轻量化的消息
                msg = [HumanMessage(content=state.summary_msg)]
                msg.extend(state.messages[-min(self.lightWindow, len(state.messages) - 1):])
                filterMessages = self._intentAgent.invoke({'messages': msg})
                movieFilters = filterMessages.get('structured_response', None)
                if movieFilters is None:
                    logger.warning('解析自然语言的用户电影筛选要求失败')
                return {'filter': movieFilters}

        return intentRecognitionRecommend

    def _filterBuilder(self, and_filter_weight=4):
        '''
            :arg
            filter_weight: 满足一个筛选条件，置信度的计算权重
            一个电影筛选函数，根据llm根据用户的对话历史和画像筛选出
        '''

        # 可以筛选电影的上映时间，电影类别，导演，演员
        def filterRecommend(state: RecommendState):
            with timer("RecommendAgent.filter"):
                '''
                    应用之前产生的参数筛选电影
                '''
                '''
                filter example
                #     [[('dataFilter',
                #        DataFilter(action='Greater', data=[datetime.date(2015, 12, 31)], confidence=9)),
                #       ('actorFilter',
                #        ActorFilter(action='Include', actors=['leonardo dicaprio'], confidence=10))],
                #
                #      [('genreFilter',
                #        GenreFilter(action='Include', genres=[<Genres.Comedy: 'Comedy'>], confidence=9)),
                #       ('dataFilter',
                #        DataFilter(action='Greater', data=[datetime.date(2025, 10, 1)], confidence=7))]]

                '''
                # nlp没有筛选条件
                if state.filter is None or (len(state.filter.filters) == 0):
                    return {'filteredMovies': state.movies, "movies": {}}

                # 应用筛选条件，对于每个筛选条件内部组内部，我们使用置信度进行筛选
                all_filter = []
                for filters in state.filter.filters:
                    cur_filter = []
                    if len(filters.genreFilter) > 0:
                        for f in filters.genreFilter:
                            cur_filter.append(('genreFilter', f))
                    if len(filters.dataFilter) > 0:
                        for f in filters.dataFilter:
                            cur_filter.append(('dataFilter', f))
                    if len(filters.directorFilter) > 0:
                        for f in filters.directorFilter:
                            cur_filter.append(('directorFilter', f))
                    if len(filters.actorFilter) > 0:
                        for f in filters.actorFilter:
                            cur_filter.append(('actorFilter', f))
                    if len(filters.ratingFilter) > 0:
                        for f in filters.ratingFilter:
                            cur_filter.append(('ratingFilter', f))
                    sorted(cur_filter, key=lambda f: int(f[1].confidence), reverse=True)
                    all_filter.append(cur_filter)

                def unionFilter(values:list,action:str,fileGetter:Callable,normalize = False,rapid:bool = False):
                    '''
                    :param values: filter values;such as ['Action',"Sci-Fi]
                    :param action: action to filter;such as 'Include','Exclude',''
                    :param fileGetter: get movie file,such as genre for Movies filter: movieDetails.genres
                    :param normalize: lower str
                    :param rapid: name of actor or director 模糊匹配
                    :return: movies {movie_id:movieDetails}
                    '''
                    new_movies = {}
                    if normalize:
                        [v.lower() for v in values]
                    values = set(values)

                    def judgement(m):
                        match action:
                            case 'Include':
                                return bool(values & set(m))
                            case 'Exclude':
                                return not bool(values & set(m))
                            case _:
                                return False

                    def fuzzy_any_in_set(
                            names_input: list[str],
                            name_set: set[str],
                            threshold: int = 70,
                    ) -> bool:
                        """
                        判断用户输入的 names_input 中，是否存在任意一个
                        能与 name_set 中的某个 name 进行模糊匹配（>= threshold）
                        返回:
                            True  -> 至少命中一个
                            False -> 一个都未命中
                        """
                        if not names_input or not name_set:
                            return False
                        # 预处理

                        for user_name in names_input:
                            match, score, _ = process.extractOne(
                                user_name,
                                name_set,
                                scorer=fuzz.token_sort_ratio,
                            )

                            if score >= threshold:
                                return True

                        return False

                    for movie_id, movie in state.movies.items():
                        # 筛选
                        if rapid: #  模糊
                            if movie.movieDetails is None or fuzzy_any_in_set(fileGetter(movie.movieDetails),values):
                                new_movies[movie_id] = movie
                        else: # 精准
                            if movie.movieDetails is None or judgement(fileGetter(movie.movieDetails)):
                                new_movies[movie_id] = movie
                    return new_movies

                def genreFilter(f: GenreFilter):
                    '''类别筛选'''
                    new_movies = unionFilter(f.genres,f.action,lambda movie:movie.genres)
                    return new_movies

                def actorFilter(f: ActorFilter):
                    new_movies = unionFilter(f.actors,f.action,lambda movie:movie.actors,normalize=True,rapid=True)
                    return new_movies

                def directorFilter(f: DirectorFilter):
                    new_movies = unionFilter(f.directors,f.action,lambda movie:movie.directors,normalize=True,rapid=True)
                    return new_movies

                def comparableFilter(values:list,action:str,fileGetter:Callable):
                    '''
                    :param values: filter values;such as [date(2024,12,1)]
                    :param action: action to filter;such as 'Less'
                    :param fileGetter: get movie file,such as data for Movies filter: movieDetails.date
                    :return: movies {movie_id:movieDetails}
                    '''
                    new_movies = {}
                    def judgement(m):
                        match action:
                            case 'Less':
                                return m <= values[0]
                            case 'Greater':
                                return m >= values[0]
                            case 'Among':
                                return min(values[0], values[1]) <= m <= max(values[0], values[1])
                            case _:
                                return True  # 默认不使用筛选条件
                    for movie_id, movie in state.movies.items():
                        # 筛选
                        file = fileGetter(movie)
                        if file is None or judgement(file):
                            new_movies[movie_id] = movie
                    return new_movies

                def dataFilter(f: DataFilter):
                    new_movies = comparableFilter(f.data,f.action,lambda movie:movie.movieDetails.release_date)
                    return new_movies

                def ratingFilter(f: RatingFilter):
                    new_movies = comparableFilter(f.rateScore,f.action,lambda movie:movie.movieDetails.avg_rating)
                    return new_movies

                filter_map = {'dataFilter': dataFilter, 'genreFilter': genreFilter, 'actorFilter': actorFilter,
                              'directorFilter': directorFilter, 'ratingFilter': ratingFilter}

                def filterCondition(filters: list[
                    (str, Union[DataFilter, GenreFilter, ActorFilter, DirectorFilter, RatingFilter])]) -> (
                        dict[int, CandidateMovie], bool, int):
                    '''应用一个moviefilter'''
                    filter_successful = True
                    new_movies = dict(state.movies)  # 每个 OR 分组独立从完整候选池开始
                    motivateFactors = 1  # 筛选条件组的激励倍数
                    for i, f in enumerate(filters):
                        matched_movies = filter_map[f[0]](f[1])
                        # AND 组内累计取交集，后续条件不能重新引入已排除的电影
                        new_movies = {
                            movie_id: movie for movie_id, movie in new_movies.items()
                            if movie_id in matched_movies
                        }
                        # 累计交集不足阈值时，保留现有整组失败并进入补召回的策略
                        if len(new_movies) < self.conditionRecallMoviesLen:
                            new_movies = {}
                            filter_successful = False
                            break
                        else:
                            # 满足一个条件激励 and_filter_weight倍
                            motivateFactors *= and_filter_weight
                    return new_movies, filter_successful, motivateFactors

                # 存储过滤之后的电影
                filtered: dict[int, CandidateMovie] = {}
                # 存储没有成功的筛选条件
                unsuccessful: list = []
                for i, filters in enumerate(all_filter):
                    new_movies, filter_successful, motivateFactors = filterCondition(filters)
                    for movie_id, movie in new_movies.items():
                        filtered.setdefault(movie_id, movie)
                        filtered[movie_id].filter_score += motivateFactors
                    if not filter_successful:
                        unsuccessful.append(state.filter.filters[i])
                unsuccessful_filter = MovieFilters(filters=unsuccessful)
                # unsuccessful_filter = MovieFilters(filters=[
                #     MovieFilter(genreFilter=[GenreFilter(action='Include', genres=[Genres.Comedy], confidence=5)])])
                return {'filteredMovies': filtered, 'unsuccessful_filter': unsuccessful_filter}

        return filterRecommend

    def _ConditionRecallBuilder(self):
        '''如果nlp筛选的电影数量不足，就从全部的电影当中找一些'''

        # ---------- JSONB include / exclude 通用处理 ----------
        def apply_jsonb(stmt, column, values, action):
            if not values or action == "None":
                return stmt
            values = [v.value if isinstance(v, Enum) else str(v) for v in values]  # enum / 其他类型兜底
            values_array = cast(values, ARRAY(TEXT))

            if action == "Include":
                return stmt.where(column.op("?|")(values_array))

            if action == "Exclude":
                return stmt.where(~column.op("?|")(values_array))

            return stmt

        # ---------- 可比的 ----------
        def apply_comparable(stmt, column, values, action):
            if not values or action == "None":
                return stmt

            if action == "Greater":
                stmt = stmt.where(column >= values[0])
            elif action == "Less":
                stmt = stmt.where(column <= values[0])
            elif action == "Among":
                low, high = sorted(values)
                stmt = stmt.where(column.between(low, high))
            return stmt

        def apply_fuzzy_tool(values, action) -> str:
            '''
            这里是构建搜索列的搜索查询条件的函数
            :param values:
            :param action:
            :return:
            '''
            if not values or action == "None":
                return ""
            values: list[str] = [f'(\"{v.value})\"' if isinstance(v, Enum) else str(v) for v in values]  # enum / 其他类型兜底
            stmt = ''
            if action == "Include":
                return f"( {' OR '.join(values)} )"

            if action == "Exclude":
                values = [f' {v} ' for v in values]
                return f' NOT ({" OR ".join(values)})'
            return stmt

        def apply_fuzzy(stmt, actors: list[ActorFilter], directors: list[DirectorFilter]):
            conditions = []
            for actor in actors:
                condition = apply_fuzzy_tool(actor.actors, actor.action)
                if condition:
                    conditions.append(condition)
            for director in directors:
                condition = apply_fuzzy_tool(director.directors, director.action)
                if condition:
                    conditions.append(condition)

            if len(conditions) == 0:
                return stmt

            cond = " AND ".join(c for c in conditions)
            ts_query = func.websearch_to_tsquery('simple', cond)
            search_vec_col = literal_column("search_vector")
            stmt = stmt.where(
                search_vec_col.op('@@')(ts_query)  # @@ 操作符
            ).order_by(
                desc(
                    func.ts_rank_cd(
                        search_vec_col,
                        ts_query,
                        6  # 规范化：文档长度 + 唯一词数
                    )
                )
            )
            return stmt


        # 精确搜索
        def filterTool(
                filters: MovieFilter,
                k: int,
                exist: list[int],
        ) -> list[int]:
            """
            根据 MovieFilter 对电影进行硬过滤（AND 语义），
            返回 [(movie_id, avg_rating), ...]
            """

            # ---------- 聚合指标 ----------
            # avg_rating = func.avg(Ratings.rating_score).label("avg_rating")

            # ---------- 基础查询 ----------
            stmt = (
                select(MovieDetails.id, MovieDetails.avg_rating)
                # .select_from(MovieDetails)
                # .outerjoin(Ratings, Ratings.movie_id == MovieDetails.id)
                .where(~MovieDetails.id.in_(exist))
                # .group_by(MovieDetails.id)
            )


            for g in filters.genreFilter:
                stmt = apply_jsonb(stmt, MovieDetails.genres, g.genres, g.action)

            for a in filters.actorFilter:
                stmt = apply_jsonb(stmt, MovieDetails.actors, a.actors, a.action)

            for d in filters.directorFilter:
                stmt = apply_jsonb(stmt, MovieDetails.directors, d.directors, d.action)

            # ---------- 日期过滤 ----------
            for f in filters.dataFilter:
                stmt = apply_comparable(stmt, MovieDetails.release_date, f.data, f.action)

            for r in filters.ratingFilter:
                stmt = apply_comparable(stmt, MovieDetails.avg_rating, r.rateScore, r.action)

            # ---------- 排序 + 截断 ----------
            stmt = stmt.order_by(desc(MovieDetails.avg_rating)).limit(k)

            # ---------- 执行 ----------
            with Session(self.engine) as session:
                ids = session.exec(stmt).all()
                ids = [id[0] for id in ids]
            return ids

        # 使用搜索列，模糊搜搜
        def fuzzyTool(
                filters: MovieFilter,
                k: int,
                exist: list[int],
        ) -> list[int]:
            """
            根据 MovieFilter 对电影进行硬过滤（AND 语义），
            返回 [(movie_id, avg_rating), ...]
            """

            # ---------- 聚合指标 ----------
            # avg_rating = func.avg(Ratings.rating_score).label("avg_rating")

            # ---------- 基础查询 ----------
            stmt = (
                select(MovieDetails.id, MovieDetails.avg_rating)
                # .select_from(MovieDetails)
                # .outerjoin(Ratings, Ratings.movie_id == MovieDetails.id)
                .where(~MovieDetails.id.in_(exist))
                # .group_by(MovieDetails.id)
            )


            for g in filters.genreFilter:
                stmt = apply_jsonb(stmt, MovieDetails.genres, g.genres, g.action)

            # ---------- 日期过滤 ----------
            for f in filters.dataFilter:
                stmt = apply_comparable(stmt, MovieDetails.release_date, f.data, f.action)

            for r in filters.ratingFilter:
                stmt = apply_comparable(stmt, MovieDetails.avg_rating, r.rateScore, r.action)

            # 对于演员和导演，我们使用模糊搜索
            stmt = apply_fuzzy(stmt,filters.actorFilter,filters.directorFilter)


            # ---------- 排序 + 截断 ----------
            stmt = stmt.order_by(desc(MovieDetails.avg_rating)).limit(k)

            # ---------- 执行 ----------
            with Session(self.engine) as session:
                ids = session.exec(stmt).all()
                ids = [id[0] for id in ids]
            return ids

        # 可以筛选电影的上映时间，电影类别，导演，演员
        async def filterRecommend(state: RecommendState):
            with timer("RecommendAgent.reRecall"):
                '''对于没有应用成功的filter，我们使用查抄符合条件的推荐'''

                # 还需要推荐多少电影
                n = self.outMovie - len(state.filteredMovies)
                ragPrompt = PromptTemplate.from_template('''
                    用户的观影偏好为：{user_profile}
                    用户的心情为：{emotions}
                    用户的历史对话为：{history_msg}
                ''')
                # ---------- 用户看过的电影（硬规则） ----------
                async def watched(user_id) -> list[int]:
                    stmt = select(Ratings.movie_id).where(
                        Ratings.user_id == user_id,
                    )
                    with Session(self.engine) as session:
                        ids = session.exec(stmt).all()
                    return ids

                watch_task = asyncio.create_task(watched(state.user_id))
                content = ragPrompt.format(
                    user_profile=state.userProfile,
                    emotions=';'.join(
                        [emotion.emotion.value + f'confidence: {emotion.score}' for emotion in state.emotion.emotions]),
                    history_msg='\n\n'.join(
                        [f"{'user' if isinstance(msg, HumanMessage) else 'ai'} : {msg.content}" for msg in state.messages]),
                )
                # 当前推荐的电影id
                recommend_id = [m.movie_id for m in state.rerankMovies]
                watched = await watch_task
                avoid = recommend_id + watched
                def avoid_filter(metadata: dict):
                    return metadata.get('id') not in avoid
                # nlp没有筛选条件没有未成功的，随便补充一些
                if state.unsuccessful_filter is None or len(state.unsuccessful_filter.filters) == 0:

                    supply = self.rag.similarity_search(content, n, fetch_k=400,
                                                                   filter=avoid_filter)
                    supply_ids = [doc.metadata['id'] for doc in supply]
                else:
                    # 初次补全，在全部电影当中找出候选的电影，相似度高的补充
                    movieCandidates = set()
                    for f in state.unsuccessful_filter.filters:
                        movieCandidates.update(filterTool(f, n, avoid))

                    # 精确搜索数据不够，我们使用搜索列搜索
                    if len(movieCandidates) <= int(n):
                        for f in state.unsuccessful_filter.filters:
                            movieCandidates.update(fuzzyTool(f, n, avoid))

                    # # 如果初次补全不够的话，就再次补全，再次补全不在应用筛选条件，仅仅返回相似度高的结果
                    if len(movieCandidates) < n:
                        supply2 = self.rag.similarity_search(content, n - len(movieCandidates), fetch_k=400,
                                                                   filter=avoid_filter)
                        movieCandidates.update([doc.metadata['id'] for doc in supply2])
                    supply_ids = list(movieCandidates)[:min(len(movieCandidates), n)]
                with Session(self.engine) as session:
                    stmt = select(MovieDetails).where(MovieDetails.id.in_(supply_ids))
                    supply_movies = session.exec(stmt).all()
                ids = []
                docs = []
                # 记录id->movie detail
                map = {}
                for m in supply_movies:
                    ids.append(m.id)
                    docs.append(f'''演员:{' '.join(m.actors or [])} \n 导演:{' '.join(m.directors or [])} \n 电影详情:{m.overview}''')
                    map[m.id] = m
                df = self.__ragRerankTool(ids,docs,content)
                return {'conditionRecall': [map[m] for m in df.index.to_list()]}

        return filterRecommend

    def _reRankBuilder(self):
        def rerank(state: RecommendState):
            with timer("RecommendAgent.rerank"):
                '''对recall和过滤的电影进行重排序'''
                if len(state.filteredMovies) == 0:
                    return {'rerankMovies': []}

                # rank
                for movie_id, movie in state.filteredMovies.items():
                    movie.rerank_score = 0.4 * movie.filter_score + 0.3 * movie.merge_score + 0.2 * float(
                        movie.prediction_score) + 0.1 * movie.popularity_score

                movies = sorted(state.filteredMovies.items(), key=lambda item: item[1].rerank_score, reverse=True)[
                         :self.outMovie]
                movies = [m[1] for m in movies]
                return {'rerankMovies': movies}

        return rerank

    def _OutBuilder(self):
        '''输出，合并潜在的补全电影'''

        def outPipline(state: RecommendState):
            with timer("RecommendAgent.outPipline"):
                recommendMovies: list[MovieDetails] = []
                recommendMovies.extend([m.movieDetails for m in state.rerankMovies])
                recommendMovies.extend(state.conditionRecall)
                return {'recommend': recommendMovies}

        return outPipline


if __name__ == '__main__':
    logging.getLogger().setLevel(logging.INFO)
    msg = [
        HumanMessage('下午好'),
        AIMessage('下午好，今天有什么要分享的'),
        HumanMessage('今天考试终于考完了，我好开心'),
        AIMessage('恭喜你，不用在担心考试了，这下可以好好享受一些假期了'),
        HumanMessage('我好喜欢话剧或者喜剧啊'),
        AIMessage('假期到了，我有大量的闲暇世界，给我推荐一些电影吧！要不要我推荐一下'),
        HumanMessage('好啊，快给我推荐一些')
    ]
    state = RecommendState(
        messages=msg,
        user_id='1',
        userProfile='这是一个学生，渴望甜甜的恋爱',
        emotion=Emotions(
            emotions=[Emotion(emotion=EmotionClass.happy, score=0.8), Emotion(emotion=EmotionClass.joyful, score=0.8)]),
        summary_msg='用户最近有考试，用户考试之后就会迎来长长的寒假，用户考试有数据结构，操作系统，deep learning，database'
    )
    agent = RecommendAgentBuilder(movieUrl=DB_URL, debug=True)
    res = asyncio.run(agent.run(state))
    print(res)
    for k, v in res.items():
        print(k, v)
