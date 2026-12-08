from typing import Literal, Optional

from llm import create_chat_model
from langgraph.constants import START, END
from langgraph.graph import StateGraph
from pydantic import Field, BaseModel
from sqlmodel import select

from table.movies import Genres, UserProfile, GenreTable, Preference


class ChangeMent(BaseModel):
    genre: Genres = Field(description='要变更的喜好')
    action: Literal['add', 'remove'] = Field(description='添加(add) 或 去除(remove)')


class UserPreference(BaseModel):
    preference: list[ChangeMent] = Field(description='要变更的用户的观影喜好', default_factory=list)


class UserPreferenceState(BaseModel):
    user_id: str = Field(description="用来唯一的标识用户id")
    profile: Optional[str] = Field(default=None, description="用户的画像描述")
    exist_genre: list[Genres] = Field(default_factory=list, description="现存的喜爱电影类别")
    messages: list[BaseMessage] = Field(default_factory=list, description="历史的对话信息")
    change: Optional[UserPreference] = Field(default=None, description="要变更的genre")
    session : Optional[Session] = Field(description='agent db session')


class UserPreferencesAgentBuilder:
    def __init__(self, user_id: str, model=None):
        self.model = create_chat_model(model=model, timeout=120).with_structured_output(UserPreference,
                                                                     include_raw=True)  ## **智谱ai不支持method='json_mode,所以他会返回解析为None,解析失败'**
        # 使用 with_structured的时候如果解析失败会返回None,不推荐
        self.model = create_chat_model(model=model, timeout=120)
        self.user_id = str(user_id)

        self.graph_builder = StateGraph(UserPreferenceState)
        self.graph_builder.add_node("load_userProfile", self.load_user_profile_builder())
        self.graph_builder.add_node("load_userGenres", self.load_user_genres_builder())
        self.graph_builder.add_node('infer', self.infer_builder())
        self.graph_builder.add_edge(START, 'load_userProfile')
        self.graph_builder.add_edge('load_userProfile', 'load_userGenres')
        self.graph_builder.add_edge('load_userGenres', 'infer')
        self.graph_builder.add_edge('infer', END)
        self.graph = self.graph_builder.compile()
        # self.graph_agent = CompiledSubAgent(
        #     name="userPreferencesAgent",
        #     description='根据用户的历史对话，用户的用户画像，过往的喜好，判断是否更新用户的偏好',
        #     runnable=self.graph,
        # )

    def build(self)->CompiledStateGraph:
        return self.graph

    def load_user_profile_builder(self):
        def load_profile(state: UserPreferenceState):
            stat = select(UserProfile.userProfile).where(UserProfile.user_id == state.user_id).limit(1)
            profile = state.session.exec(stat).all()
            return {'profile': profile[0] if profile else 'this is a unkonwn user'}

        return load_profile

    def load_user_genres_builder(self):
        def load_genres(state: UserPreferenceState):
            stat = select(GenreTable.name).join(
                Preference, Preference.genre_id == GenreTable.id
            ).where(state.user_id == Preference.user_id)
            genres = state.session.exec(stat).all()
            return {'exist_genre': genres}

        return load_genres

    def infer_builder(self):
        def infer(state: UserPreferenceState):
            prompt = '''
            你是一名负责分析用户观影喜好的专家，需要完全按照我指定的数据结构返回 JSON。
            严格遵守以下输出规范：
            1. 输出必须是**纯 JSON**。
            2. 禁止输出任何 Markdown 代码块：不得出现 ```json 或 ```。
            3. 禁止输出任何解释性文字、注释、说明。
            4. 输出格式必须为以下结构，并严格遵守字段名与类型：

            
            {
              "preference": [
                {
                  "genre": "Action",       // 必须为 Genres 枚举中的一个
                  "action": "add"          // "add" 或 "remove"
                }
              ]
            }
            
            3. 如果没有任何需要变更的喜好，请输出：
            {
              "preference": []
            }
            
            4. 观影喜好 Genres 的合法取值如下（只能从中选择）：''' + f'''
            
            {' , '.join([g.value for g in Genres])}
            
            5. action 字段只能是：
            - "add"  //添加一个观影喜好
            - "remove" // 删除一个观影喜好
            
            以下是用户信息，请根据用户的对话历史判断是否需要变更喜好：
            
            用户的对话历史: {state.messages[-2:] if len(state.messages) > 2 else state.messages}
            现有的电影喜好: {[g.value for g in state.exist_genre]}
            用户画像: {state.profile}
            
            请根据以上信息推断需要添加或移除的电影喜好，并输出合法 JSON。

            '''
            # print("PROMPT:", prompt)
            # res = self.model.invoke([HumanMessage(content=prompt)])
            res = self.model.invoke(prompt)
            # print("RES:", res)
            try:
                return {'change': UserPreference.model_validate_json(res.content,strict=False)}
            except Exception as e:
                return {'change':UserPreference()}

        return infer


if __name__ == '__main__':
    state = UserPreferenceState(user_id=str(1), messages=[])
    print(state)
