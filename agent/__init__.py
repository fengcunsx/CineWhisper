# agent package - CineWhisper conversational movie recommendation system
import sys
from pathlib import Path

# 将 agent 目录加入 sys.path，实现扁平化导入
_agent_root = Path(__file__).parent
if str(_agent_root) not in sys.path:
    sys.path.insert(0, str(_agent_root))
