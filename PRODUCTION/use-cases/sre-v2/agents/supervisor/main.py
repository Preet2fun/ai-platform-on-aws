"""Entry point of the supervisor agent (AgentCore Runtime HTTP contract on port 8080)."""
from sre2agent import server, supervisor
if __name__ == "__main__":
    server.run(supervisor.handler)
