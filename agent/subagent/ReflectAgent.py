#我们创建 reflect agent来进行用户画像侧写
from langchain.agents import create_agent
from llm import create_chat_model
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field

from middleware.StructOutputMiddleware import StructOutMiddleware
from cache.ProfileCache import ProfileCache


class Profile(BaseModel):
    profile: list[str] = Field(default=[], description='用户画像列表')


class ReflectAgentBuilder:
    def __init__(self, user_id: str, session_id: int,
                 session_cache=None, model=None, debug=False):
        '''
        :param user_id: user id
        :param session_id: session id
        :param session_cache: ManagerSession instance (for profile read/write)
        :param model: DeepSeek chat model，reason GLM-Z1-AirX
        :param debug: debug info
        '''
        self.session_cache = session_cache  # ManagerSession with profile methods
        self.user_id = user_id
        self.session_id = session_id

        # 侧写提示词
        profile_system_prompt = '''
            你是一个电影推荐系统当中的用户画像侧写专家，你能够根据用户和智能推荐客服的历史对话;
            发掘用户的观影偏好，对用户的行为或者画像进行侧写。你的职责是对用户的画像进行侧写。不要推荐电影！不要推荐电影！不要做无关的任务!
            输出规则：
                仅仅输出一段话，用户描述用户的侧写画像，用户的观影喜好，不要和用户对话，仅仅输出侧写。 侧写尽量精简
            '''
        profile_middleware = StructOutMiddleware(output_examples={
            '''
                    系统： 今天有什么和我分析的?
                    用户： 我喜欢赛博朋克，义体，黑客，赛博精神病，一切都是那么吸引人。
            ''': Profile(profile=['用户喜欢赛博朋克，义体，黑客']),
            '''
                    系统： 你对电影的评价绝对是大师级别的，深刻又独特。
                    用户： 我喜欢早期的电影，那种调调，太迷人了。尤其是爱情电影，最让人沉醉了
            ''': Profile(profile=['用户喜欢老电影', '用户喜欢爱情电影']),
            '''     用户： 太刺激了，末日废土，一切都是我没见过的样子,相互厮杀，血腥十足。汤姆哈迪的演技也太棒了吧 ''':
            Profile(profile=['用户喜欢末日电影', '用户喜欢汤姆哈迪']),
            '''
                    系统:  向您推荐一些公路电影，这些公路电影...
                    用户： 你给我推荐的都好无聊
            ''': Profile(profile=['用户不喜欢公路电影']),
            '''
                    用户： 我失恋了,他说过会一直爱我的，可是为什么他和别人好上了。呜呜呜
            ''': Profile(profile=['用户失恋了'])

        }, format_model=Profile)
        # 我们随机性设的低一点，限制他自由发挥
        self.model = create_chat_model(model=model, temperature=0.2, timeout=120)
        self.profileAgent = create_agent(
            model=self.model,
            system_prompt=profile_system_prompt,
            middleware=[profile_middleware],
            debug=debug
        )

    def profile(self, msg: list[BaseMessage]):
        '''
        对用户的历史对话，进行用户画像侧写，
        结果暂存到 Session（等 run() 结束时再写入 PG + Redis）

        流程:
        1. LLM 调用生成新画像 (耗时 2-5s)
        2. 读取已有 session profile
        3. 合并 tags (使用 ProfileCache.merge_tags)
        4. 生成 profile_text (使用 ProfileCache.generate_profile_text)
        5. 暂存到 session（不写入，等 flush）
        '''
        # 1. 调用 LLM 生成新画像 (主要耗时)
        user_profile: Profile = self.profileAgent.invoke({'messages': msg})['structured_response']

        # 2. 读取已有的 session profile
        old_data = self.session_cache.read_session_profile()
        old_tags = old_data.profile_tags.get('tags', []) if old_data else []

        # 3. 合并新画像 (使用 ProfileCache 静态方法)
        new_tags = ProfileCache.merge_tags(old_tags, user_profile.profile, self.session_id)

        # 4. 生成 profile_text (使用 ProfileCache 静态方法)
        profile_text = ProfileCache.generate_profile_text(new_tags)

        # 5. 暂存到 session（不写入，等 run() 结束时 flush）
        self.session_cache.set_pending_profile(
            profile_tags={"tags": new_tags},
            profile_text=profile_text
        )