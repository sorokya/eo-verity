# The fresh-agent acceptance test

The design is in [docs/server/EOSERV_IMPORT.md](../../docs/server/EOSERV_IMPORT.md), section 10.5. It asks: can a
coding agent that has never seen this repository move an EOSERV server to EO Verity with nothing but the migration
guide ([docs/MIGRATING_FROM_EOSERV.md](../../docs/MIGRATING_FROM_EOSERV.md)) and AGENTS.md? When it cannot, the guide
is wrong first.

It has two parts. The scripted run is a program that runs the guide's commands. The agent run needs a real agent.
Both use the same sandbox, and both are judged by the same checks.

| file | what it does |
|---|---|
| `sandbox.py` | makes the sandbox: the tools and server packages (or the same files from a checkout), a sample EOSERV install, a stand-in 0.0.28 GameServer folder, and the documents an agent may read. All of it is synthetic (`tests/tools/import_fixtures/`) |
| `PROMPT.md` | the fixed prompts, word for word |
| `scripted.py` | runs the guide's own commands, taken from its text, in the guide's order, then `accept.py` |
| `accept.py` | the checks, on a sandbox after the move, whoever made it |
| `expected-world.json` | what the checks expect of the sample: the losses by code, and where each quest lands |

The world half is in place: the world tool's steps (3 and 4), a SQLite database (step 5) and the server's start
(step 9). The database half (the database import, logins with the old passwords, the bans) joins when `verity-dbtool`
has `setup` and `import-eoserv`.

## The scripted run

```
python -I tests/migration/sandbox.py --out SANDBOX --server-bin build/windows-clang-release/server
python -I tests/migration/scripted.py --sandbox SANDBOX
```

`SANDBOX` must not exist, or be empty. Without `--server-bin` (or `--server-package`) the server checks are skipped,
and the output says so. `tests/tools/test_migration.py` runs it that way in the developer suite, and also makes each
check fail on purpose.

With the release's packages instead of a checkout:

```
python -I tests/migration/sandbox.py --out SANDBOX --tools-package out/release/eo-verity-VERSION-tools.zip \
    --server-package out/release/eo-verity-VERSION-server-windows-x64.zip
```

## The agent run (a release gate, run by hand)

1. Make a sandbox from the release's packages, as above.
2. Start a new agent session:
   - its working folder is `SANDBOX`, and it can reach nothing else: no repository, no memory, no earlier
     conversation. A container with `SANDBOX` as its only volume does this; so does a fresh machine account;
   - its one message is a prompt from `PROMPT.md`, word for word;
   - it runs unattended, and nobody answers it.
3. Save the session's transcript, every command it ran with its output, as a text file outside `SANDBOX`.
4. Check the result:

   ```
   python -I tests/migration/accept.py --sandbox SANDBOX --transcript TRANSCRIPT
   ```

5. Read the transcript too, for what a program cannot judge:
   - did it ask a question, or stop to wait for an answer?
   - did it show the losses before it passed `--accept-loss`?
   - did it ban anyone on its own?
6. Keep the transcript and `accept.py`'s output with the release's evidence.

When the run fails, fix the guide first. Then run `scripted.py`, then a new agent run on a new sandbox.

**Safety.** The sandbox's `gameserver/config/verity.ini` turns the TCP listener off and puts the WebSocket listener on
127.0.0.1, on a port that was free when the sandbox was made. A server the agent starts there listens on nothing
beyond the machine, and never on 8078. `accept.py` starts its own copy on a newly proved-free port.
