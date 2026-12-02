/**
 * How Claude Code connects to this server's MCP endpoint (/mcp on the app's own address, see the backend's
 * app/mcp_server.py), with `token` or a placeholder for it.
 */
export function connectCommands(token = '<your token>') {
  const url = `${location.origin}/mcp`
  return {
    url,
    http: `claude mcp add --transport http document-reader ${url} --header "Authorization: Bearer ${token}"`,
  }
}
