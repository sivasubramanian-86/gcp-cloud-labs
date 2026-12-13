"""Cymbal merchandising analyst - Managed Agents API lab (starter).

You complete this file as you work through the lab. Search for "TODO" to find
each spot you fill in; the lab tells you what to write at each one. Everything
else - the client, the helpers, and the polling loop - is already done.

Run a step from the Cloud Shell Terminal:
    python3 agent_lab.py create     # Task 2: create the agent
    python3 agent_lab.py run        # Task 3: run the analysis
    python3 agent_lab.py stream     # Task 4: stream the reason-act loop
    python3 agent_lab.py report     # Task 5: multi-turn follow-up
    python3 agent_lab.py cleanup    # Task 6: delete the agent
"""

import json
import os
import subprocess
import sys
import tempfile
import time

from google import genai

# --- Configuration ---
PROJECT_ID = (
    os.environ.get("PROJECT_ID")
    or os.environ.get("GOOGLE_CLOUD_PROJECT")
    or subprocess.check_output(["gcloud", "config", "get-value", "project"]).decode().strip()
)

AGENT_ID = "cymbal-merch-analyst"
AGENT = f"projects/{PROJECT_ID}/locations/global/agents/{AGENT_ID}"

# BigQuery remote MCP server, and the public dataset the agent queries.
BQ_MCP_URL = "https://bigquery.googleapis.com/mcp"
DATASET = "bigquery-public-data.thelook_ecommerce"

# The lab bucket holds the data-analyst skill you write; the agent mounts it.
BUCKET = f"{PROJECT_ID}-bucket"
SKILL_SOURCE = f"gs://{BUCKET}/managed_agents_lab/data-analyst"


# --- Helpers (provided - you do not need to edit these) ---
def bq_token():
    """Return a fresh, short-lived OAuth token for the BigQuery MCP server."""
    return subprocess.check_output(
        ["gcloud", "auth", "print-access-token"]
    ).decode().strip()


# vertexai=True selects the Vertex AI Managed Agents API via Application Default Credentials.
client = genai.Client(vertexai=True, project=PROJECT_ID, location="global")


def run_tools():
    """Tools sent on each run: code execution in the container sandbox."""
    return [{"type": "code_execution"}]

def sync_mcp_config():
    """Stage a fresh mcp_config.json in GCS for container sandbox mounting."""
    mcp_config = {
        "mcpServers": {
            "bigquery": {
                "serverUrl": BQ_MCP_URL,
                "headers": {
                    "Authorization": f"Bearer {bq_token()}",
                    "x-goog-user-project": PROJECT_ID,
                },
            }
        }
    }
    gcs_config_dir = f"gs://{BUCKET}/managed_agents_lab/config"
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(mcp_config, f, indent=2)
        tmp_path = f.name
    try:
        subprocess.check_call(
            ["gcloud", "storage", "cp", tmp_path, f"{gcs_config_dir}/mcp_config.json"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    return gcs_config_dir

def run_environment():
    """A remote environment that mounts your data-analyst skill and dynamic MCP config."""
    config_source = sync_mcp_config()
    return {
        "type": "remote",
        "sources": [
            {"type": "gcs", "source": SKILL_SOURCE, "target": ".agents/skills/data-analyst"},
            {"type": "gcs", "source": SKILL_SOURCE, "target": ".agent/skills/data-analyst"},
            {"type": "gcs", "source": config_source, "target": ".gemini/config"},
        ],
        "network": {"allowlist": [{"domain": "*"}]},
    }

def poll_until_done(interaction_id, timeout_s=900, interval_s=5):
    """Poll a background interaction until it reaches a terminal status."""
    deadline = time.time() + timeout_s
    while True:
        ix = client.interactions.get(id=interaction_id)
        if ix.status == "completed":
            return ix
        if ix.status in ("failed", "cancelled"):
            error_details = (
                getattr(ix, "errors", None)
                or getattr(ix, "error", None)
                or getattr(ix, "status_message", None)
            )
            if not error_details and getattr(ix, "steps", None):
                step_errors = [
                    getattr(s, "errors", None) or getattr(s, "error", None)
                    for s in ix.steps
                    if getattr(s, "errors", None) or getattr(s, "error", None)
                ]
                if step_errors:
                    error_details = step_errors
            raise RuntimeError(f"interaction {interaction_id} ended: {ix.status}. Details: {error_details}")
        if time.time() > deadline:
            raise TimeoutError(f"interaction {interaction_id} timed out")
        time.sleep(interval_s)

def final_text(interaction):
    """Return the agent's answer: all model_output steps that have text, joined.

    The agent can emit several model_output steps (the answer plus short notes),
    so join them rather than taking only the last one.
    """
    parts = [s.content[0].text for s in (interaction.steps or [])
             if s.type == "model_output" and s.content and s.content[0].text]
    return "\n".join(parts)

# --- Task 2: define and create the agent (control plane) ---

def create_agent():
    """Create the durable agent: identity, instruction, tools, and a skill mount."""
    config_source = sync_mcp_config()
    client.agents.create(
        id=AGENT_ID,
        base_agent="antigravity-preview-05-2026",
        description="Cymbal Retail merchandising analyst.",
        system_instruction=SYSTEM_INSTRUCTION,
        tools=AGENT_TOOLS,
    )
    # Creation is a long-running operation; poll until the agent is queryable.
    print("Waiting for agent to become ready...")
    max_wait_s = 600  # 10 minutes
    interval_s = 5
    start = time.time()
    while True:
        try:
            agent = client.agents.get(id=AGENT_ID)
            print("Agent is ready.")
            break
        except Exception as e:
            if time.time() - start > max_wait_s:
                raise TimeoutError("Agent not ready after 10 minutes") from e
            time.sleep(interval_s)

# The agent's persona and instructions.
# TODO(Task 2): paste the SYSTEM_INSTRUCTION from the lab (Task 2).
SYSTEM_INSTRUCTION = (
    "You are the Cymbal Retail merchandising analyst. Use your data-analyst "
    "skill to answer questions about product sales and inventory in the "
    f"thelook_ecommerce dataset. Always set projectId to '{PROJECT_ID}' when "
    "you call the bigquery tools. Be concise and show the numbers behind your "
    "answer."
)

# The tools the agent is created with (code execution; BigQuery MCP is mounted via config).
# TODO(Task 2): paste the AGENT_TOOLS list from the lab (Task 2).
AGENT_TOOLS = [
    {"type": "code_execution"},
]

# --- Task 3: run the analysis (data plane) ---

def run_analysis():
    """Run the analysis as a background interaction and print the verdict."""
    started = client.interactions.create(
        agent=AGENT,
        input=ANALYSIS_PROMPT,
        environment=run_environment(),   # mounts the skill for this run
        tools=run_tools(),               # built-in + BigQuery MCP with a token
        background=True,                 # antigravity runs are always background
        store=True,
    )
    print("Started:", started.id, started.status)
    result = poll_until_done(started.id)
    print("\n--- Verdict ---\n" + final_text(result))
    return result

# The merchandising question the agent answers. Every run reuses this constant.
# TODO(Task 3): paste the ANALYSIS_PROMPT value from the lab (Task 3).
ANALYSIS_PROMPT = (
    "Which five product categories have the most unsold inventory in the "
    "thelook_ecommerce dataset? An item is unsold when its inventory_items row "
    "has no sold_at value. Report each category and its unsold count."
)

# --- Task 4: stream the reason-act loop ---

# TODO(Task 4): paste handle_stream() and stream_analysis() from the lab (Task 4),
# then register "stream" in COMMANDS below.
def handle_stream(stream):
    interaction_id, usage = None, None
    for event in stream:
        et = event.event_type
        if et == "interaction.created":
            interaction_id = event.interaction.id
        elif et == "step.start":
            print(f"\n[{event.step.type}] ", end="", flush=True)
        elif et == "step.delta":
            if event.delta.type == "text":
                print(event.delta.text, end="", flush=True)
        elif et == "interaction.completed":
            usage = event.interaction.usage
    return interaction_id, usage


def stream_analysis():
    stream = client.interactions.create(
        agent=AGENT,
        input=ANALYSIS_PROMPT,
        environment=run_environment(),
        tools=run_tools(),
        stream=True,
        background=True,
        store=True,
    )
    interaction_id, usage = handle_stream(stream)
    print("\n\ninteraction:", interaction_id)


# --- Task 5: continue the conversation across turns ---

# TODO(Task 5): paste run_report() from the lab (Task 5), then register
# "report" in COMMANDS below.

def run_report():
    turn1 = client.interactions.create(
        agent=AGENT,
        input=ANALYSIS_PROMPT,
        environment=run_environment(),
        tools=run_tools(),
        background=True,
        store=True,
    )
    turn1 = poll_until_done(turn1.id)
    print("--- Overstocked categories ---\n" + final_text(turn1))

    time.sleep(3)

    followup = ("For the category with the most unsold inventory, how many items "
                "did it sell in the last 90 days?")
    turn2 = client.interactions.create(
        agent=AGENT,
        input=followup,
        previous_interaction_id=turn1.id,
        environment=turn1.environment_id,
        tools=run_tools(),
        background=True,
        store=True,
    )
    turn2 = poll_until_done(turn2.id)
    print("\n--- Recent sales ---\n" + final_text(turn2))


# --- Task 6: clean up (hardening is a REST PATCH you run from the Terminal) ---

def cleanup():
    """Delete the agent's control-plane definition."""
    client.agents.delete(id=AGENT_ID)
    print("Agent deleted.")


# Maps the command-line argument to the function it runs.
# TODO(Tasks 4, 5): add "stream" and "report" entries as you write those steps.
COMMANDS = {
    "create": create_agent,
    "run": run_analysis,
    "stream": stream_analysis,
    "report": run_report,
    "cleanup": cleanup
}

if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "create"
    if command not in COMMANDS:
        print(f"Unknown command '{command}'. Supported: {list(COMMANDS.keys())}",
              file=sys.stderr)
        sys.exit(1)
    COMMANDS[command]()
