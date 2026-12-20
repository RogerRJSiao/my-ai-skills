"""kd-background-check — 80-background-check 背景調查 server (prefix "background_person")."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ... import __version__
from ...core.config import Settings
from ...core.logging import AuditLogger
from ...toolkits import background_check

NAME = "kd-background-check"
PREFIX = "background_person"
DEFAULT_PORT = 8106


def build_server(settings: Settings | None = None) -> MCPServer:
    #--從環境變數讀取這個server
    settings = settings or Settings.from_env(NAME)
    #--建立MCP server本體(名稱、給AI看的MCP介紹文、套件的版本號)
    mcp = MCPServer(NAME, instructions=background_check.instructions(PREFIX), version=__version__)
    #--把background_check工具包裡定義好的函式，實際註冊成MCP工具掛到mcp
    background_check.register(
        mcp,
        prefix=PREFIX,
        skill_dir=settings.skills_dir / "80-background-check",
        audit=AuditLogger(settings.audit_log, NAME),
    )
    return mcp
