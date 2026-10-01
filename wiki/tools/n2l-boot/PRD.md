# DE10-Lite boot artifact tool

Produce destination loader ROM and the matching 12.5 MHz board device tree from
explicit repository source. Plans do not write files or open hardware. Build
outputs, tool versions and input/output hashes are recoverable below workdir.
This tool neither builds a donor artifact nor programs a device. Kernel and
OpenSBI recipes are owned by the Linux software tool; physical delivery is a
separate gate.
