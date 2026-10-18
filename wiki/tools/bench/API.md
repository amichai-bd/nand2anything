# Catalog and loader API

Both clients use the [bench service](SPEC.md). These endpoints require its
normal session and request guards. Clients never open devices or validate
artifact receipts themselves.

## Catalog and actions

`GET /api/boards/{board}/catalog` returns
`{board,images:[item],programs:[item]}`. Each item has
`{id,label,project,eligible,reasons:[{category,reason}],provenance}`.
`provenance` is null for queue images/programs, or the external import
`{kind,source,retention_sha256,proof_sha256,tool}` original evidence identity. IDs are opaque,
immutable content identities; labels are display text. An ID binds captured
image/receipt or manifest/segment bytes and the configured board contract.
External imports additionally bind the retained provenance proofs.
Eligibility is advisory and rechecked at confirmation and execution. Invalid
images remain visible with their reason. A missing selection stays unselected;
clients never substitute another ID based on label or position.

| Request | JSON body | Successful response |
| --- | --- | --- |
| `POST /api/boards/{board}/confirm` | `{action:"program",image:id}` or `{action:"load",program:id}` | `{action,subject,token,expires_in}` |
| `POST /api/boards/{board}/program` | `{image:id,token}` | Full board state after completion |
| `POST /api/boards/{board}/load` | `{program:id,token}` | Full board state after completion |

Display the exact subject before executing. The 60-second token is single-use,
bound to session, board, action, immutable content and (for load) the programmed
image. Execution revalidates the catalog and uses captured bytes, never a
mutable filename. A changed ID requires a new confirmation. Do not retry an
uncertain POST; reconnect and inspect state.

## State and errors

Existing `type:"board"` WebSocket messages and `/api/state` gain `loader`:

```json
{"project":null,"image":null,"program":null,"busy":null,
 "cpu":"unknown","progress":null,"error":null}
```

IDs/project are strings when known. `busy` is `null`, `"program"` or `"load"`;
`cpu` is `"unknown"`, `"held"` or `"running"`. Progress is
`{action,phase,current,total,segment}`: byte counters are integers or null,
segment is a filename or null. Phases are `programming`, `hold`, `write-verify`,
`verified`, `entry`, `complete`. Full board pushes occur at start, phase changes,
measured transfer progress and completion/failure; initial attach to the
WebSocket receives the current state. Unknown counters mean indeterminate,
never elapsed-time percentages. `error` retains `{category,error}` after failure
until another action starts. Programming output streams as
`{type:"program-log",board,text}`. It is not an action-log field.

HTTP errors use `{error,category}`: 400 `input`, 403 `confirmation`, 404
`not-found`, 409 `admission`/`state`/`busy`/`identity` or presence refusal,
502 `programmer`/`endpoint`/`verify`. Existing authentication errors retain
their existing shape. Failed transfers identify the segment. Failed HOLD or
lost RELEASE acknowledgement means CPU state unknown; failed write/verify
means held. No endpoint failure is silently retried.

## Backend consumers

`bench.loader.project(board)` returns the successfully programmed image's
project or null. `async with bench.loader.session(board) as client` acquires
the shared board/UART lease and validates endpoint identity. It yields the
synchronous `uart_mem.Client`. Use `await loader.worker(client.read, address,
length)` (or shield and join the whole consumer thread) so cancellation cannot
release the lease while IO continues. No nested UART acquisition. Screen
consumers issue reads only, never hold/release/entry/write.

`loader.on_invalidate` accepts `async callback(board,reason)`; reasons are
`reprogram`, `detach`, `endpoint`, `load`. Callbacks discard cached frames and
old-generation publications; they must not acquire the lease or wait on UART
IO. Programming clears old identity before attempting the programmer; detach
and endpoint failure clear identity and close transport. Loading clears the
loaded-program identity. A failed endpoint requires explicit recovery.

## Offline artifacts

Programs live below `workdir/bench/programs/<project>/<label>/manifest.json`:
`{schema_version:1,entry,segments:[{path,address,byte_length,sha256}]}`; extra
provenance fields are retained in the content identity. Segment paths are
adjacent filenames, nonempty, hash-checked, within the configured writable and
held-readable map, and nonoverlapping including final-word padding. Entry is
fixed by the endpoint contract and must lie in a loaded segment.

External retained n2d fits use `python3 tools/bench/external_import.py
--retained DIR --manifest-sha256 SHA --board BOARD --destination workdir/bench`.
This only stages artifacts. It pins the original retention manifest, recomputes
artifact digests, checks original source/input closure and board/device,
successful timing/resource/warning evidence, command and tool version.
`external-import.json` and byte-for-byte original proofs accompany the SOF;
there is no fabricated queue job or receipt. Catalog/confirmation/execution
revalidate those proofs; subjects explicitly name external import, original
source, tool and proof hash. Missing/mismatched proof is ineligible.

## Browser catalog lifecycle

Refresh fetches the catalog independently of the board-presence probe, including
when the board WebSocket is disconnected. A synthesis job newly reaching
`passed` refreshes its board's catalog; multiple completions in one snapshot
coalesce per board. Duplicate snapshots and non-success transitions do not
trigger catalog fetches. Newer fetches supersede both stale successes and stale
errors. Selection survives only while its exact immutable ID exists; an action
captures that ID before confirmation and never substitutes or retries a POST.
The fake DOM/HTTP/WebSocket lifecycle test executes shipped `bench.js` with
Node.js, covering offline additions, admission pushes, request races and
selection/confirmation failure behavior without hardware.

## Private failure diagnostics

The daemon's optional `--loader-diagnostics-dir DIR` requires an existing,
owned mode-0700 directory below this checkout's `workdir`, without symlinks.
It writes at most eight exclusive mode-0600 files, each at most 16 KiB; it
never overwrites receipts. A full/unwritable store preserves the original
failure but cannot save another record. Omit the option to disable capture.

Only held load transfers are observed: command/sequence/address/length,
monotonic transmit/flush/deadline/end times, byte and parser/CRC counts,
last successful command, segment/block/phase, a 2048-byte raw RX tail and a
1024-byte pending-buffer tail. Capture precedes endpoint invalidation;
transmitted payloads, credentials, keyboard traffic and released-CPU output
are not collected. Records are private task artifacts, never HTTP/WS or
shared action-log fields. Raw memory responses can contain program data;
retain them only in that private directory. Timeout, baud, framing, verify,
poison/drop and no-retry behavior are unchanged. Fake failure tests cover
truncated, mismatched and CRC-invalid RX, bounded storage and public-output
isolation. The retained `held` CPU state reflects the acknowledged transaction,
not a fresh physical observation.
