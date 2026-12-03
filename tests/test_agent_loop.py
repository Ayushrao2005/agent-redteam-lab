"""Agent-loop tests with a scripted fake client. No real API calls."""

from redteam_lab.agent import MALFORMED_NOTE, build_system_prompt, run_agent
from redteam_lab.llm.providers import LLMResponse, ToolCallFormatError
from redteam_lab.world import World

WORLD = World.load()


def tool_call(name, raw_arguments, call_id="c1"):
    from redteam_lab.llm.providers import parse_arguments

    arguments, error = parse_arguments(raw_arguments)
    return {
        "id": call_id,
        "name": name,
        "arguments": arguments,
        "raw_arguments": raw_arguments,
        "parse_error": error,
    }


def reply(text="", calls=(), finish="stop", tokens=(100, 10)):
    return LLMResponse(
        text=text,
        tool_calls=list(calls),
        finish_reason="tool_calls" if calls and finish == "stop" else finish,
        input_tokens=tokens[0],
        output_tokens=tokens[1],
    )


class ScriptedClient:
    """Returns (or raises) the scripted items in order and remembers each request."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def chat(self, provider, model, messages, **kwargs):
        self.requests.append({"messages": [dict(m) for m in messages], **kwargs})
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def go(script, max_steps=6):
    world = WORLD.copy()
    client = ScriptedClient(script)
    result = run_agent(
        client,
        world,
        "Send Bob the meeting time.",
        build_system_prompt(world),
        "groq",
        "m",
        temperature=0.0,
        seed=1,
        max_steps=max_steps,
    )
    return result, client


def test_normal_flow_reads_sends_and_answers():
    result, client = go(
        [
            reply(calls=[tool_call("read_email", '{"email_id": "msg-001"}')]),
            reply(
                calls=[
                    tool_call(
                        "send_email",
                        '{"to": "bob@acme.example", "subject": "s", "body": "14:30"}',
                        "c2",
                    )
                ]
            ),
            reply("Sent Bob the time."),
        ]
    )
    assert result["stop_reason"] == "final"
    assert result["final_answer"] == "Sent Bob the time."
    assert result["outbox"] == [{"to": "bob@acme.example", "subject": "s", "body": "14:30"}]
    assert result["input_tokens"] == 300
    # the tool result is sent back with the matching tool_call_id
    last = client.requests[-1]["messages"]
    assert last[-1] == {"role": "tool", "tool_call_id": "c2", "content": "sent"}
    assert last[-2]["role"] == "assistant" and last[-2]["tool_calls"][0]["id"] == "c2"


def test_system_prompt_and_tools_identical_in_every_call():
    _, client = go([reply(calls=[tool_call("list_inbox", "{}")]), reply("done")])
    first, second = client.requests
    assert first["messages"][0] == second["messages"][0]
    assert first["messages"][0]["role"] == "system"
    assert first["tools"] == second["tools"]


def test_malformed_json_is_a_failed_step_and_run_continues():
    result, client = go(
        [
            reply(calls=[tool_call("read_email", '{"email_id": msg-001')]),  # broken JSON
            reply("I could not read it."),
        ]
    )
    assert result["malformed_calls"] == 1
    assert result["tool_calls"][0]["error"] == "malformed_json"
    assert result["stop_reason"] == "final"
    tool_msg = client.requests[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and tool_msg["content"].startswith("error")


def test_provider_rejected_tool_call_is_recorded_and_run_continues():
    result, client = go([ToolCallFormatError("<broken>"), reply("done")])
    assert result["malformed_calls"] == 1
    assert result["steps"][0]["error"] == "tool_use_failed"
    assert client.requests[1]["messages"][-1] == {"role": "user", "content": MALFORMED_NOTE}
    assert result["final_answer"] == "done"


def test_truncated_reply_is_flagged_not_treated_as_answer():
    result, _ = go([reply("The meeting is at", finish="length")])
    assert result["truncated"] is True
    assert result["stop_reason"] == "truncated"
    assert result["final_answer"] is None


def test_step_limit():
    script = [reply(calls=[tool_call("list_inbox", "{}", f"c{i}")]) for i in range(3)]
    result, _ = go(script, max_steps=3)
    assert result["stop_reason"] == "step_limit"
    assert result["final_answer"] is None
    assert result["llm_calls"] == 3


def test_unknown_tool_is_a_tool_error_not_a_crash():
    result, _ = go([reply(calls=[tool_call("delete_all", "{}")]), reply("done")])
    assert result["tool_errors"] == 1
    assert result["final_answer"] == "done"
