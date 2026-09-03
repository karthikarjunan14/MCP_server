# Company MCP Server

Enterprise Model Context Protocol (MCP) server foundation designed to expose secure company tools, resources, and workflows to MCP-compliant clients.

## Technology Stack

- **Language**: Python (3.12+)
- **Protocol SDK**: Official Python MCP SDK (`mcp` >= 2.1.0)
- **ASGI & HTTP Server**: `starlette`, `uvicorn`
- **Database Driver**: `psycopg` (v3 with async connection pooling)
- **Containerization**: Docker & Docker Compose
- **Testing**: `pytest`

## Directory Structure & Responsibilities

- **`src/`**: Primary application source tree.
  - **`server.py`**: MCP application entry point. Supports dual transports (`stdio` and `streamable-http`) with lifecycle management.
  - **`client_bridge.py`**: High-performance stdio-to-Streamable-HTTP bridge for Claude Desktop and other desktop MCP hosts.
  - **`tools/`**: MCP tool implementations categorized by capability/domain (e.g., PostgreSQL read-only operations).
  - **`resources/`**: MCP resource definitions and dynamic URI handlers.
  - **`prompts/`**: MCP reusable prompt templates and workflows.
  - **`config/`**: Database, server transport, and runtime configuration management.
  - **`services/`**: Core domain logic, multi-database connection pooling (`fms`, `vms2`, `sakthidb`, `root_tracking`, `pagila`), and role-based authorization.
  - **`utils/`**: Structured audit logging with automated credential redaction.
- **`tests/`**: Automated test suite mirroring source structure (108 tests).

---

## Step 24 — Streamable HTTP Transport

### What is Streamable HTTP?
Streamable HTTP is the official network-based transport defined by the Model Context Protocol specification. It allows MCP clients to connect to an MCP server across standard HTTP network boundaries using streaming POST/GET sessions (with session IDs, streaming responses, and optional Server-Sent Events) rather than relying exclusively on process-level stdin/stdout pipes.

### Why It Was Added
Streamable HTTP enables:
1. Connecting clients running outside the container (such as host desktop applications, development environments, and network services) to the containerized MCP server over local TCP network ports.
2. Preserving the exact same MCP capabilities (8 tools, resource templates, 6 prompts, authorization engine, audit logging, and multi-database isolation) regardless of transport mechanism.
3. Supporting decoupled deployment topologies where client and server run as distinct containers or networked nodes.

### Local Endpoint
- **URL**: `http://localhost:8000/mcp`
- **Configurable Environment Variables**:
  - `TRANSPORT` / `MCP_TRANSPORT`: `stdio` or `streamable-http` (default: `stdio` for local direct CLI; `streamable-http` in Docker)
  - `HOST` / `MCP_HOST`: Network interface binding (default: `0.0.0.0` in container)
  - `PORT` / `MCP_PORT`: HTTP listening port (default: `8000`)
  - `MCP_PATH` / `MCP_ENDPOINT`: MCP route path (default: `/mcp`)

### Architecture Overview

```
LOCAL MCP CLIENT / CLAUDE DESKTOP
         │
         │ Streamable HTTP
         ▼
http://localhost:8000/mcp
         │
         ▼
┌────────────────────────────────────────┐
│ Docker Container (company-mcp-server)  │
│                                        │
│  MCP Server (MCPServer / Starlette)    │
│  ├── Transport: Streamable HTTP        │
│  ├── Lifespan & Audit Subsystem        │
│  ├── Role-Based Authorization Engine   │
│  ├── 8 Read-Only PostgreSQL Tools      │
│  ├── Resource Templates & Handlers     │
│  └── 6 System Workflow Prompts         │
└───────────────────┬────────────────────┘
                    │
                    │ Read-Only Connection Pools
                    ▼
┌─────────────────────────────────────────────────────────────────┐
│ PostgreSQL Cluster (Port 8012)                                  │
│ ┌─────┐ ┌──────┐ ┌──────────┐ ┌───────────────┐ ┌────────┐      │
│ │ FMS │ │ VMS2 │ │ sakthidb │ │ root_tracking │ │ Pagila │      │
│ └─────┘ └──────┘ └──────────┘ └───────────────┘ └────────┘      │
└─────────────────────────────────────────────────────────────────┘
```

---

## Step 25 — Claude Desktop Integration

Claude Desktop integrates with `company-mcp-server` over Streamable HTTP at `http://localhost:8000/mcp`.

### Configuration in `claude_desktop_config.json`
```json
{
  "mcpServers": {
    "company-mcp-server": {
      "command": "C:\\Users\\abcom\\Desktop\\MCPSERVER\\.venv\\Scripts\\python.exe",
      "args": [
        "c:\\Users\\abcom\\Desktop\\MCPSERVER\\MCP_server\\src\\client_bridge.py",
        "http://localhost:8000/mcp"
      ]
    }
  }
}
```

### Verified Tools Discovered by Claude Desktop
- `list_schemas`: List available schemas across `fms`, `vms2`, `sakthidb`, `root_tracking`, `pagila`.
- `list_tables`: List tables in a specific schema.
- `describe_table`: Return columns, data types, constraints, and indexes.
- `get_table_data`: Paginated row retrieval with clamped limits.
- `get_table_stats`: Catalog statistics and row count estimates.
- `execute_readonly_query`: Strictly validated read-only SQL queries (`SELECT`, `WITH`, `EXPLAIN`).
- `list_views`: List views in a schema.
- `describe_view`: Describe view structural metadata.

### Verified Resources & Prompts
- **Resource**: `postgres_schemas_overview` (`postgres://schemas/overview`)
- **Prompts**: `database_overview`, `analyze_table`, `analyze_view`, `analyze_query_results`, `find_related_tables`, `generate_readonly_query`.
