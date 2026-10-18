---
name: board-webcam
description: See the FPGA board through the USB board webcam. Capture bounded stills, LED bursts, or short clips of the board's LEDs, 7-segment displays, LCD, and the VGA monitor it drives; verify the camera is released; inspect each image with the image-reading tool; and report it as physical evidence.
---

# Board webcam

Agents on this machine can see the FPGA board. A USB webcam named
`DV20 USB` is aimed at the bench board, currently a Terasic DE2-115. It shows
the red and green LEDs, the 7-segment displays, the LCD, and the VGA monitor
the board drives. Use it whenever physical behavior is the question, for
example "did the image come up", "what do the LEDs show", or "what is on the
VGA screen".

The host has three channels to the board: JTAG (USB-Blaster), this webcam,
and a 3.3 V UART. The UART is an FTDI TTL-232R-3V3 cable on the DE2-115 JP5
GPIO header, opened on the host as
`/dev/serial/by-id/usb-FTDI_TTL232R-3V3_FTATQ14W-if00-port0` (the user needs
`uucp` group membership):

| Cable wire | JP5 pin | FPGA signal |
| --- | --- | --- |
| Black, GND | 12 | GND |
| Orange, cable TXD (host to FPGA) | 1, `GPIO[0]` | FPGA RX |
| Yellow, cable RXD (FPGA to host) | 2, `GPIO[1]` | FPGA TX |

The JP5 I/O voltage jumper must select 3.3 V. Take the FPGA pin locations
from the DE2-115 pin table, not from this page. The on-board RS-232 DB9
connector is not wired to the host. Use the webcam for visible behavior (LED
and 7-segment patterns, LCD text, VGA content) and the UART for text or
program transfer.

This skill only observes the board. Programming the board and any other board
action still require the authorization and checks in
[fpga-de10-lite](../fpga-de10-lite/SKILL.md) and the
[FPGA BKM](../../../wiki/bkm/bkm_fpga.md).

## Camera rules

- **Use only the board camera.** Resolve it by name (`DV20 USB`), never by a
  fixed `/dev/videoN`, because node numbers change across replugs. The machine
  also has a room camera (`USB Camera`) that faces people, not the board.
  Never open it.
- **Bound every capture and release the camera.** Run each capture under
  `timeout`. Afterwards, confirm no process still holds the device. If a capture
  you started is still running, stop that process (your own PID only).
- **Bench streaming.** The helper and bench share the per-device advisory lock.
  While bench owns the camera, retrieve its current frame with the owner-only
  local socket: `curl --unix-socket ~/.config/nand2anything/bench/bench.sock
  http://localhost/api/boards/de2-115/camera/snapshot --fail --output
  workdir/board-webcam/bench.jpg`. Create the output directory first. HTTP 409
  means no active frame; do not bypass ownership. Inspect and hash the returned
  JPEG as below. This does not start a stream or open the device.
- **Never take the camera from someone else.** If another process holds the
  device before you capture, report the PID and stop. Do not kill it, because
  it may be another crewmate's capture or the owner's viewer.
- Serialize board-camera use the same way as board access. Take one bounded
  capture at a time and never leave a viewer or stream open.

## Capture with the helper

[`board_cam.py`](board_cam.py) finds the camera by name in V4L2 sysfs. It
refuses to start when the device is busy, runs ffmpeg under `timeout`, checks
that the device is released afterwards, and prints the path, SHA-256, device,
and UTC time of each image. ffmpeg can exit 0 without writing a frame, so the
helper captures into a fresh staging directory, removes any previous file at
the requested path, and publishes a frame only when it is a complete new JPEG.
An older image can never be reported as a new capture. Run it from the issue worktree root. Output goes
to `workdir/board-webcam/` unless `--out` names another path.

```text
python3 .agents/skills/board-webcam/board_cam.py find      # -> /dev/videoN
python3 .agents/skills/board-webcam/board_cam.py holders   # "released" or PIDs
python3 .agents/skills/board-webcam/board_cam.py still     # one 1280x720 still
python3 .agents/skills/board-webcam/board_cam.py still --frames 8 --out workdir/board-webcam/leds.jpg
python3 .agents/skills/board-webcam/board_cam.py still --dry-run
```

`still` discards 10 warm-up frames by default (`--warmup`) so auto-exposure
can settle. `--frames N` keeps N consecutive frames at about 30 fps
(`leds_001.jpg` ...), which catches blinking LEDs or cycling 7-segment digits
that a single still can miss. `--size 640x480` and `--timeout` are also
available.

| Exit | Meaning | Report |
| --- | --- | --- |
| 0 | Image(s) written and camera released | Path, SHA-256, what the image shows |
| 1 | ffmpeg error, timeout, missing or incomplete new frame, or device still held afterwards | The error text; never claim an observation |
| 2 | Board camera absent | "Board camera `DV20 USB` not connected"; include `v4l2-ctl --list-devices` |
| 3 | More than one camera matches the name | The matching nodes; ask the firstmate which camera is the board camera |
| 4 | Device busy before capture | The holding PID(s); do not kill them, then retry later or escalate |

## Manual equivalent

Without the helper, use the same procedure:

```text
DEV=$(v4l2-ctl --list-devices | awk '/DV20 USB/{getline; print $1; exit}')
test -n "$DEV" || echo "board camera absent"
fuser "$DEV"          # must print nothing; otherwise report the holder
mkdir -p workdir/board-webcam
STAGE=$(mktemp -d workdir/board-webcam/.stage-XXXX)   # fresh: no stale image can pass
timeout --kill-after=2 20 ffmpeg -hide_banner -loglevel error -y -f v4l2 \
  -input_format mjpeg -video_size 1280x720 -i "$DEV" \
  -vf 'select=gte(n\,10)' -fps_mode passthrough -frames:v 1 "$STAGE/board.jpg" \
  && test -s "$STAGE/board.jpg" && ffprobe -v error "$STAGE/board.jpg" \
  && mv "$STAGE/board.jpg" workdir/board-webcam/board.jpg \
  && sha256sum workdir/board-webcam/board.jpg
rm -rf "$STAGE"
fuser "$DEV"; pgrep -a ffmpeg   # both must print nothing: camera released
```

Report a capture only when the `mv` ran. A missing, empty, or undecodable
staged file means no new image, even if ffmpeg exited 0.

For a short clip, use the same lookup, staging, and checks with a bounded
duration: `timeout --kill-after=2 15 ffmpeg ... -i "$DEV" -t 5 -c copy "$STAGE/clip.mkv"`.
Then extract frames to view with
`ffmpeg -loglevel error -i "$STAGE/clip.mkv" -vf fps=2 "$STAGE/clip_%03d.jpg"`,
and move them out of `$STAGE` before removing it.

## Look at the image

Open every capture with the image-reading tool (for example Claude Code's
`Read` on the `.jpg`). Command success is not an observation. Describe only
what is visible:

- the board model, identified from the image, because the bench board can
  change (the DE2-115 shows "DE2-115" and Terasic markings, 18 red LEDs,
  9 green LEDs, eight 7-segment digits, and a 16x2 LCD);
- the red and green LED pattern, the 7-segment digits, and the LCD text;
- the VGA monitor content (image, text, colors), or that it is dark or shows
  "no signal".

If the image is too dark, washed out, blurred, or does not frame the board,
say so. Retry once with a larger `--warmup` (for example 30). If that still
fails, report that the view is unusable instead of guessing. Do not move or
adjust the camera, the board, or the monitor. That is a physical action for
the owner.

## Evidence rules

A webcam observation is **physical evidence** of what the programmed board is
doing at that moment. It is separate from simulation and synthesis evidence
and does not replace either. Record the following with each observation:

- the image's SHA-256 and UTC capture time (the helper prints both);
- the programmed image (`.sof` path and SHA-256) and when it was programmed,
  or "unknown / factory demo" when this session did not program the board;
- what the image shows, in words.

Keep captures under the worktree `workdir/`. Do not commit them unless an
owning specification explicitly permits that file (see the
[DevOps BKM](../../../wiki/bkm/bkm_devops.md)). Describe the image in the PR
instead. Captures can show the room around the bench, so capture only the
board camera and only for the task at hand.

## Test the helper

```text
python3 -m unittest discover -s .agents/skills/board-webcam
python3 .agents/skills/board-webcam/board_cam.py --help
```
