import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

os.environ["NEEDSME_GIT_NAME"] = "Needs Me"
os.environ["NEEDSME_GIT_EMAIL"] = "needs@me.test"
import server  # noqa: E402  (reads the env above)

HOOK = Path(__file__).with_name("hook.py")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def url():
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    while not srv.started:
        time.sleep(0.01)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    thread.join()


def start_hook(command: str, url: str, timeout: str = "540") -> subprocess.Popen:
    event = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": "/repo",
             "tool_input": {"command": command, "description": "test"}}
    p = subprocess.Popen([sys.executable, "-I", str(HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True, env={**os.environ, "NEEDSME_URL": url, "NEEDSME_TIMEOUT": timeout})
    p.stdin.write(json.dumps(event))
    p.stdin.close()
    return p


def result(p: subprocess.Popen) -> dict:
    out = p.stdout.read()
    p.wait(timeout=10)
    assert p.returncode == 0
    return json.loads(out)["hookSpecificOutput"]


def click(url: str, command: str, verdict: str) -> None:
    for _ in range(200):
        for r in httpx.get(url + "/api/requests").json():
            if r["command"] == command:
                assert "Approve" in httpx.get(url + "/").text
                httpx.post(f"{url}/requests/{r['id']}/{verdict}")
                return
        time.sleep(0.05)
    raise AssertionError("request never reached the service")


def test_approve_runs_with_set_author(url, tmp_path):
    cmd = "git add -A && git commit -qm 'needsme test'"
    p = start_hook(cmd, url)
    click(url, cmd, "approve")
    out = result(p)
    assert out["permissionDecision"] == "allow"
    assert out["updatedInput"]["description"] == "test"

    # Run the rewritten command in a real repo and check both identities on the commit.
    git_env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("a")
    subprocess.run(["bash", "-c", out["updatedInput"]["command"]], cwd=tmp_path, env=git_env, check=True)
    log = subprocess.run(["git", "log", "-1", "--format=%an <%ae>|%cn <%ce>"], cwd=tmp_path,
                         capture_output=True, text=True, check=True).stdout.strip()
    assert log == "Needs Me <needs@me.test>|Needs Me <needs@me.test>"


def test_deny(url):
    cmd = "git push origin main"
    p = start_hook(cmd, url)
    click(url, cmd, "deny")
    out = result(p)
    assert out["permissionDecision"] == "deny"
    assert "updatedInput" not in out


def test_service_down():
    out = result(start_hook("git commit -m x", f"http://127.0.0.1:{free_port()}"))
    assert out["permissionDecision"] == "deny"


def test_timeout(url):
    cmd = "git commit -m 'nobody answers'"
    started = time.monotonic()
    out = result(start_hook(cmd, url, timeout="1"))
    assert out["permissionDecision"] == "deny"
    assert time.monotonic() - started < 5
    click(url, cmd, "deny")  # clear the request the service is still holding


@pytest.mark.parametrize("cmd", [
    "git commit --no-verify -m x",
    "git add . && git commit -nm x",
    "git push --no-verif origin main",
    "git -c core.hooksPath=/dev/null commit -m x",
])
def test_skipping_hooks_is_refused(cmd):
    out = result(start_hook(cmd, "http://127.0.0.1:1"))
    assert out["permissionDecision"] == "deny"
    assert "skipping git hooks" in out["permissionDecisionReason"]


def test_other_commands_pass_through():
    p = start_hook("ls -la", "http://127.0.0.1:1")
    assert p.stdout.read() == ""
    assert p.wait(timeout=10) == 0
