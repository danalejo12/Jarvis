from mcp.server.mcpserver import MCPServer

server = MCPServer("echo-fixture")


@server.tool()
def echo(text: str) -> str:
    return f"eco:{text}"


if __name__ == "__main__":
    server.run(transport="stdio")
