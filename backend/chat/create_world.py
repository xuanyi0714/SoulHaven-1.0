"""兼容旧导入路径；世界设定文件管理已迁至 backend.world.create_world。"""

import sys

from backend.world import create_world as _implementation

sys.modules[__name__] = _implementation
