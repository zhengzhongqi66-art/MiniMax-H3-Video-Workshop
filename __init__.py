"""MiniMax H3 视频工坊. License and source notices: LICENSES/."""
from .workbench.node import H3DirectorWorkbench
from .workbench.http import register_routes
from .workbench.t8_graph import T8DispatchConfig, register_prompt_adapter
NODE_CLASS_MAPPINGS = {"H3DirectorWorkbench": H3DirectorWorkbench, "H3WorkbenchT8DispatchConfig": T8DispatchConfig}
NODE_DISPLAY_NAME_MAPPINGS = {"H3DirectorWorkbench": "MiniMax H3 视频工坊"}
WEB_DIRECTORY = "./web/workbench"
register_routes()
register_prompt_adapter()
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
