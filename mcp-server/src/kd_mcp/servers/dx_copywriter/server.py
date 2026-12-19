"""kd-dx-copywriter — 90-dx-copywriter 數位開箱日文案 server (prefix "dx")."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ... import __version__
from ...core.config import Settings
from ...core.logging import AuditLogger
from ...toolkits import dx_copywriter

NAME = "kd-dx-copywriter"
PREFIX = "dx"
DEFAULT_PORT = 8105


def build_server(settings: Settings | None = None) -> MCPServer:
    #--從環境變數讀取這個server
    settings = settings or Settings.from_env(NAME)
    #--建立MCP server本體(名稱、給AI看的MCP介紹文、套件的版本號)
    mcp = MCPServer(NAME, instructions=dx_copywriter.instructions(PREFIX), version=__version__)
    #--指定skill根目錄；建草稿時會用到同一個skills目錄下的15-mail-write
    skill_dir = settings.skills_dir / "90-dx-copywriter"
    #--把dx_copywriter工具包裡定義好的函式，實際註冊成MCP工具掛到mcp
    dx_copywriter.register(
        mcp,
        prefix=PREFIX,
        skill_dir=skill_dir,
        audit=AuditLogger(settings.audit_log, NAME),
    )
    return mcp
