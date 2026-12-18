"""kd-mail-write — 15-mail-write 建草稿排程 server (prefix "mail")."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ... import __version__
from ...core.config import Settings
from ...core.logging import AuditLogger
from ...toolkits import mail_write

NAME = "kd-mail-write"
PREFIX = "mail"
DEFAULT_PORT = 8104


def build_server(settings: Settings | None = None) -> MCPServer:
    #--從環境變數讀取這個server
    settings = settings or Settings.from_env(NAME)
    #--建立MCP server本體(名稱、給AI看的MCP介紹文、套件的版本號)
    mcp = MCPServer(NAME, instructions=mail_write.instructions(PREFIX), version=__version__)
    #--指定skill根目錄
    skill_dir = settings.skills_dir / "15-mail-write"
    #--把mail_write工具包裡定義好的函式，實際註冊成MCP工具掛到mcp
    mail_write.register(
        mcp,
        prefix=PREFIX,
        skill_dir=skill_dir,
        audit=AuditLogger(settings.audit_log, NAME),
    )
    return mcp
