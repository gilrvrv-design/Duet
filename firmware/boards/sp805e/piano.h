// The piano under the SP805E's strip until a person sets it up on the board's page: the
// bench piano's, as KeyGlow has it: 60 LEDs at 60 a metre, the first at C2's left edge,
// brightness 50. The native device built as the piano's board has it too, and the Hub's
// description of the board (PIANO_STRIP in src/duet/protocol.py) is checked against it.
#pragma once

#define DUET_PIANO {21, 108, 36, 0, 60, 60, false, 50}
