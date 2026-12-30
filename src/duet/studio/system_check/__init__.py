"""The system check: the deployed system, end to end, on the server's own rig (the System
check page, ``/v1/system-check``; ``tests/test_system_check.py`` runs the same scenarios
in CI, against a local Hub and rig).

Each scenario is a practice, started as the play page starts one (``Practices.start``
with the server's rig): the stored example song is checked and repaired for the rig,
planned, and conducted over the device protocol to the firmware's C++ core on simulated
hardware, which reports what its hardware does. Where the pianist is listened to, a
scripted pianist presses the keys through the page's input (``BROWSER``): each key
reaches the conductor as the page's WebSocket hands it over. Then what the hardware did
is compared with what the Hub planned and sent, in the firmware lab's terms
(``rig_sim.firmware.check``).

As a scenario goes, what each of the system's components (``studio.architecture``) is
doing is told as a progress stage, and each check, once in, settles the component it
tests (``CHECKED``): the page draws the system with them.

A rig takes one Hub at a time, so the scenarios run one after another; a practice someone
else is playing is never interrupted: the check says the rig is busy, and stops there.

``running`` plays the scenarios (``scenarios``) as runs (``run``), its ``pianist`` at the
keys; ``hardware`` checks what the rig did, and ``components`` tells what each part of the
system is doing.
"""
