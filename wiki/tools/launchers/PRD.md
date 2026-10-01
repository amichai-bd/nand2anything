# Repository tool entrypoints

Developers should not need to remember Python implementation paths or required
flags to open the Linux workbench or repository observatory. Executable `bin/`
entrypoints provide a discoverable front door without replacing existing tools.

`bin/n2l_tui` collects missing local choices and opens the existing console
disconnected. `bin/dashbord` (owner spelling) and `bin/dashboard` open the
read-only dashboard. `bin/tools` exposes the documented public-tool inventory.
Arrows and Enter select one choice; Space toggles genuine multiple selections;
Escape cancels without launching a tool. Required paths and values have guided
entry. No-argument nonterminal invocations fail clearly rather than hang.

Explicit CLI arguments continue to work for scripting. Tool implementations
retain their own validation, planning, approval, protocol and dependency
contracts. Interactive builds require an explicit action and confirmation;
simply opening a launcher never compiles, installs dependencies or opens UART.
Physical commands are not automatically promoted from a generated plan.

Machine-local preferences live only under ignored workdir and are revalidated.
The launcher never discovers or relocates SDKs, guesses a guest prompt, imports
device implementations for discovery, or starts a new framework. Preview and
loader integrations remain owned by their console consumers.

The [specification](SPEC.md) owns entrypoints, action boundaries and tests.
