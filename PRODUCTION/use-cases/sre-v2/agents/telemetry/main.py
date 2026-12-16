"""Entry point of the telemetry agent (AgentCore Runtime HTTP contract on port 8080)."""
from sre2agent import server, specialists

if __name__ == "__main__":
    server.run(specialists.tool_handler("telemetry"))
