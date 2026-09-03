"""PostgreSQL MCP Prompt Templates and Workflows."""

from mcp.server.mcpserver import MCPServer


def register_postgres_prompts(server: MCPServer) -> None:
    """Register the 6 PostgreSQL MCP workflow prompts on the server instance."""

    @server.prompt(
        name="database_overview",
        description="Standardized workflow for exploring and summarizing the PostgreSQL database architecture.",
    )
    def database_overview(schema: str = "public") -> str:
        """Guide the model to systematically inspect and summarize database architecture."""
        return (
            f"You are conducting a read-only architectural overview of the PostgreSQL database focusing on the '{schema}' schema.\n\n"
            "Follow this standardized exploration workflow:\n"
            "1. Inspect available database schemas using the `list_schemas` tool or resource `postgres://schemas`.\n"
            f"2. List all tables in schema '{schema}' using `list_tables(schema='{schema}')` or resource `postgres://schema/{schema}`.\n"
            f"3. List all views in schema '{schema}' using `list_views(schema='{schema}')`.\n"
            "4. For key domain tables, inspect structural metadata using `describe_table` or resource `postgres://table/{schema}/{table_name}`.\n"
            "5. Summarize database organization: core entities, lookup tables, analytical views, and structural relationships.\n"
            "6. Operating Constraints:\n"
            "   - Remain strictly read-only. Never modify data or execute DDL/DML.\n"
            "   - Avoid retrieving large amounts of raw row data.\n"
            "   - Distinguish verified structural facts (from catalog metadata) from speculative domain inferences.\n"
            "   - Clearly outline any schemas or tables that require further deep-dive analysis."
        )

    @server.prompt(
        name="analyze_table",
        description="Standardized workflow for inspecting table structure, constraints, statistics, and domain role.",
    )
    def analyze_table(table_name: str, schema: str = "public") -> str:
        """Guide the model to analyze a specific table's structure, constraints, and metrics."""
        return (
            f"You are analyzing the PostgreSQL table '{schema}.{table_name}'.\n\n"
            "Follow this systematic table analysis workflow:\n"
            f"1. Retrieve column definitions, data types, primary keys, foreign keys, and constraints using `describe_table(table_name='{table_name}', schema='{schema}')` or resource `postgres://table/{schema}/{table_name}`.\n"
            f"2. Inspect table catalog statistics (approximate row count, table/index disk footprint) using `get_table_stats(table_name='{table_name}', schema='{schema}')`.\n"
            f"3. If necessary to understand column content, retrieve a minimal sample (max 5 rows) using `get_table_data(table_name='{table_name}', schema='{schema}', limit=5)`.\n"
            "4. Structure your analysis report:\n"
            "   - **Table Purpose**: Inferred business/domain responsibility supported strictly by schema metadata.\n"
            "   - **Key Fields**: Primary identifiers, critical attributes, status flags, and timestamps.\n"
            "   - **Relationships**: Inbound and outbound foreign key dependencies.\n"
            "   - **Data Volume & Footprint**: Summary of row counts and storage metrics.\n"
            "   - **Recommended Queries**: 2-3 safe read-only SQL queries for further analytical exploration.\n"
            "5. Operating Constraints:\n"
            "   - Strictly read-only operation. Do NOT generate or execute mutating SQL.\n"
            "   - Do NOT retrieve large row batches.\n"
            "   - Base all conclusions on verifiable catalog metadata."
        )

    @server.prompt(
        name="analyze_view",
        description="Standardized workflow for inspecting a PostgreSQL view's structure, purpose, and exposed fields.",
    )
    def analyze_view(view_name: str, schema: str = "public") -> str:
        """Guide the model to analyze a specific view's structure and analytical purpose."""
        return (
            f"You are analyzing the PostgreSQL view '{schema}.{view_name}'.\n\n"
            "Follow this systematic view analysis workflow:\n"
            f"1. Retrieve view column definitions and data types using `describe_view(view_name='{view_name}', schema='{schema}')` or resource `postgres://view/{schema}/{view_name}`.\n"
            f"2. If needed to observe formatted output, inspect a minimal sample using `get_table_data(table_name='{view_name}', schema='{schema}', limit=5)`.\n"
            "3. Structure your analysis report:\n"
            "   - **View Objective**: Analytical, reporting, or abstraction purpose of the view.\n"
            "   - **Exposed Attributes**: Key computed columns, aggregated fields, or filtered subsets.\n"
            "   - **Usage Guidance**: How downstream applications or analytics should query this view.\n"
            "4. Operating Constraints:\n"
            "   - Do NOT assume a view has physical indexes or storage stats like a base table.\n"
            "   - Strictly read-only exploration.\n"
            "   - Distinguish verified column contracts from inferred query logic."
        )

    @server.prompt(
        name="analyze_query_results",
        description="Standardized workflow for interpreting and explaining read-only SQL query results.",
    )
    def analyze_query_results(query: str, result_summary: str = "") -> str:
        """Guide the model to interpret and summarize read-only SQL query results."""
        context_block = f"\nContext/Results:\n{result_summary}\n" if result_summary else ""
        return (
            "You are analyzing the results of a read-only PostgreSQL SQL query.\n\n"
            f"Executed Query:\n```sql\n{query}\n```\n"
            f"{context_block}\n"
            "Follow this analytical interpretation workflow:\n"
            "1. **Query Purpose**: Briefly explain what the SQL statement calculated or retrieved.\n"
            "2. **Key Findings**: Highlight notable values, aggregates, distributions, and top/bottom rankings.\n"
            "3. **Data Anomalies**: Identify null clusters, outliers, or unexpected patterns supported by the data.\n"
            "4. **Limitations & Caveats**: Document missing dimensions, filtering biases, or row limit constraints.\n"
            "5. **Next Steps**: If further analysis is required, recommend follow-up read-only queries to be executed via `execute_readonly_query`.\n"
            "6. Operating Constraints:\n"
            "   - Never invent or hallucinate data points not present in the results.\n"
            "   - Clearly separate objective observations from subjective interpretations.\n"
            "   - Never suggest or execute write/DDL operations."
        )

    @server.prompt(
        name="find_related_tables",
        description="Standardized workflow for identifying tables related by foreign keys and references.",
    )
    def find_related_tables(table_name: str, schema: str = "public") -> str:
        """Guide the model to discover and map foreign-key relationships for a table."""
        return (
            f"You are mapping all structural database relationships for PostgreSQL table '{schema}.{table_name}'.\n\n"
            "Follow this relational discovery workflow:\n"
            f"1. Inspect the source table's foreign keys using `describe_table(table_name='{table_name}', schema='{schema}')` or `postgres://table/{schema}/{table_name}` to identify outbound referenced tables.\n"
            f"2. Use `list_tables(schema='{schema}')` to identify candidate tables in the schema, and inspect potential dependent tables using `describe_table` to find inbound foreign keys referencing '{table_name}'.\n"
            "3. Structure the relationship map:\n"
            "   - **Parent Tables (Outbound FKs)**: Tables that this table depends on (e.g. `users`, `organizations`).\n"
            "   - **Child Tables (Inbound FKs)**: Tables that depend on this table (e.g. `order_items`, `audit_logs`).\n"
            "   - **Cardinality & Key Columns**: Document joined columns (`source_col -> target_col`) and expected cardinality (1:1, 1:N, N:M).\n"
            "4. Operating Constraints:\n"
            "   - Only assert relationships that are explicitly confirmed by catalog constraints or foreign keys.\n"
            "   - If suggesting potential soft relationships (e.g. matching column names without FK constraints), explicitly label them as 'Inferred/Unenforced'.\n"
            "   - Strictly read-only operation."
        )

    @server.prompt(
        name="generate_readonly_query",
        description="Standardized workflow for formulating safe, optimized PostgreSQL read-only SQL queries.",
    )
    def generate_readonly_query(
        user_request: str,
        table_name: str = "",
        schema: str = "public",
    ) -> str:
        """Guide the model to construct a safe, high-performance read-only SQL query."""
        table_hint = f" involving table '{schema}.{table_name}'" if table_name else f" in schema '{schema}'"
        return (
            f"You are formulating a safe, production-grade read-only PostgreSQL query{table_hint}.\n\n"
            f"User Analytical Request:\n\"{user_request}\"\n\n"
            "Follow this query formulation workflow:\n"
            f"1. If table/column structures are uncertain, verify metadata first using `describe_table` or `describe_view`.\n"
            "2. Construct valid PostgreSQL SQL adhering to these strict security standards:\n"
            "   - **Read-Only Enforced**: Only `SELECT`, `WITH ... SELECT`, or `EXPLAIN SELECT` are allowed.\n"
            "   - **Strictly Prohibited**: `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE`, `CREATE`, `GRANT`, `REVOKE`, `COMMENT`, `VACUUM`, `ANALYZE`, transactions (`BEGIN`/`COMMIT`), and administrative commands.\n"
            "   - **Performance Best Practices**: Explicitly name required columns (avoid `SELECT *`), apply appropriate `WHERE` filters, leverage indexes, and enforce reasonable `LIMIT` clauses (default: 50, maximum: 1000).\n"
            "   - **JOIN Discipline**: Use explicit `INNER JOIN` / `LEFT JOIN` syntax with verified foreign key join predicates.\n"
            "3. Present the query with:\n"
            "   - The complete formatted SQL code block.\n"
            "   - A brief explanation of the query logic and join conditions.\n"
            "   - Clear instructions to execute the query via the `execute_readonly_query` tool."
        )
