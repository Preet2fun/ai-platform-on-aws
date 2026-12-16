"""Entry point of the investigator agent (AgentCore Runtime HTTP contract on port 8080)."""
from sre2agent import investigator, server
if __name__ == "__main__":
    server.run(investigator.handler)
