from fastmcp import FastMCP
from mcp_server.tools import read_tools

mcp = FastMCP("PR-Pilot-Tools")
# Only read tools are exposed. The write tool is NOT registered, so no
# /mcp client can bypass the human approval gate.
for tool in (read_tools.search_code_faiss, read_tools.parse_ast_symbols,
             read_tools.read_repo_spec_and_lines):
    mcp.tool()(tool)
