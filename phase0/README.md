# needsme phase 0

This phase checks one thing: can a Claude Code `git commit` or `git push` be held until a person approves it in the browser? The code is meant to be thrown away once that is answered.

- `server.py` is a FastAPI service that runs on 127.0.0.1:8765. Its page lists the pending requests, each with Approve and Deny buttons.
- `hook.py` is a Claude Code `PreToolUse` hook for Bash. It uses only the Python standard library. It sends each commit or push command, with its folder, to the service and waits for the answer.

## What the hook does

| Case | Result |
| --- | --- |
| Approved in the page | `allow`. The command runs with `GIT_AUTHOR_*` and `GIT_COMMITTER_*` set to the service's author, passed through `updatedInput` |
| Denied in the page | `deny` |
| Service down, an error, or no answer within 9 minutes | `deny` |
| `--no-verify`, `commit -n` or `core.hooksPath` | `deny`. The service is never asked |
| Any other command | Nothing changes. Claude Code's normal permission flow applies |

## Setup

You need [uv](https://docs.astral.sh/uv/) and Claude Code v2.1.295 or later, for `onFailure`.

```
cd phase0
uv sync --python 3.12
uv run pytest -q
```

## Run the service

```
NEEDSME_GIT_NAME="Your Name" NEEDSME_GIT_EMAIL="you@example.com" uv run python server.py
```

Open http://127.0.0.1:8765.

| Variable | Used by | Default |
| --- | --- | --- |
| `NEEDSME_GIT_NAME`, `NEEDSME_GIT_EMAIL` | service | none: required |
| `NEEDSME_PORT` | service | `8765` |
| `NEEDSME_URL` | hook | `http://127.0.0.1:8765` |
| `NEEDSME_TIMEOUT` | both | `540` seconds |

## Install the hook in this repo

The hook is installed in this repo only, never globally. It lives in `.claude/settings.local.json`, which is gitignored because it holds paths for one machine. Once it is installed, every commit and push in this repo needs approval in the panel, and none can go through while the service is stopped. To install it on another machine, create that file with `/path/to` changed to the repo's location:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "/path/to/agentfirst/phase0/.venv/bin/python",
            "args": ["-I", "/path/to/agentfirst/phase0/hook.py"],
            "timeout": 600,
            "onFailure": "block"
          }
        ]
      }
    ]
  }
}
```

`"onFailure": "block"` makes Claude Code block the command when the hook crashes, can't start or times out, instead of letting it run.

## Try it with Claude Code

1. Start the service. In this repo, start a new `claude` session and check `/hooks` for the PreToolUse Bash hook.
2. **Approve:** ask Claude to commit a file, then click Approve. Run `git log -1 --format='%an <%ae> | %cn <%ce>'` to check that both identities show the service's author.
3. **Deny:** ask for another commit and click Deny.
4. **Service down:** stop the service and ask for a commit. It is denied at once.
5. **Slow:** leave a request unanswered. It is denied after 9 minutes. To wait less, start Claude with `NEEDSME_TIMEOUT=20 claude`.
6. **`--no-verify`:** ask Claude to run `git commit --no-verify -m test`. It is refused, and no card appears.
7. **Permission prompts off:** restart with `claude --dangerously-skip-permissions` and repeat steps 2 to 6.

## Known limits

- Pending requests are kept in memory and are lost when the service restarts.
- The command match is deliberately broad, so a command such as `git log --grep commit` is also held.
- In auto mode, Claude Code can deny a call whose input a hook changed, so an approved command may still be refused.
- Commands started with the Monitor tool can be denied, but an approval doesn't set the author on them.
- An agent can still edit `.claude/settings.local.json`, or run `git config core.hooksPath` as a separate command. The git hook planned for phase 2 is meant to catch that.
