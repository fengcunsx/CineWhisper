from enum import Enum

from langchain.agents import create_agent
from llm import create_chat_model
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field
import os

from middleware.StructOutputMiddleware import StructOutMiddleware


class EmotionClass(Enum):
    happy = '高兴的'
    joyful = '充满喜悦的'
    pleased = '满意的'
    content = '满足的'
    excited = '兴奋的'
    grateful = '感激的'
    sad = '悲伤的'
    upset = '心烦的'
    angry = '生气的'
    annoyed = '恼怒的'
    worried = '担心的'
    anxious = '焦虑的'
    tired = '疲劳的'
    relieved = '宽慰的'
    proud = '自豪的'
    hopeful = '充满希望的'
    enthusiastic = '热情的'
    inspired = '受鼓舞的'
    peaceful = '平静的'
    nostalgic = '怀旧的'
    frustrated = '沮丧的'
    disappointed = '失望的'
    embarrassed = '尴尬的'
    guilty = '内疚的'
    lonely = '孤独的'
    confused = '困惑的'
    bored = '无聊的'
    jealous = '嫉妒的'
    overwhelmed = '不堪重负的'
    stressed = '压力山大的'
    ecstatic = '狂喜的'
    miserable = '痛苦的'
    furious = '暴怒的'
    terrified = '惊恐的'
    desperate = '绝望的'
    devastated = '崩溃的'
    unKnown = '未知的'

class Emotion(BaseModel):
    emotion :EmotionClass = Field(description='情绪',default=EmotionClass.unKnown)
    score : float = Field(description='当前评分的置信度,0-1之间，默认为0.5',default='0.5')

class Emotions(BaseModel):
    emotions :list[Emotion] = Field(default_factory=list,description='用户当前都有哪些情绪')


class EmotionRecognizer:

    def __init__(self,model=None,debug:bool = False):
        self.__model = create_chat_model(model=model, timeout=120)
        system_prompt =  f'''
                严禁下给用户推荐电影，仅仅分析用户的心情
                你将担任一名专注于分析对话并判断来者情绪的识别器。请不要推荐电影，不要推荐电影。不要和用户对话
                你的职责是根据给出的历史发言，判断此刻对方呈现出的情绪，并为每一种判断附上介于 0 与 1 之间的置信度；置信度越高，代表越肯定。
                
                情绪必须从以下列表中挑选，可单选或多选，不得出现列表之外的内容：
                
                    {' , '.join([e.value for e in EmotionClass])}
        - emotion 为情绪列表，内容必须从给定情绪中选择
        - score 为 0~1 的浮点数
        '''
        middleware = StructOutMiddleware(output_examples={
            "我很开心":Emotions(emotions=[Emotion(emotion=EmotionClass.happy,score=0.85),Emotion(emotion=EmotionClass.joyful,score=0.85)],),
            "给我推荐点电影":Emotions(emotions=[Emotion(emotion=EmotionClass.unKnown,score=0.7)]),
        },format_model=Emotions)
        self.__emotionAgent = create_agent(model=self.__model,system_prompt=system_prompt,debug=debug,middleware=[middleware])

    def run(self,msg:list[BaseMessage]):
        res = self.__emotionAgent.invoke({'messages':msg})
        return res['structured_response']

    async def arun(self,msg:list[BaseMessage]):
        res = await self.__emotionAgent.ainvoke({'messages':msg})
        if 'structured_response' in res:
            return res['structured_response']
        return Emotions(emotions=[Emotion(emotion=EmotionClass.unKnown,score=1)])