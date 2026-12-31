# Worker messages

A worker is one process that runs the nodes of one pack: `python -I -m nodoscope_sdk.worker`. It connects to a named pipe
(Windows) or Unix socket. Each message is one JSON object, sent as bytes. Nothing is ever pickled. Data travels as files.

| Environment variable | |
|---|---|
| `NODOSCOPE_ADDRESS`, `NODOSCOPE_KEY` | Where to connect, and the key for it |
| `NODOSCOPE_SERVER` | Process number of the server |
| `NODOSCOPE_FOLDERS` | Folders to import from, for packs that aren't installed |
| `ORT_DISABLE_TELEMETRY` and others | Some libraries tell their makers how they are used, unless a variable says no. Nodoscope sets those that it knows |

| To the worker | |
|---|---|
| `run` | One task: function, settings, inputs, and an empty folder for the results. If the node asks for it, also what happened before, and where the program is that it needs |
| `cancel` | Stop this task at the next opportunity |
| `unload` | Let go of what nodes keep with `ctx.keep`, because another worker needs the graphics card |
| `stop` | End |

| From the worker | |
|---|---|
| `ready` | First message, with the protocol number and the versions of Python and the SDK |
| `started` | The task has begun. If the worker ends before that, the task runs again on another worker |
| `progress` | How far a task is. At most ten a second |
| `say` | A line for the user, `info` or `warning` |
| `preview` | A small picture of a result in the making |
| `done` | The outputs of the task |
| `failed` | `error`, `cancelled`, `memory` or `result`, with a message for the user, what they can do (`hint`), and a long text that opens with a click (`traceback`): the lines of a mistake in the code, or the `details` of a `NodeError` |

- A worker does one task at a time. It keeps listening on another thread, so `cancel` arrives during a task.
- A task that doesn't react to `cancel` within three seconds is ended together with its worker.
- What a node prints goes to the worker's log file, up to 5 MB. If the worker crashes, the user sees the last 50 lines.
- A worker has two minutes to say `ready`. After that, it is ended.
- If a worker ends before it was ready, another one takes its place. After two such starts, the pack has to do with the
  workers that it has. If there are none, its tasks fail: "The nodes of … don't start."
- On Windows, a worker turns off crash windows and crash reports for itself, so a crash ends it at once and sends nothing.
- When the pipe closes, the worker ends itself. If it is stuck, the system ends it: with a job object on Windows, and with
  the parent-death signal on Linux. On macOS, a stuck worker ends as soon as the node lets go of the interpreter.
- When a worker ends, everything that it started ends with it.
