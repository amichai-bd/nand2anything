# Destination Linux synthesis preparation

Prepare a self-contained DE10-Lite source snapshot with destination-produced
production boot ROM, exact input hashes, explicit 12.5 MHz constraints, and
reproducible Quartus commands. The firstmate schedules synthesis separately
from source development. Preparation must never launch Quartus, program a
device, or use donor runtime files. Report collection is evidence for review,
not automatic timing approval.
