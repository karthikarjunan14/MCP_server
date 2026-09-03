# Stage: Base Python runtime
FROM python:3.12-slim

# Container environment settings
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# Set working directory
WORKDIR /app

# Create unprivileged non-root user and group
RUN groupadd --system --gid 10001 mcpuser && \
    useradd --system --uid 10001 --gid mcpuser --no-create-home --shell /usr/sbin/nologin mcpuser

# Install application dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source code
COPY src/ ./src/

# Expose Streamable HTTP transport port
EXPOSE 8000

# Switch to non-root user
USER 10001:10001

# Run MCP server
ENTRYPOINT ["python", "src/server.py"]

