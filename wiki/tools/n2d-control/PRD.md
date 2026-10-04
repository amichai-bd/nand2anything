# Local nand2doom controls

## Outcome

The owner can play an already running nand2doom image in real time: held host
keys reach Doom as make on key down and break on key up, combined actions work,
and nothing stays held after the window or terminal loses focus or closes. The
VGA display remains the game display; this tool does not stream video.

## Requirements

- Explicit link and Connect: never discover ports or cables. The window starts
  disconnected unless the invocation says `--connect`; the terminal controls
  connect because their invocation names the link. Over UART, verify the N2D1
  identity and running state before input.
- Two transports, one input contract: UART `CMD_INPUT` through the
  [UART Client](../n2d-uart/SPEC.md) at the image's link rate (`--baud
  de2_115` for 3 Mbaud), or the USB-Blaster
  [JTAG keyboard](../jtag/SPEC.md). One owned transport per session.
- Expose movement/turn arrows, Fire, Use, Run, Strafe, Enter, Escape, Y/N and
  weapons 1-7, with keyboard aliases. Preserve holds, simultaneous actions and
  mixed mouse/key ownership without duplicate auto-repeat or premature release.
- Release held actions on explicit Release All, focus loss, healthy disconnect,
  close and interrupt; capture mouse release outside the original control.
- Keep the UI responsive and work bounded. Any uncertain transport/device
  failure disables control and closes the handle without retries or speculative
  release. Clearly warn that the game's key state may then be uncertain.
- Tkinter supplies the window. Where Tk is missing, terminal controls are the
  fallback: real press/release in terminals with the kitty keyboard protocol,
  otherwise documented tap emulation.
- Help and plan work without Tk, a display, pyserial or Quartus. No
  installations, network services, global keyboard hooks, capture,
  framebuffer, driver or RTL changes.

## Authority and acceptance

The operator must own the bench before Connect; running-state Ping does not
prove wiring, loaded game identity or bench ownership. Only the assigned physical
operator performs a live trial. Tests use fake byte transports, the common JTAG
wire peer, fake terminals and UI events; Tk smoke opens a disconnected window
without device access. Exact mappings, lifecycle, failure limits and
verification are owned by the [SPEC](SPEC.md). The
[play command](../n2d-play/SPEC.md) launches these controls after loading.
