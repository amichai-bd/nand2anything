# Local nand2doom controls

## Outcome

The owner can play an already running nand2doom image using a small local
Windows window: hold on-screen controls or keyboard keys and combine actions.
The VGA display remains the game display; this tool does not stream video.

## Requirements

- Explicit port and Connect; never discover ports, auto-connect or change CPU
  execution state. Verify the N2D1 identity and running state before input.
- Reuse the [UART Client](../n2d-uart/SPEC.md) and one owned transport. Tkinter
  supplies the standard-library GUI; pyserial remains a live-only dependency.
- Expose movement/turn arrows, Fire, Use, Run, Strafe, Enter and Escape, with
  keyboard aliases. Preserve holds, simultaneous actions and mixed mouse/key
  ownership without duplicate auto-repeat or premature release.
- Release held actions on explicit Release All, focus loss, healthy disconnect
  and close; capture mouse release outside the original control.
- Keep the UI responsive and work bounded. Any uncertain transport/device
  failure disables control and closes the handle without retries or speculative
  release. Clearly warn that the game's key state may then be uncertain.
- Help and plan work without Tk, a display or pyserial. No installations,
  network services, keyboard hooks, capture, framebuffer, driver or RTL changes.

## Authority and acceptance

The operator must own the bench before Connect; running-state Ping does not
prove wiring, loaded game identity or bench ownership. Only the assigned physical
operator performs a live trial. Tests use fake byte transports and UI events;
native Windows smoke opens a disconnected window without serial access.
Exact mappings, lifecycle, failure limits and verification are owned by the
[SPEC](SPEC.md). Implementation and tests are project-local.
