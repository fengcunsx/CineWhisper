# 总览的agent
import asyncio
import time
import logging
from typing import Literal, Optional

from langchain.agents import create_agent
from llm import create_chat_model
from langchain_core.messages import BaseMessage, AIMessage, HumanMessage
from langgraph.constants import START, END
from langgraph.graph import StateGraph
from pydantic import BaseModel, Field
from sqlalchemy import create_engine

from middleware.StructOutputMiddleware import StructOutMiddleware
from subagent.ChatAgent import ChatAgent
from subagent.ReflectAgent import ReflectAgentBuilder
from subagent.emotionRecognition import EmotionRecognizer, Emotions, Emotion, EmotionClass
from config.settings import DB_URL

from subagent.recommandAgent import RecommendAgentBuilder, RecommendState
from subagent.userProfile import ProfileGenerator
from table.movies import MovieDetails
from cache.ManagerSession import ManagerSession
from timing import timer, get_timing_stats, reset_timing_stats

logger = logging.getLogger(__name__)

# 推荐前置信号的超时（秒），按实测 P95 调整
PROFILE_TIMEOUT = 2.0
EMOTION_TIMEOUT = 15.0


async def _with_fallback(aw, timeout: float, fallback, name: str):
    """辅助信号的超时与降级：失败或超时返回 fallback，不影响其余信号；CancelledError 照常传播。
    注意 to_thread 超时后线程仍会跑完，阻塞查询的上限要靠驱动层超时保证。"""
    try:
        async with asyncio.timeout(timeout):
            return await aw
    except Exception as e:
        logger.warning(f"[recommend] {name} degraded: {type(e).__name__}: {e}")
        return fallback


class Intent(BaseModel):
    profile: bool = Field(default=False, description='是否进行用户画像侧写')
    nextNode: Literal['chat', 'recommend'] = Field(default='chat', description='接下来是对话还是侧写')


class ManagerState(BaseModel):
    inputMsg: str = Field(description='最新的用户对话')
    messages: Optional[list[BaseMessage]] = Field(default_factory=list, description='历史对话消息')
    messages_summary: Optional[str] = Field(default=None, description='一段历史对话的总结')
    intention: Intent = Field(default=None, description='识别的意图')
    movies: list[MovieDetails] = Field(default=[], description='推荐的电影')
    newSession: bool = Field(default=False, description="是不是一个新的session")


class Manager:
    def __init__(self, session: ManagerSession, movieUrl: str,
                 engine=None, rag=None, alsClient=None,
                 profile_cache=None,
                 model: str | None = None, reasonModel: str | None = None,contextWindow:int = 20,
                 lightWindow: int = 3, debug: bool = False):
        """
        创建一个用户的一次会话
        :param session: ManagerSession 实例，包含 user_id/session_id 和 cache
        :param movieUrl: movie db url
        :param engine: 数据库 engine（可选，默认复用池中的）
        :param rag: FAISS 索引（可选，默认复用池中的）
        :param alsClient: MCP ALS client（可选，默认复用池中的）
        :param profile_cache: ProfileCache 实例（可选，用于读写用户画像缓存）
        :param model: DeepSeek chat model
        :param reasonModel: DeepSeek intent model
        :param contextWindow: 上下文窗口
        :param lightWindow: light window for msg
        :param debug: debug information
        """
        self.__contextWindow = contextWindow
        self._session = session
        self.user_id = session.user_id if session else None
        self.session_id = session.session_id if session else None
        self._movieUrl = movieUrl

        # 复用池中的 engine，或创建新的
        self.engine = engine if engine else create_engine(movieUrl)
        self.lightWindow = lightWindow

        self.__model = create_chat_model(model=model, timeout=120)
        self.__reasonModel = create_chat_model(model=reasonModel, temperature=0.2, timeout=120)
        self.__summaryPrompt = '''
            你是一个电影推荐系统的历史对话总结agent，负责对用户和系统的对话记录进行总结。
            你是一个历史对话总结agent，用于将历史信息压缩成一段话，请仅仅输出压缩的消息，不要生成无关的内容。
            对于用户闲聊废话，电影描述，无意义的情绪宣泄过滤，仅仅保存用户的相关描述。
        '''
        self._summaryAgent = create_agent(self.__model, system_prompt=self.__summaryPrompt)

        self.__abstractPrompt = '''
            你是一个用户摘要agent，根据用户的聊天信息，生成一个20字之内的话，来为这次会话生成一个摘要。仅仅输出摘要信息，一个长度不长于20的字符串。不要其他任何的额外格式和说明解释信息。
        '''
        self._abstractAgent = create_agent(self.__model, system_prompt=self.__abstractPrompt)

        self._profileGenerator = ProfileGenerator(movieUrl=movieUrl, profile_cache=profile_cache)
        self._chatAgent = ChatAgent()
        self._recommendAgent = RecommendAgentBuilder(
            movieUrl=movieUrl,
            engine=self.engine,
            rag=rag,
            alsClient=alsClient,
            lightWindow=lightWindow,
            debug=False
        )

        self._reflectAgent = None  # 延迟初始化
        self._emotionAgent = EmotionRecognizer(debug=False)
        self._intentPrompt = '''
                    不要推荐电影，仅仅识别用户的意图。不要和用户对话，仅仅识别用户意图
                    你是一个 "智能电影客服推荐系统" 当中的意图识别专家；用户可能是希望与你聊天没有可能是希望让系统推荐一些电影。当然在聊天和推荐按电影之前也可能声明自己喜好；
                    根据用户输入的聊天信息，判断用户的需求；
                    请分析最新的一条用户消息，完成下边两个任务：
                    task1 profile(bool): 判断最新的一条消息是否声明用户的偏好，进行用户画像侧写。当用户指出他的电影偏好的时候进行侧写
                    task2 nextMode: 判断最新的一条消息用户是希望进行聊天，还是希望推荐电影。如果是进行侧写，请考虑，侧写之后是进行聊天还是推荐电影：
                        聊天 ： chat
                        推荐电影 ： recommend
                '''
        _intentMiddleWare = StructOutMiddleware(output_examples={
            '我不喜欢汤姆汉克斯,推荐点别的': Intent(profile=True, nextNode='recommend'),
            '今天好开心，我有大量的闲暇时间': Intent(profile=False, nextNode='chat'),
            '成龙太帅了，他的电影我都喜欢': Intent(profile=True, nextNode='chat'),
        }, format_model=Intent, model=model)

        self.IntentRecognizer = create_agent(model=self.__reasonModel, system_prompt=self._intentPrompt,
                                             middleware=[_intentMiddleWare])

        self.__graphBuilder = StateGraph(ManagerState)
        self.__graphBuilder.add_node('init', self._initBuilder())
        self.__graphBuilder.add_node('intent', self._intentBuilder())
        self.__graphBuilder.add_node('chat', self.__chatBuilder())
        self.__graphBuilder.add_node('recommend', self.__recommendBuilder())
        self.__graphBuilder.add_node('reflect', self.__reflectBuilder())
        self.__graphBuilder.add_node('movieDescribe', self.__movieDescribe())

        self.__graphBuilder.add_edge(START, 'init')
        self.__graphBuilder.add_edge('init', 'intent')
        self.__graphBuilder.add_conditional_edges('intent', self._routeBuilder(), {
            'reflect': 'reflect',
            'recommend': 'recommend',
            'chat': 'chat',
        })
        self.__graphBuilder.add_conditional_edges('reflect', self._IntentRouteBuilder(), {
            'recommend': 'recommend',
            'chat': 'chat',
        })
        self.__graphBuilder.add_edge('recommend', 'movieDescribe')
        self.__graphBuilder.add_edge('chat', END)
        self.__graphBuilder.add_edge('movieDescribe', END)
        self.graph = self.__graphBuilder.compile(debug=debug)

    def _compressMessages(self, messages: list[BaseMessage]) -> list[BaseMessage]:
        """压缩消息列表，如果超过 contextWindow，则丢弃前 window/2 条并总结为一条 summary 消息"""
        if len(messages) <= self.__contextWindow:
            return messages

        half_window = self.__contextWindow // 2
        # 取出需要压缩的消息
        messages_to_compress = messages[:half_window]
        remaining_messages = messages[half_window:]

        # 使用 summaryAgent 压缩
        summary_content = self._summaryAgent.invoke({'messages': messages_to_compress})['messages'][-1].content

        # 创建 summary 消息，id 标记为 'summary'
        summary_msg = AIMessage(content=summary_content, id='summary')

        logger.info(f"[Compress] compressed {len(messages_to_compress)} messages into summary, remaining {len(remaining_messages)} messages")
        return [summary_msg] + remaining_messages

    def bind_session(self, session: ManagerSession):
        """绑定 session"""
        self._session = session
        self.user_id = session.user_id
        self.session_id = session.session_id
        self._reflectAgent = ReflectAgentBuilder(
            user_id=self.user_id,
            session_id=self.session_id,
            session_cache=session  # 传入 session 供 Profile 使用
        )

    def unbind_session(self):
        """解绑 session"""
        self._session = None
        self.user_id = None
        self.session_id = None
        self._reflectAgent = None

    def run(self, state: ManagerState) -> tuple:
        """进行一次对话，可能推荐，可能仅仅是对话，里边可能发生用户画像变化"""
        reset_timing_stats()
        total_start = time.time()
        result: ManagerState = asyncio.run(self.graph.ainvoke(state))
        total_duration = time.time() - total_start
        logger.info(f"[TIMING] === Manager Total: {total_duration*1000:.2f}ms ===")

        # 运行时暂存的 profile 写入 PG + Redis
        if self._session:
            self._session.flush_profile()

        # 打印各模块耗时汇总
        stats = get_timing_stats()
        for name, values in sorted(stats.items()):
            if values:
                avg = sum(values) / len(values)
                logger.info(f"[TIMING] {name}: avg={avg*1000:.2f}ms, last={values[-1]*1000:.2f}ms, count={len(values)}")

        return result['messages'][-1], result['movies'],self._session.theme_id

    def _initBuilder(self):
        """init node"""
        def initAgent(state: ManagerState):
            with timer("Manager.init"):
                newMsg = HumanMessage(content=state.inputMsg)

                messages, newSession = self._session.load()

                if not newSession and messages:
                    state.messages = self._compressMessages(messages)

                newMsg.id = f'human_{self.user_id}-{str(self.session_id)}--{self._session.human_n}'
                summary = ''
                if len(state.messages) >= self.lightWindow:
                    summary = self._summaryAgent.invoke({'messages': state.messages[:-self.lightWindow]})['messages'][-1].content
                msgs = state.messages + [newMsg]
                logger.info(f"[TIMING] init: newSession={newSession}, msg_count={len(msgs)}")
                return {'messages_summary': summary, 'messages': msgs, "newSession": newSession}
        return initAgent

    def _intentBuilder(self):
        """意图识别的 node"""
        def intentRecognize(state: ManagerState):
            with timer("Manager.intent"):
                msg = [HumanMessage(content=state.messages_summary)] if state.messages_summary else []
                msg = msg + state.messages[-min(self.lightWindow, len(state.messages)):]
                msg = self.IntentRecognizer.invoke({'messages': msg})
                intention: Intent = msg['structured_response']
                logger.info(f"[TIMING] intent: intention={intention}")
                return {'intention': intention}
        return intentRecognize

    def _routeBuilder(self):
        def route(state: ManagerState):
            if state.intention.profile:
                return 'reflect'
            return state.intention.nextNode
        return route

    def _IntentRouteBuilder(self):
        def route(state: ManagerState):
            return state.intention.nextNode
        return route

    def __chatBuilder(self):
        def chat(state: ManagerState):
            with timer("Manager.chat"):
                new_msg = self._chatAgent.dialogue(state.messages)
                new_msg.id = f'chat_{self.user_id}-{str(self.session_id)}--{self._session.human_n}'
                if state.newSession:
                    self._session.create_theme(self._abstractAgent, state.messages[0])
                self._session.save(state.messages + [new_msg])
                return {'messages': state.messages + [new_msg]}
        return chat

    def __recommendBuilder(self):
        async def recommend(state: ManagerState):
            with timer("Manager.recommend"):
                msg = [HumanMessage(content=state.messages_summary)]
                for m in state.messages[-self.lightWindow:]:
                    if m.id.startswith('human'):
                        msg.append(m)

                # 并发获取长期画像、session 画像和情绪：两个画像读取是同步 Redis/PG 调用，
                # 放进线程避免阻塞事件循环；任何一路失败或超时都降级，不取消其余两路
                with timer("Manager.signals"):
                    profile, session_profile_data, emotion = await asyncio.gather(
                        _with_fallback(asyncio.to_thread(self._profileGenerator.load_persistence_profile, self.user_id),
                                       PROFILE_TIMEOUT, '', 'profile'),
                        _with_fallback(asyncio.to_thread(self._session.read_session_profile),
                                       PROFILE_TIMEOUT, None, 'session_profile'),
                        _with_fallback(self._emotionAgent.arun(msg), EMOTION_TIMEOUT,
                                       Emotions(emotions=[Emotion(emotion=EmotionClass.unKnown, score=1)]), 'emotion'),
                    )
                session_profile_text = session_profile_data.profile_text if session_profile_data else ''

                recommendState = RecommendState(
                    messages=state.messages,
                    user_id=self.user_id,
                    userProfile=profile + '\n' + session_profile_text,
                    emotion=emotion,
                    summary_msg=state.messages_summary
                )
                recommendMovies = await self._recommendAgent.run(recommendState)
                return {'movies': recommendMovies['recommend']}
        return recommend

    def __reflectBuilder(self):
        def reflect(state: ManagerState):
            with timer("Manager.reflect"):
                msg = [HumanMessage(content=state.messages_summary)] + state.messages[-min(self.lightWindow, len(state.messages)):]
                self._reflectAgent.profile(msg)
        return reflect

    def __movieDescribe(self):
        def describe(state: ManagerState):
            with timer("Manager.movieDescribe"):
                msg = [HumanMessage(content=state.messages_summary)] + state.messages[-min(self.lightWindow, len(state.messages)):]
                description = self._chatAgent.movieDescription(msg=msg, movies=state.movies)
                if state.newSession:
                    self._session.create_theme(self._abstractAgent, state.messages[0])
                else:
                    self._session.update_theme()
                description.id = f'recommend_{self.user_id}-{str(self.session_id)}--{self._session.human_n}'
                self._session.save(state.messages + [description])
                return {'messages': state.messages + [description]}
        return describe


if __name__ == '__main__':
    from config.settings import DB_URL, MSG_URL, REDIS_HOST, REDIS_PORT, REDIS_DB, REDIS_PASSWORD, REDIS_SESSION_TTL
    from cache.MsgCacheLayer import MsgCacheLayer
    from cache.ManagerSession import ManagerSession

    # 初始化缓存层
    cache = MsgCacheLayer(
        redis_host=REDIS_HOST,
        redis_port=REDIS_PORT,
        redis_db=REDIS_DB,
        redis_password=REDIS_PASSWORD,
        redis_ttl=REDIS_SESSION_TTL,
        msg_url=MSG_URL,
    )

    s = 102
    # 测试 1: 新 session 读
    print("=== 测试 1: 新 session 读 ===")
    cache_data = cache.read("1", s)
    print(f"new_session={cache_data.new_session}, theme_id={cache_data.theme_id}, messages={len(cache_data.messages)}")

    # 测试 2: 创建 ManagerSession 和 Manager 并运行
    print("\n=== 测试 2: 运行 Manager ===")
    session = ManagerSession("1", s, cache)
    manager = Manager(
        session=session,
        movieUrl=DB_URL,
        lightWindow=3,
        debug=True,
    )

    state = ManagerState(inputMsg="这是一个悠闲的下午，太阳照在我身上，暖洋洋的，没有一点压力，我现在想看个电影，来点高分电影")
    response, movies = manager.run(state)
    print(f"AI 回复: {response.content}")
    print(f"推荐电影数: {len(movies)}")

    # 测试 3: 再次读取（验证 Redis 缓存）
    print("\n=== 测试 3: 再次读取（Redis 命中）===")
    cache_data2 = cache.read("1", s)
    print(f"theme_id={cache_data2.theme_id}, human_n={cache_data2.human_n}, message_n={cache_data2.message_n}, messages={len(cache_data2.messages)}")
