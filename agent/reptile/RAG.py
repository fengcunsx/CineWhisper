import asyncio
import json
import logging

import tqdm
from sqlmodel import SQLModel, Field, create_engine, Session
from langchain_community.vectorstores import FAISS
from agent.embeddings import ZhipuEmbeddings
import os
from sqlalchemy import func
from table.movies import MovieDetails, GTagScore, Ratings
from tqdm import tqdm
# 计算电影向量，存储在Faiss当中

class EmbeddingMovies:

    def __init__(self, url=None, pth=None):
        from config.settings import DB_URL, FAISS_INDEX_PATH, ZHIPU_API_KEY
        self.url = DB_URL if url is None else url
        self.engine = create_engine(self.url)
        self.batch = 1 # 我们500条数据处理一次
        self.pth = FAISS_INDEX_PATH if pth is None else pth
        self.vectors = None
        # self.embeddings = OpenAIEmbeddings(model="deepseek-embedding")
        self.embeddings = ZhipuEmbeddings(model="embedding-3", api_key=ZHIPU_API_KEY)

    def read_data(self):
        with Session(self.engine) as session:
            # 先查询总记录数（非常快，不会加载数据）
            total_count = session.scalar(select(func.count()).select_from(MovieDetails))

            stam = select(MovieDetails)
            result = session.exec(stam).yield_per(self.batch)

            movies = []
            # 用 tqdm 包裹 result 迭代器
            for movieDetails in tqdm(result, total=total_count, desc="Processing movies", unit="row"):
                try:
                    movies.append(movieDetails[0])
                except Exception as e:
                    print(e)

                if len(movies) % self.batch == 0:
                    self.handle_data(movies)
                    movies = []

            if len(movies) > 0:
                self.handle_data(movies)

    def format_movie(self,movieDetails: list[MovieDetails]):
        overview = list()
        genres = list()
        for detail in movieDetails:
            overview.append(
                f'''
                    movie name: {detail.title},
                    director: {' '.join(detail.directors) if detail.directors else 'unknown director'},
                    actor: {' '.join(detail.actors) if detail.actors else 'unknown actor'},
                    movie overview: {detail.overview},
                '''
            )
            genres.append({
                'genre':detail.genres,
                'id':detail.id,
                'actor':detail.actors,
                'director':detail.directors,
                'gTags':[],
            })
        return overview, genres

    def embedding(self,movieDetails: list[str],movieMetadata: list[dict]):
        if self.vectors is None:
            self.vectors = FAISS.from_texts(movieDetails,embedding=self.embeddings,metadatas=movieMetadata)
        else:
            self.vectors.add_texts(movieDetails,embedding=self.embeddings,metadatas=movieMetadata)

    def handle_data(self,movieDetails: list[MovieDetails]):
        overview, genres = self.format_movie(movieDetails)
        self.embedding(overview,genres)

    def complete_Movies(self):
        '''补充再次添加movie details当中的电影'''
        index_to_docstore_id = self.vectors.index_to_docstore_id
        # 已经存在的movie id
        all_id = []
        for _, docstore_id in index_to_docstore_id.items():
            movieDoc = self.vectors.get_by_ids([docstore_id])[0]
            all_id.append(movieDoc.metadata['id'])

        with Session(self.engine) as session:
            stam = select(MovieDetails).where(~MovieDetails.id.in_(all_id))
            movies = session.exec(stam)
            # 用 tqdm 包裹 result 迭代器
            candidate = []
            for movieDetails in tqdm(movies,desc="Processing movies", unit="row"):
                try:
                    candidate.append(movieDetails[0])
                except Exception as e:
                    print(e)

                if len(candidate) % self.batch == 0:
                    try:
                        self.handle_data(candidate)
                    except Exception as e:
                        movie_failed = [f'{m.id}: {m.title}' for m in candidate]
                        logging.info(f'error: {" ".join(movie_failed)}')
                        candidate = []
                        continue
                    candidate = []

            if len(candidate) > 0:
                self.handle_data(candidate)


    async def __addGtagTools(self, docstore_id:str, threshold:float, KGtag:int):
        try:
            movieDoc = self.vectors.get_by_ids([docstore_id])[0]
            stat = select(GTagScore.g_tag_id).where(GTagScore.movie_id == movieDoc.metadata['id']).where(
                GTagScore.relevance >= threshold).order_by(GTagScore.relevance.desc())
            if KGtag > 0:
                stat = stat.limit(KGtag)
            with Session(self.engine) as session:
                gtagIDS = session.exec(stat).all()
            gtagIDS = [gtagID[0] for gtagID in gtagIDS]
            movieDoc.metadata['gTags'] = gtagIDS
            logging.info(f'movie: {movieDoc.metadata["id"]} 添加：\t {gtagIDS}')
        except Exception as e:
            raise f"添加{docstore_id}时发生错误: "+ e

    def addGtag(self, threshold: float = 0.5, KGtag: int = -1):
        '''
            添加gtag到电影的元数据当中
            :param
            threshold : 记录gtag的阈值,当电影与gtag的相似度大于threshold的时候，gtag 才会被记录到metadata当中
            KGtag :    每个电影最多最多K个GTag被记录，负数标识不做约束,建议不做约束
        '''
        if self.vectors is None:
            raise "当前数据库为空，无法添加元数据，请先添加电影"
        asyncio.run(self.__addGtag(threshold=threshold, KGtag=KGtag))

    async def __addGtag(self,threshold:float=0.5,KGtag:int=-1):
        index_to_docstore_id = self.vectors.index_to_docstore_id
        tasks = []
        sem = asyncio.Semaphore(8)
        async def sem_task(docstore_id:str):
            async with sem:
                await self.__addGtagTools(docstore_id=docstore_id, threshold=threshold,KGtag=KGtag)

        for _,docstore_id in index_to_docstore_id.items():
            try :
                tasks.append(sem_task(docstore_id))
            except Exception as e:
                continue
        results = await asyncio.gather(*tasks, return_exceptions=True)
        # if results:
        #     logging.error("添加时发生错误",results)
        results = set(results)
        if len(results) != 1:
            logging.error("发生错误：",results)
        else:
            logging.info("添加成功")

    def addDate(self):
        '''
            添加上映日期到电影的元数据当中
        '''
        if self.vectors is None:
            raise "当前数据库为空，无法添加元数据，请先添加电影"
        asyncio.run(self.__addDate())

    async def __addDate(self):
        index_to_docstore_id = self.vectors.index_to_docstore_id
        tasks = []
        sem = asyncio.Semaphore(8)
        async def sem_task(docstore_id:str):
            async with sem:
                await self.__addDateTools(docstore_id=docstore_id)

        for _,docstore_id in index_to_docstore_id.items():
            try :
                tasks.append(sem_task(docstore_id))
            except Exception as e:
                continue
        results = await asyncio.gather(*tasks, return_exceptions=True)
        # if results:
        #     logging.error("添加时发生错误",results)
        results = set(results)
        if len(results) != 1:
            logging.error("发生错误：",results)
        else:
            logging.info("添加成功")

    async def __addDateTools(self, docstore_id:str):
        try:
            movieDoc = self.vectors.get_by_ids([docstore_id])[0]
            stat = select(MovieDetails.release_date).where(MovieDetails.id == movieDoc.metadata['id'])
            with Session(self.engine) as session:
                date = session.exec(stat).first()[0]
            movieDoc.metadata['date'] = date
            logging.info(f'movie: {movieDoc.metadata["id"]} 添加：\t {date}')
        except Exception as e:
            raise f"添加{docstore_id}时发生错误: "+ e

    def addRating(self):
        '''
            添加评分呢的元数据当中
        '''
        if self.vectors is None:
            raise "当前数据库为空，无法添加元数据，请先添加电影"
        asyncio.run(self.__addRating())

    async def __addRatingTools(self, docstore_id:str):
        movieDoc = self.vectors.get_by_ids([docstore_id])[0]
        try:
            stat = select(func.avg(Ratings.rating_score)).where(Ratings.movie_id == movieDoc.metadata['id'])
            with Session(self.engine) as session:
                score = session.exec(stat).first()
                # 没有评分 默认2.5
                if len(score) == 0 or score[0] is None:
                    score = 2.5
                else:
                    score = float(score[0])
            movieDoc.metadata['rating'] = score
            # logging.info(f'movie: {movieDoc.metadata['id']} 添加：\t {score}')
        except Exception as e:
            logging.info(f"添加{movieDoc.metadata['id']}时发生错误: "+ str(e))

    async def __addRating(self):
        index_to_docstore_id = self.vectors.index_to_docstore_id
        tasks = []
        sem = asyncio.Semaphore(8)
        async def sem_task(docstore_id:str):
            async with sem:
                await self.__addRatingTools(docstore_id=docstore_id)

        for _,docstore_id in index_to_docstore_id.items():
            try :
                tasks.append(sem_task(docstore_id))
            except Exception as e:
                continue
        results = await asyncio.gather(*tasks, return_exceptions=True)
        # if results:
        #     logging.error("添加时发生错误",results)
        results = set(results)
        if len(results) != 1:
            logging.error("发生错误：",results)
        else:
            logging.info("添加成功")

    def resetOverview(self):
        '''
            修改faiss 当中的overview
        '''
        if self.vectors is None:
            raise "当前数据库为空，无法添加元数据，请先添加电影"
        asyncio.run(self.__resetOverview())

    async def __resetOverview(self):
        index_to_docstore_id = self.vectors.index_to_docstore_id
        tasks = []
        sem = asyncio.Semaphore(8)
        async def sem_task(docstore_id:str):
            async with sem:
                await self.__resetOverviewTools(docstore_id=docstore_id)

        for _,docstore_id in index_to_docstore_id.items():
            try :
                tasks.append(sem_task(docstore_id))
            except Exception as e:
                continue
        results = await asyncio.gather(*tasks, return_exceptions=True)
        # if results:
        #     logging.error("添加时发生错误",results)
        results = set(results)
        if len(results) != 1:
            logging.error("发生错误：",results)
        else:
            logging.info("添加成功")

    async def __resetOverviewTools(self, docstore_id:str):
        movieDoc = self.vectors.get_by_ids([docstore_id])[0]
        try:
            stat = select(MovieDetails).where(MovieDetails.id == movieDoc.metadata['id'])
            with Session(self.engine) as session:
                detail = session.exec(stat).first()[0]
            page =  f'''movie name: {detail.title} \n
             directors: {' '.join(detail.directors)} \n
             actors: {' '.join(detail.actors)} \n
             overview: {detail.overview}
            '''
            movieDoc.page_content = page
            logging.info(f'movie: {movieDoc.metadata["id"]} 添加：\t {page}')
        except Exception as e:
            logging.info(f"添加{movieDoc.metadata['id']}时发生错误: "+ str(e))

    def save(self):
        if self.vectors is not None:
            self.vectors.save_local(self.pth)

    def load(self):
        self.vectors = FAISS.load_local(self.pth,embeddings=self.embeddings,allow_dangerous_deserialization=True)
        print("success")

    def run(self):
        try:
            self.load()
        except Exception as e:
            self.read_data()
            self.save()
        return self.vectors

class MoviesFaiss:
    def __init__(self,model:str = "embedding-3"):
        # 嵌入模型，这里用点好的，忽视输入的语言的差异
        self.embeddings = ZhipuAIEmbeddings(model=model)

    def run(self,pth:str)->FAISS:
        '''加载GTag向量数据库'''
        return FAISS.load_local(pth, embeddings=self.embeddings, allow_dangerous_deserialization=True)

if __name__ == '__main__':
    logging.getLogger().setLevel(logging.INFO)
    movieDB = EmbeddingMovies()
    movieDB.run()
    # movieDB.addGtag(0.5,-1)
    # movieDB.complete_Movies()
    # movieDB.addDate()
    # movieDB.addRating()
    # movieDB.resetOverview()
    movieDB.save()
