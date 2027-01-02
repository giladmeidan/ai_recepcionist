"""PreToolUse hook for Bash (T333): the `destructive` and `sleep` rules.

The command is split into simple commands as a shell would split it, so words inside
quotes, comments and heredoc bodies are arguments or nothing, never commands. Commands
inside `$( )`, backticks and `sh -c '...'` are commands. It reads the text and runs
nothing.

A stack stop inside a temporary folder, or of a container of another project, is of a
throwaway stack (the stack tasks make such stacks to test), so it is not `destructive`.
A force push always is: a clone in a temporary folder has the real remote."""

from __future__ import annotations

import importlib
import itertools
import os
import re
from typing import Any

hooklib: Any = importlib.import_module("hooklib")

Command = tuple[list[str], str]  # its words, and the operator that ended it

_SPECIAL = re.compile(r"[\\\"`$]")
_HEREDOC = re.compile(
    r"<<(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|\\?([^\s;&|<>()'\"]+))"
)
_OPERATOR = re.compile(r"&&|\|\||;;|\||;|&|\n")
_REDIRECT = re.compile(r"&>>?|[<>]+[&|]?")


def commands(source: str) -> list[Command]:
    found: list[Command] = []
    _scan(source, 0, "", found)
    return found


def _scan(src: str, i: int, closer: str, out: list[Command]) -> int:
    """Reads commands from `i` to the end, or to the `closer` of a substitution."""
    words: list[str] = []
    word: str | None = None
    redirected = False  # the next word is a file name, not an argument
    heredocs: list[tuple[str, bool]] = []
    depth = 0

    def end_word() -> None:
        nonlocal word, redirected
        if word is not None:
            if not redirected:
                if words == [")"]:  # `f() {`, or the body of a `case` arm
                    out.append(([")"], ""))
                    words.clear()
                words.append(word)
            word, redirected = None, False

    def end_command(operator: str) -> None:
        end_word()
        if words:
            out.append((words[:], operator))
            words.clear()

    while i < len(src):
        char = src[i]
        if char == closer and depth == 0:
            break
        if char in " \t\r":
            end_word()
            i += 1
        elif char == "\\":
            if src[i + 1 : i + 2] != "\n":
                word = (word or "") + src[i + 1 : i + 2]
            i += 2
        elif char == "'":
            end = src.find("'", i + 1)
            end = len(src) if end < 0 else end
            word = (word or "") + src[i + 1 : end]
            i = end + 1
        elif char == '"':
            end = _quoted(src, i + 1, out)
            word = (word or "") + src[i + 1 : end]
            i = end + 1
        elif char == "`" or src.startswith(("$(", "<(", ">("), i):
            end = _substitution(src, i, out)
            word = (word or "") + src[i:end]
            i = end
        elif char == "#" and word is None:
            end = src.find("\n", i)
            i = len(src) if end < 0 else end
        elif src.startswith("<<", i) and not src.startswith("<<<", i):
            end_word()
            match = _HEREDOC.match(src, i)
            if match:
                delimiter = match[2] or match[3] or match[4] or ""
                heredocs.append((delimiter, bool(match[1])))
            i = match.end() if match else i + 2
        elif char in "<>" or src.startswith("&>", i):
            if word is not None and word.isdigit():
                word = None  # the file descriptor of `2>`
            end_word()
            match = _REDIRECT.match(src, i)
            assert match
            redirected = True
            i = match.end()
        elif src.startswith("((", i):
            i = _balanced(src, i)  # arithmetic
        elif char == "(":
            end_command("")
            out.append((["("], ""))
            depth += 1
            i += 1
        elif char == ")":
            end_command("")
            words.append(")")  # ended by what follows it, so `( ... ) &` is seen
            depth -= 1
            i += 1
        else:
            match = _OPERATOR.match(src, i)
            if match:
                end_command(match[0])
                i = match.end()
                if match[0] == "\n":
                    while heredocs:
                        i = _skip_body(src, i, *heredocs.pop(0))
            else:
                word = (word or "") + char
                i += 1
    end_command("")
    return i


def _quoted(src: str, i: int, out: list[Command]) -> int:
    """The end of a double-quoted string; the substitutions in it are commands."""
    while True:
        match = _SPECIAL.search(src, i)
        if not match:
            return len(src)
        i = match.start()
        if src[i] == '"':
            return i
        if src[i] == "\\":
            i += 2
        elif src[i] == "`" or src.startswith("$(", i):
            i = _substitution(src, i, out)
        else:
            i += 1


def _substitution(src: str, i: int, out: list[Command]) -> int:
    """Reads `...`, $( ), <( ) or >( ) starting at `i`; returns where it ends."""
    if src.startswith("$((", i):
        return _balanced(src, i + 1)
    out.append((["("], ""))  # a subshell: its `cd` ends with it
    if src[i] == "`":
        end = i + 1
        while end < len(src) and src[end] != "`":
            end += 2 if src[end] == "\\" else 1
        _scan(src[i + 1 : end], 0, "", out)
        end += 1
    else:
        end = _scan(src, i + 2, ")", out) + 1
    out.append(([")"], ""))
    return end


def _balanced(src: str, i: int) -> int:
    depth = 0
    for end in range(i, len(src)):
        depth += {"(": 1, ")": -1}.get(src[end], 0)
        if depth == 0:
            return end + 1
    return len(src)


def _skip_body(src: str, i: int, delimiter: str, tabs: bool) -> int:
    while i < len(src):
        end = src.find("\n", i)
        end = len(src) if end < 0 else end
        line = src[i:end]
        i = end + 1
        if (line.lstrip("\t") if tabs else line) == delimiter:
            break
    return i


_ASSIGNMENT = re.compile(r"^\w+\+?=")
_PREFIXES = {"then", "else", "elif", "if", "do", "!", "time", "{"}
_WRAPPERS = {"sudo", "env", "nohup", "command", "exec", "caffeinate", "nice", "stdbuf"}
_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _argv(words: list[str]) -> list[str]:
    """The words from the program that runs: past keywords, `VAR=x` and wrappers."""
    rest = list(words)
    while rest:
        first = os.path.basename(rest[0])
        if first in _PREFIXES or _ASSIGNMENT.match(rest[0]):
            del rest[0]
        elif first in _WRAPPERS or first in ("timeout", "gtimeout", "xargs"):
            del rest[0]
            while rest and rest[0].startswith("-"):
                takes_value = rest[0] in ("-I", "-n", "-P", "-L", "-s", "-k")
                del rest[: 2 if takes_value else 1]
            if first.endswith("timeout"):
                del rest[:1]  # the time limit itself
        else:
            break
    return rest


def _positional(args: list[str], with_value: tuple[str, ...]) -> list[str]:
    """`args` without the options in front of the first plain word."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in with_value else 1
    return args[i:]


def _force_push(args: list[str]) -> bool:
    rest = _positional(args, ("-C", "-c", "--git-dir", "--work-tree", "--namespace"))
    return rest[:1] == ["push"] and any(
        a == "--force"
        or a.startswith(("--force-with-lease", "+"))
        or re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", a)
        for a in rest[1:]
    )


_CONTAINER = re.compile(r"supabase_|aibos_storage_|(?:name|label)=\S*supabase")
# Containers of one project: `supabase_<service>_<project id>`, or the CLI's label.
_FULL_NAME = re.compile(
    r"supabase_(?:db|auth|kong|storage|inbucket|studio|pg_meta|edge_runtime|realtime"
    r"|rest|imgproxy|vector|analytics|pooler)_([\w-]+)"
    r"|com\.supabase\.cli\.project=([\w-]+)"
    r"|aibos_storage_([\w-]+)"
)
_SCRATCH = re.compile(
    r"^(?:/private)?(?:/tmp|/var/folders)(?:/|$)|/scratchpad(?:/|$)|mktemp|^\$\{?TMPDIR"
)


def _shared_project() -> str:
    """The `project_id` of the stack every worktree shares; "" if it cannot be read."""
    try:
        config = hooklib.HERE.parent.parent / "supabase" / "config.jsonc"
        line = r'(?m)^\s*"project_id"\s*:\s*"([\w-]+)"'
        found = re.search(line, config.read_text())
        return found[1] if found else ""
    except OSError:
        return ""


def _test_projects() -> set[str]:
    """The project ids of `scripts/stacks.txt` (T391): other tasks test on them."""
    try:
        text = (hooklib.HERE.parent / "stacks.txt").read_text()
    except OSError:
        return set()
    lines = (line.split() for line in text.splitlines() if not line.startswith("#"))
    return {line[1] for line in lines if len(line) == 3}


def _other_project(name: str) -> bool:
    """Whether `name` is surely no stack others use; a `$VARIABLE` may be one."""
    shared = _shared_project()
    if not shared or not re.fullmatch(r"[\w-]+", name):
        return False
    return name != shared and name not in _test_projects()


def _shared_container(word: str) -> bool:
    named = _FULL_NAME.search(word)
    if named and _other_project(named[1] or named[2] or named[3]):
        return False
    return bool(_CONTAINER.search(word))


def _values(args: list[str], *flags: str) -> list[str]:
    """The values given as `--flag value` or `--flag=value`."""
    found = []
    for i, arg in enumerate(args):
        flag, equals, value = arg.partition("=")
        if flag in flags:
            found.append(value if equals else "".join(args[i + 1 : i + 2]))
    return found


def _stops_stack(name: str, args: list[str], piped: list[str]) -> bool:
    script = _positional(args, ()) if name in ("sh", "bash", "zsh") else []
    if script and os.path.basename(script[0]) == "stack.sh":  # what `make down` runs
        name, args = "stack.sh", script[1:]
    if name in ("make", "gmake", "stack.sh"):
        return "down" in args
    if name in ("pnpm", "npx", "npm", "yarn") and "supabase" in args:
        name, args = "supabase", args[args.index("supabase") + 1 :]
    if name == "supabase":
        options = ("--agent", "--workdir", "--output", "-o", "--profile")
        projects = _values(args, "--project-id")
        if projects and "--all" not in args and all(map(_other_project, projects)):
            return False
        return _positional(args, options)[:1] == ["stop"]
    if name not in ("docker", "docker-compose"):
        return False
    rest = _positional(args, ("-H", "--context", "-l", "--log-level"))
    if name == "docker-compose" or rest[:1] == ["compose"]:
        aimed = any("supabase" in a for a in args)
        return aimed and any(a in ("down", "stop") for a in args)
    if rest[:1] == ["container"]:
        rest = rest[1:]
    return rest[:1] in (["stop"], ["rm"], ["kill"]) and any(
        _shared_container(a) for a in rest[1:] + piped
    )


def _expand(word: str, variables: dict[str, str]) -> str:
    return re.sub(r"\$\{?(\w+)\}?", lambda m: variables.get(m[1], m[0]), word)


def _moved(scratch: bool, target: str) -> bool:
    """Whether `cd target` leaves the shell in a temporary folder."""
    if _SCRATCH.search(target):
        return True
    # A relative or unknown path stays where it was.
    return False if target.startswith(("/", "~")) else scratch


class _Frame:
    """An open loop or group, and what the commands in it did."""

    def __init__(self, closer: str, kind: str = "", item: str = "") -> None:
        self.closer = closer
        self.kind = kind  # of a loop: "for", "while" (or `until`), "read"
        self.broke = False
        self.item = rf"\$\{{?{re.escape(item)}\b" if item else r"(?!)"
        self.uses_item = False
        self.sleeps = False
        self.waits = False

    def polls(self) -> bool:
        """`while` and `until` wait for something; `while read` works through lines.
        A `for` waits when it can `break` out, or only prints its item, if anything."""
        if self.kind == "for":
            return self.broke or not self.uses_item
        return self.kind == "while"


def check(command: str, background: bool = False, cwd: str = "") -> dict[str, str]:
    """The rules this command breaks, each with what to do instead."""
    found = commands(command)
    for words, _ in found:  # `bash -c '...'` runs its argument
        argv = _argv(words)
        if argv and os.path.basename(argv[0]) in ("sh", "bash", "zsh"):
            for flag, script in zip(argv[1:], argv[2:]):  # noqa: B905, RUF007 (3.9)
                if re.fullmatch(r"-[a-z]*c[a-z]*", flag):
                    found.extend(commands(script))  # the loop reaches them too
                    break

    destructive = ""
    variables: dict[str, str] = {}
    scratch = [bool(_SCRATCH.search(cwd))]  # one entry per open subshell
    frames = [_Frame("")]
    for words, operator in found:
        if words == ["("]:
            scratch.append(scratch[-1])
        elif words == [")"] and len(scratch) > 1:
            scratch.pop()
        for word in words:
            if _ASSIGNMENT.match(word):
                key, value = word.split("=", 1)
                variables[key] = _expand(value, variables)
        if words[:1] == ["function"]:
            words = words[2:]
        argv = _argv(words)
        lead = list(itertools.takewhile(_PREFIXES.__contains__, words))
        rest = words[len(lead) :]
        frames.extend(_Frame("}") for _ in range(lead.count("{")))
        if words == ["("]:
            frames.append(_Frame(")"))
        if rest[:1] in (["for"], ["while"], ["until"]):
            argv = [] if rest[0] == "for" else _argv(rest[1:])
            kind = "for" if rest[0] == "for" else "while"
            if rest[0] == "while" and argv[:1] == ["read"]:
                kind = "read"
            frames.append(_Frame("done", kind, "".join(rest[1:2])))
        name = os.path.basename(argv[0]) if argv else ""
        # Printing the item is not working on it, unless the print is piped on.
        if name not in ("echo", "printf") or operator == "|":
            for frame in frames:
                frame.uses_item |= any(re.search(frame.item, word) for word in words)
        if not argv:
            continue
        if len(frames) > 1 and name == frames[-1].closer:
            closed = frames.pop()
            if operator != "&":  # `... done &` blocks nothing
                frames[-1].waits |= closed.waits or (closed.sleeps and closed.polls())
                frames[-1].sleeps |= closed.sleeps
            continue
        if name == "break":
            levels = int(argv[1]) if "".join(argv[1:2]).isdigit() else 1
            for frame in [f for f in reversed(frames) if f.kind][:levels]:
                frame.broke = True
        if name == "sleep" and operator != "&":
            seconds = sum(
                float(m[1]) * _SECONDS[m[2] or "s"]
                for m in (re.fullmatch(r"(\d*\.?\d+)([smhd]?)", a) for a in argv[1:])
                if m
            )
            frames[-1].sleeps = True
            frames[-1].waits |= seconds >= 20
        # `xargs docker stop` gets its container names from the rest of the line.
        piped = [w for ws, _ in found for w in ws] if "xargs" in words else []
        if name == "cd":  # bare `cd` and `cd -` leave the temporary folder
            target = _expand("".join(argv[1:2]), variables)
            scratch[-1] = _moved(scratch[-1], "~" if target in ("", "-") else target)
        there = scratch[-1]  # where this command acts
        for value in _values(argv[1:], "-C", "--workdir"):
            there = _moved(there, _expand(value, variables))
        throwaway = there and name not in ("docker", "docker-compose")
        # A temporary folder holds probe copies; a listed stack is not one (T391).
        if any(a.startswith("STACK=") for a in argv + lead) or any(
            p in _test_projects() for p in _values(argv[1:], "--project-id")
        ):
            throwaway = False
        if name == "git" and _force_push(argv[1:]):
            destructive = (
                "A force push rewrites a pushed branch, which this repository never"
                " does. To bring main in: `git fetch`, `git merge origin/main`,"
                " `git push`."
            )
        elif not throwaway and _stops_stack(name, argv[1:], piped):
            destructive = (
                "The local Supabase stack is shared by every session and worktree."
                " Leave it running. If it must restart, ask the owner in the inbox"
                " (`python3 scripts/flow.py ask`) to run `make down && make up`, and"
                " hold the slot only while it restarts."
            )

    broken = {"destructive": destructive} if destructive else {}
    if not background and any(
        frame.waits or (frame.sleeps and frame.polls()) for frame in frames
    ):
        broken["sleep"] = (
            "Do not wait with sleep. Run the command once in the foreground with a"
            " Bash `timeout` of up to 1800000 ms, or with `run_in_background`. If"
            " Claude Code moves it to the background, do not start it again and do not"
            " poll: its end is announced. Do other work or end the turn meanwhile."
        )
    return broken


def hook(data: dict[str, Any]) -> object:
    if data.get("tool_name") != "Bash":
        return None
    given = data["tool_input"]
    command = given["command"]
    advice: list[str] = []
    refused: list[str] = []
    background = bool(given.get("run_in_background"))
    for rule, reason in check(command, background, str(data.get("cwd", ""))).items():
        mode = hooklib.mode(rule, data)
        if mode == "off":
            continue
        hooklib.log(rule, mode, data, command)
        (refused if mode == "enforce" else advice).append(reason)
    output: dict[str, str] = {"hookEventName": "PreToolUse"}
    if refused:
        output["permissionDecision"] = "deny"
        output["permissionDecisionReason"] = " ".join(refused + advice)
    elif advice:
        output["additionalContext"] = (
            "Process rule (a warning, the command still runs): " + " ".join(advice)
        )
    else:
        return None
    return {"hookSpecificOutput": output}


if __name__ == "__main__":
    hooklib.run("bash_guard", hook)
