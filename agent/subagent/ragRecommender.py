import asyncio

import numpy as np
import pandas as pd
from langchain_core.messages import BaseMessage, AIMessage, HumanMessage
from langgraph.constants import START, END
from langgraph.graph import StateGraph
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from reptile.RAG import MoviesFaiss
from table.movies import Ratings
from tagEmbed.tagExplain import GTagFaiss
import os


class RAGRecommendState(BaseModel):
    messages : list[BaseMessage] = Field(description='历史消息')
    messageStr : str = Field(description='拼接成字符串的历史对话',default='')
    gTags :list = Field(description='匹配的gTags',default=[])
    userID :int = Field(description='用户ID')
    movies : dict[int,float] = Field(description='推荐的电影',default={})


class RAGRecommender:
    def __init__(self,movieUrl:str,gTagPth:str,moviesPth:str,GTagK:int = 10,movieRecallN :int = 100):
        '''
        使用rag 计算出用户青睐的 gtag
        在对应的gtag类别的电影当中推荐合适的电影
        '''
        self.movieEngine = create_async_engine(movieUrl)
        # gtag 数据库
        self.gtagFaiss = GTagFaiss().run(gTagPth)
        # movie detail数据库
        self.moviesFaiss = MoviesFaiss().run(moviesPth)
        # 最多发现几个类别的gtag
        self.GTagK = GTagK
        # 距离大于这个我们舍弃这个gtag
        self.GTagKThreshold = 2
        # 最多推荐多少电影
        self.movieRecallN = movieRecallN
        # graph
        self.graph = self.graphBuilder()

    def graphBuilder(self):
        ragRecommender = StateGraph(RAGRecommendState)
        ragRecommender.add_node('preprocess',self.__messageSplice())
        ragRecommender.add_node('gTagGenerate',self.__gTagBuilder())
        ragRecommender.add_node('movieGenerate',self.__movieBuilder())
        ragRecommender.add_edge(START,'preprocess')
        ragRecommender.add_edge('preprocess','gTagGenerate')
        ragRecommender.add_edge('gTagGenerate','movieGenerate')
        ragRecommender.add_edge('movieGenerate',END)
        return ragRecommender.compile()

    def __messageSplice(self):
        def messageSplice(state: RAGRecommendState):
            historyMsg = []
            for message in state.messages:
                if isinstance(message, AIMessage):
                    historyMsg.append(f'response :{message.content}')
                elif isinstance(message, HumanMessage):
                    historyMsg.append(f'Human said:{message.content}')
                else:
                    # other msg
                    continue
            historyMsgStr = '\n'.join(historyMsg)
            return {'messageStr': historyMsgStr}
        return messageSplice

    def __gTagBuilder(self):
        '''
        发现gtag的类别
        :return:
        '''
        def gTagGenerate(state:RAGRecommendState):
            gTagsDocs = self.gtagFaiss.similarity_search_with_score(state.messageStr,k=self.GTagK)
            gTags = []
            for gTagDoc,distance in gTagsDocs:
                if distance >= self.GTagKThreshold:
                    break
                gTags.append((gTagDoc.metadata['id'],gTagDoc.metadata['name']))
            return {'gTags':gTags}
        return gTagGenerate

    def __movieBuilder(self,gamma=2):
        '''
        使用匹配的gtag作为过滤条件，或者没有gtag标识的电影也是候选推荐电影集合；产生推荐电影
        k : sigmoid的参数
        :return:
        '''

        async def movieGenerate(state:RAGRecommendState):
            async def loadWatchedMovies()->set[int]:
                stat = select(Ratings.movie_id).where(Ratings.user_id == state.userID)
                async with AsyncSession(self.movieEngine) as session:
                    watched = await session.exec(stat)
                return set(watched.all())
            watched_task = asyncio.create_task(loadWatchedMovies())
            CandidateGTags = set([gTag[0] for gTag in state.gTags])
            def judgement(metadata: dict):
                gTags = metadata.get('gTags', [])
                if len(set(gTags).intersection(CandidateGTags)) > 0:
                    return True
                return False
            moviesDocs = self.moviesFaiss.similarity_search_with_score(state.messageStr,k=self.movieRecallN,filter=judgement)
            # 如果说先计算电影类别，之后在计算这些类别当中的电影，这个约束太强大导致电影数量不足的话，我们补充一些电影
            if len(moviesDocs) < self.movieRecallN:
                # 补充电影
                moviesDocsSupply = self.moviesFaiss.similarity_search_with_score(state.messageStr, k=self.movieRecallN)
                moviesDocs.extend(moviesDocsSupply)

            # 剔除已经看过的电影

            movies = []
            watched = await watched_task
            for movieDoc,distance in moviesDocs:
                if movieDoc.metadata['id'] not in watched:
                    movies.append({'movie_id': movieDoc.metadata['id'],'distance' : distance})
            notWatched = pd.DataFrame(movies)
            notWatched.set_index('movie_id',inplace=True)
            notWatched = notWatched[~notWatched.index.duplicated(keep='first')]
            # 距离转化为相似度
            dMin = np.min(notWatched['distance'])
            dMax = np.max(notWatched['distance'])
            alpha = 1e-8 #防止/0
            notWatched['distance'] = (notWatched['distance']-dMin)/(dMax-dMin +alpha)
            notWatched['distance'] = 1- notWatched['distance']**gamma
            # 可以按距离排序，取更相似的
            notWatched = notWatched.sort_values('distance',ascending=False)
            ans = notWatched['distance'].to_dict()
            return {'movies':ans}
        return movieGenerate

if __name__ == '__main__':
    conn_string = "postgresql+asyncpg://postgres@localhost:5432/movies"
    gTag = r'E:\agent\movieAGI\localData\FAISS\GTag'
    movie = r'E:\agent\movieAGI\localData\FAISS\vectors'
    recommender = RAGRecommender(movieUrl=conn_string,gTagPth=gTag,moviesPth=movie).graph
    msg = [HumanMessage(content='I am a student facing the pressure of studying and graduating. I like muscular men, and I enjoy playing video games and science fiction.')]
    res = asyncio.run(recommender.ainvoke({'messages':msg,'userID':1},debug=True))
    print(res)
