"""MiniMax H3 视频工坊. License and source notices: LICENSES/."""
from .workbench.node import H3DirectorWorkbench
from .workbench.http import register_routes
NODE_CLASS_MAPPINGS = {"H3DirectorWorkbench": H3DirectorWorkbench}
NODE_DISPLAY_NAME_MAPPINGS = {"H3DirectorWorkbench": "MiniMax H3 视频工坊"}
WEB_DIRECTORY = "./web/workbench"
register_routes()
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
