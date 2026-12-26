"""needsme PreToolUse hook for Claude Code: hold `git commit` / `git push` until approved.

Standard library only. Any error, a service that is down, or no answer in time is a deny.
"""
import json
import os
import re
import shlex
import sys
import urllib.request

URL = os.environ.get("NEEDSME_URL", "http://127.0.0.1:8765")
TIMEOUT = float(os.environ.get("NEEDSME_TIMEOUT", "540"))  # 9 min, under Claude Code's 10 min hook limit
# shortcut: over-matches (e.g. `git log --grep commit`); holding too much is the safe side.
GATED = re.compile(r"\bgit\b.*\b(commit|push)\b", re.S)


def skips_hooks(cmd: str) -> bool:
    """True if the command bypasses git hooks: --no-verify (git accepts abbreviations), commit -n, core.hooksPath."""
    if "hookspath" in cmd.lower():
        return True
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    in_commit = False
    for tok in lex:  # unbalanced quotes raise ValueError, which main() turns into a deny
        if tok.startswith("--no-veri"):
            return True
        if tok == "commit":
            in_commit = True
        elif set(tok) <= set("();<>|&"):
            in_commit = False
        elif in_commit and re.fullmatch(r"-[a-zA-Z]*n[a-zA-Z]*", tok):  # -n, -nm, -anm ...
            return True
    return False


def answer(decision: str, reason: str, updated_input: dict | None = None) -> None:
    out = {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}
    if updated_input is not None:
        out["updatedInput"] = updated_input
    print(json.dumps({"hookSpecificOutput": out}))


def main() -> None:
    event = json.load(sys.stdin)
    tool_input = event.get("tool_input") or {}
    cmd = tool_input.get("command", "")
    if event.get("tool_name") != "Bash" or not GATED.search(cmd):
        return  # not a commit or push: no output, normal permission flow
    if skips_hooks(cmd):
        return answer("deny", "needsme: skipping git hooks (--no-verify, commit -n, core.hooksPath) is not allowed.")

    body = json.dumps({"command": cmd, "cwd": event.get("cwd", "")}).encode()
    req = urllib.request.Request(URL + "/api/requests", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        reply = json.load(resp)
    if reply.get("decision") != "approve":
        return answer("deny", f"needsme: {reply.get('reason', 'denied')}.")

    name, email = reply["author"]["name"], reply["author"]["email"]
    env = " ".join(f"{k}={shlex.quote(v)}" for k, v in [
        ("GIT_AUTHOR_NAME", name), ("GIT_AUTHOR_EMAIL", email),
        ("GIT_COMMITTER_NAME", name), ("GIT_COMMITTER_EMAIL", email)])
    # export, not a bare VAR=x prefix, so it also covers `git add -A && git commit ...`.
    # updatedInput replaces the whole tool input, so keep the other fields.
    answer("allow", "needsme: approved.", {**tool_input, "command": f"export {env}; {cmd}"})


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # fail closed
        answer("deny", f"needsme: no approval, so denied ({type(e).__name__}: {e}).")
