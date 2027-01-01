# Rig build and setup guide

How to wire, flash, test, calibrate and run the Duet rig. For what the firmware and the
Hub say to each other, see the [device protocol](device-protocol.md); for how the
software fits together, see the [architecture](architecture.md).

> **Status:** the system works end to end on the
> [bench build](#the-bench-build-one-board-for-the-bottles-and-the-pianos-lights) and the
> [piano's board](#the-pianos-controller-an-sp805e). Its timing and hearing accuracy are not
> measured yet. The wiring checks below are on paper: measure before connecting.

## What you are building

![Rig front view](images/rig-layout.svg)

Eight tuned glass bottles hang by their necks from the gantry. A carriage runs on two
steel rods underneath, driven by a stepper motor and a timing belt. A solenoid on the
carriage fires a striker rod up into the bottle above it. An inductive sensor at the
motor end tells the firmware where zero is. One ESP32 runs the carriage, the striker and
the LED strip over the piano.

The bottle positions in the picture come from `src/duet/instruments/profiles/bottles-v1.yaml`
(placeholders until calibrated). Regenerate the picture with
`python tools/make_doc_images.py` after you change the profile.

### Parts

Parts in bold are the Adafruit parts bought for this build. Part numbers in the other
rows are suggestions; equivalents work.

| Part | Used for | Notes |
|---|---|---|
| ESP32 DevKit (ESP32-WROOM-32) | the rig's controller | runs `firmware/` |
| NEMA 17 stepper + GT2 belt + 20T pulley + idler | carriage drive | 1/16 microstepping gives 80 steps per mm (200 × 16 steps per 40 mm) |
| **Adafruit TMC2209 Stepper Motor Driver Breakout (#6121)** | drives the motor | VDD from **3.3 V**; **MS1 and MS2 tied to 3.3 V** for 1/16; motor 5–29 V; current set by the onboard knob (up to 2 A) |
| 2 ground steel rods + linear bearings | carriage guides | |
| JF-1039B push-pull solenoid, 12 V | striker | on the carriage, rod pointing up; about 0.4 A (seller data, no datasheet found) |
| **Adafruit MOSFET Driver (#5648)** | switches the solenoid | AO3406 MOSFET, 1N4007 flyback diode and an input pull-down built in; 1.5 A continuous |
| 5 V relay module (Songle SRD-05VDC-SL-C) | switches the solenoid on the bench, until the MOSFET Driver is fitted | see [the relay on the bench](#the-relay-on-the-bench); too slow and short-lived for regular playing |
| **STEMMA JST PH 3-pin to female socket cable (#3894)** | MOSFET driver to ESP32 and 12 V | V+, GND, In |
| LJ12A3-4-Z/BX inductive sensor (NPN, normally open, 6–36 V) + 4.7 kΩ, 27 kΩ, 10 kΩ | home position | pull-up to 12 V and a divider into GPIO 33; see below. The bench has a 5 V sensor wired straight in: see [the home sensor on the bench](#the-home-sensor-on-the-bench) |
| Emergency stop button (normally open) | stops everything | between GPIO 23 and GND; no resistor (internal pull-up) |
| Play button (normally open, any momentary push button) | plays a stored plan without a PC | between GPIO 32 and GND; no resistor (internal pull-up) |
| **Adafruit MIDI FeatherWing Kit (#4740)** — optional | MIDI out to a digital piano or synth: a bot can play it | DIN-5 jacks and a 3 V-safe circuit; its TX pad from GPIO 17, 3V and GND (Adafruit's guide: 3.3 V logic, 31250 baud) |
| WS2812B strip, 144 LEDs/m, 1.22 m (176 LEDs) | lights over the keys | |
| 74AHCT125 quad buffer + 330 Ω | LED data, 3.3 V to 5 V | one channel used; the other three tied off |
| 1000 µF capacitor | across 5 V at the strip | |
| **Adafruit 12 V 1 A regulated adapter (#798)** | motor and solenoid | probably enough; see [power budget](#power-budget). Add an inline fuse |
| 5 V supply, 3 A or more (4 A for margin) | LED strip, level shifter | the count-in lights all 176 LEDs, about 1.5 A at 5 V even at the firmware's brightness. Feed the strip from this supply, never through the ESP32. On the bench build a 12 V → 5 V converter of 3 A or more does this, and the 12 V adapter then needs about 3 A for the motor, the solenoid and the strip together: the 1 A adapter is not enough |

Also bought, for prototyping: breadboard, jumper wires, a micro-B USB cable (for
the ESP32 board, if it has micro-B), 220 Ω resistors, 3 mm LEDs, heat shrink, 4-wire
ribbon cable (motor wires) and a 6-pin JST PH cable pair.

## Wiring

![Rig wiring](images/wiring.svg)

| ESP32 pin | Goes to | Direction | Notes |
|---|---|---|---|
| GPIO 25 | TMC2209 STEP | out | step pulses from FastAccelStepper |
| GPIO 27 | TMC2209 DIR | out | if the carriage homes the wrong way, swap one motor coil pair |
| GPIO 26 | MOSFET Driver **In** (STEMMA cable), or the bench relay's signal | out | high = solenoid on; the MOSFET Driver's pull-down keeps it off during boot |
| GPIO 33 | home sensor, through the divider (on the bench, straight in) | in | active low (`HOME_ACTIVE_LOW = true`); internal pull-up on |
| GPIO 23 | emergency stop button, other side to GND | in | active low; internal pull-up |
| GPIO 32 | play button, other side to GND | in | active low; internal pull-up; plays the next plan in the setlist, or stops it; held at power-on, it removes a forgotten PIN (docs/device-api.md) |
| GPIO 17 | MIDI FeatherWing **TX** pad (optional) | out | MIDI out at 31250 baud (UART2); free on a WROOM-32 DevKitC |
| GPIO 13 | 74AHCT125 1A → 1Y → 330 Ω → strip DIN | out | |
| 3V3 | TMC2209 VDD, MS1, MS2 | — | |
| GND | TMC2209 EN, and every ground | — | EN is active low ("pull high to disable"): tied to GND, the driver is always enabled, and the firmware drives no enable pin on this board. Grounds: 12 V, 5 V, ESP32, TMC2209, MOSFET Driver, sensor, strip |

> **GPIO 34–39 are input-only and have no internal pull-up resistor** (ESP32 datasheet): a
> button on one of them needs an external pull-up, or it floats. The firmware uses none of
> them, which leaves GPIO 34 and 35 to the bench's joystick
> ([bench-wiring.html](bench-wiring.html)).

Change pins in `firmware/boards/esp32-classic/board.h` (or your board's folder) if your wiring differs.

### The bench build: one board for the bottles and the piano's lights

![The xylophone rig on one ESP32](images/wiring-bench.svg)

The bench as wired, wire by wire, with numbered photos of the relay and the stepper
driver: [bench-wiring.html](bench-wiring.html).

The rig on the bench: the ESP32 on a terminal-block shield (powered over USB), a stepper
driver board and the NEMA 17, the home sensor, a relay module and the solenoid, and the
piano's LED strip, on GPIO 13 through the 74AHCT125 level shifter. One 12 V adapter feeds
the breadboard's 12 V rail (its left rail). Its right rail is 5 V from the ESP32's 5V pin,
which is USB power: it feeds the relay module and the home sensor. The strip and its
shifter need their own 5 V supply (a 12 V → 5 V converter, see the [parts](#parts)), never
the ESP32's pin; they are not in the bench photos of 6 December 2026. How the grounds meet
is under "Grounds" below. The buttons and MIDI out are not wired yet.

The bench's stepper driver is a carrier board with a plug-in DRV8825 module, not the
TMC2209 breakout in the parts list. Its 3×3 header (rows S, V, G) is wired to the firmware's
pins (`firmware/boards/esp32-classic/board.h`); each wire changes colour at the breadboard:

| Driver pin | Wire at the driver | Wire at the ESP32 | ESP32 pin |
|---|---|---|---|
| STEP (S row) | black | grey | GPIO 25 |
| DIR (S row) | teal | orange | GPIO 27 |
| EN (S row) | blue | yellow, through the GND rail | GND (always enabled) |
| V | orange | red | 3V3 |
| G | purple | yellow, through the GND rail | GND |

The board's VIN and GND screw terminals take the 12 V rail, and the motor socket
(2B 2A 1A 1B) takes the NEMA 17's blue, red, green and black wires.

**Microstepping.** The bench runs **full steps**: MS1, MS2 and MS3 are all off, which on a
DRV8825 is 200 steps per turn, 5 per mm. The Hub and the plans still count the carriage in
1/16 steps, 80 per mm; the bench firmware (`esp32-bench`) converts each move to the nearest
full step, at most 0.1 mm from the count. 1/16 steps (MS3 on, MS1 and MS2 off) run smoother
and quieter. If the switches are changed, change `-DDUET_DRIVER_MICROSTEPS=1` in
`firmware/platformio.ini` to the new setting (2, 4, 8 or 16) and flash again; with the wrong
value every move is too long or too short by that factor.

**Grounds.** The 12 V ground and the ESP32's ground meet through the stepper driver board:
the G pin of its header (to the ESP32's GND rail) and the GND screw terminal (to the 12 V
rail) are one net on the board, and no wire joins the two rails directly. The relay's
contact side needs no shared ground: its contacts are separate from its coil.

#### The relay on the bench

On the bench a 5 V relay module (Songle SRD-05VDC-SL-C) switches the solenoid, in place of
the MOSFET Driver. The colours are the bench's jumper wires.

```mermaid
flowchart LR
    esp5["ESP32 5V"] -->|"orange"| rp["breadboard right rail +"] -->|"teal"| plus["relay +"]
    espg["ESP32 GND"] -->|"yellow"| rm["breadboard right rail −"] -->|"yellow"| minus["relay −"]
    esps["ESP32 GPIO 26"] -->|"blue"| row["breadboard row 10"] -->|"purple"| sig["relay S"]
    v12["12 V + (left rail)"] -->|"teal"| com["relay COM"]
    no["relay NO"] -->|"black"| sol["solenoid"]
    sol -->|"blue, through a lever connector"| g12["12 V − (left rail)"]
```

![The relay module on the bench, its six connections numbered](images/relay-bench.jpg)

| No. | Relay pin | Wire | Goes to |
|---|---|---|---|
| 1 | − | yellow | right rail −, ESP32 GND |
| 2 | + | teal | right rail +, ESP32 5V |
| 3 | S (signal) | purple | row 10, then blue to GPIO 26 |
| 4 | NO | black | solenoid |
| 5 | COM | teal | left rail +, 12 V |
| 6 | NC | none | not used |

The firmware pulses GPIO 26 high for each strike. **Not checked on the rig yet:** that this
module switches on a high signal. If the solenoid is on at rest and drops out for each
strike, the module is active low.

The relay is for first tests. It takes up to 10 ms to close and 5 ms to open, against a
strike pulse of 15–30 ms, and its contacts are rated for about 100,000 operations. For
playing songs, fit the MOSFET Driver from the parts list: its **In** takes the same
GPIO 26.

**One board, not two.** With one board, every way of playing works, the Hub's or none: the
play button, stored songs and songs the rig plans itself light the piano too. Two boards
work only with the Hub, which keeps each in time (see the next section). One board needs
the piano next to the xylophone: keep the strip's data wire to 1–2 m.

**Power for the strip:** see the 5 V supply in the [parts](#parts).

#### The home sensor on the bench

The bench's sensor is a three-wire inductive sensor at the motor end of the rail. Its
label appears to give a 5 V DC supply, so it is on the 5 V rail, not on 12 V. Its cable
ends in three lever connectors, and no divider is fitted:

| Sensor wire | Jumper | Goes to |
|---|---|---|
| brown (+) | red | right rail +, the ESP32's 5V pin |
| blue (−) | blue | right rail −, the ESP32's GND |
| black (signal) | black to a breadboard row, then white | GPIO 33 |

The firmware turns on GPIO 33's internal pull-up (`HOME_INTERNAL_PULLUP` in the board's
`board.h`): an NPN sensor only pulls its output low, so without a pull-up the pin floats.

**Measured on the bench:** the signal reads low when the sensor sees the carriage, and
2.5 to 4 V at GPIO 33 with nothing near it. The top of that range is above the 3.6 V the
pin is rated for: this sensor pulls its output up toward its own 5 V supply. A divider
keeps the pin within its rating (for a 5 V output, 10 kΩ from the signal to GPIO 33 and
20 kΩ from GPIO 33 to GND
gives 3.3 V). A 6–36 V sensor on the 12 V rail takes the divider in the
[parts](#parts): 4.7 kΩ to 12 V, then 27 kΩ and 10 kΩ to GPIO 33.

Flash the bench build: the bench has no emergency stop button, and this build claims
none (the rig's page then offers its own stop button instead) and uses full steps.
It also reads the distance sensor on the carriage (a VL53L1X looking up, SDA on GPIO 16,
SCL on GPIO 17): a strike where the sensor sees no bottle is refused (`OFF_BOTTLE`).

```bash
pio run -d firmware -e esp32-bench -t upload
```

While the strip is unplugged nothing needs changing: the firmware sends the pianist's
lights to GPIO 13, where they go nowhere until the strip is back.

### The xylophone demo

A second firmware for the bench plays the xylophone alone, with no Wi-Fi, no Hub and no
piano: it homes the carriage and plays a short sequence built into it. It drives the
carriage through the same code as the bench build, so it is also the first check of that
code on the real hardware.

```bash
pio run -d firmware -e xylophone-demo -t upload
```

The play button on GPIO 32 (on the bench, the joystick's button) starts and stops it, as
does `p` in the Serial Monitor at 115200 baud; `h` homes only. Each note and each fault is
printed there. The bar positions, the song, the tempo and the speed are in
`firmware/src/demo_song.h`. The firmware's tests play the same song on a simulated
carriage (`make -C firmware test`).

The same demo for the Arduino IDE, in one file, is
`firmware/tools/xylophone_demo/xylophone_demo.ino` (library: Adafruit VL53L1X). It steps
the motor itself, at the timing that runs on the bench, instead of going through the
firmware's carriage code. The joystick's button plays and stops a song of random bottles;
while no song plays, the stick moves the carriage (left and right) and strikes (up and
down), with no limit but the home sensor.

That sketch does not trust the step count alone. A distance sensor on the carriage (a
VL53L1X, looking at the bottles) shows where each bottle begins and ends: every play
homes, runs the whole rail, and sends its strikes to the middle of each bottle found.
On the way to every note the sketch counts the bottles the carriage goes under, and
before the strike it must be under a bottle with the count as expected. If not, the
carriage homes again and returns to the note.

The numbers that demo needs (which way is away from home, where each bar is, how long
the rail is) are measured with `firmware/tools/calibrate/calibrate.ino`: the stick moves
the carriage, the joystick's button homes it, and the position in steps from the sensor is
printed at the sensor and at each strike.

### Optional: a second board for the piano's lights

Only if the piano is too far from the xylophone for the strip's data wire. The lights then
work only while the Hub is playing: a song played from the rig's memory, with no server,
plays the bottles alone, because the two boards have nothing to keep them in time.

![The piano's light board](images/wiring-piano.svg)

The LED strip over the piano can have a board of its own: an ESP32 plugged into the
computer running the Hub over USB, while the xylophone's board plays the bottles. Flash it
with the same firmware under its own name (`duet-lights-1`, so the two boards do not
clash on the network):

```bash
pio run -d firmware -e esp32-lights -t upload
```

Then the Hub sends the bots' notes to the rig and the pianist's lights to the piano's
board (`ls /dev/cu.usb*` on a Mac, `ls /dev/ttyUSB* /dev/ttyACM*` on Linux, finds the port):

```bash
duet play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765 --lights serial:///dev/cu.usbserial-0001
```

The light board is never homed, so its unwired motor pins stay idle. Two changes from the
sketch, both in the diagram: feed the strip's 5 V from the supply, not through the ESP32
([parts](#parts)), with the ESP32 on USB alone; and put the 74AHCT125 level shifter on
the data line.

### The piano's controller: an SP805E

The piano's board can instead be a BTF-LIGHTING SP805E, an ESP32 controller with the LED
strip and a microphone built in, which hears the pianist. It has no carriage: the
xylophone keeps its own board. Its pins, as printed on the board:

| Pin | Use |
|---|---|
| IO16 (DATA1) | the LED strip over the keys |
| IO36 (MIC) | the microphone (analog, 22050 samples a second) |
| IO0 (KEY) | the play button; held at power-on, it starts the download mode instead |
| IO2 (DATA2) | MIDI out |

The strip takes its 5 V from the board's power input, not from the USB port: on USB
alone the board runs and answers, but the strip stays dark (seen on the bench).

Its strip is set up on its page (**Piano and lights**): the piano's keys and how wide its
white keys are (a full-size piano's are 23.5 mm; for a smaller keyboard, an octave, C to C,
measured and divided by 7), the key the strip starts at, its LEDs and LEDs a metre,
direction and brightness. It starts as the
bench strip KeyGlow drives: 60 LEDs at 60 a metre, the first over C2. **Calibrate**
lights every C, middle C white; ◀ ▶ move the strip one LED until each C sits over its
key; then **Save the piano** ([the piano and its lights](device-api.md#the-piano-and-its-lights)).

```bash
pio run -d firmware -e piano-sp805e -t upload
```

It joins the network as `duet-piano-1`. The Hub lights the keys and listens through it,
and tells it when each bottle sounds, so the bottles are not taken for the pianist:

```bash
duet play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765 --lights ws://duet-piano-1.local:8765 --wait --mic
```

On the website: link both boards to it, and press **Open the Play page** on each board's own
page, once, in the same browser. From then on, opened from either, the Play page plays on both. Each has a light, in the status bar and on
its button under **Who plays**: green while it answers, grey when it is off (a board not dialed in to a website: as it was
when the page opened).

Where the notes are named in its sound, on the board or on the Hub, is the `DUET_HEARING`
setting ([configuration](configuration.md#where-the-pianist-is-heard)).

A MIDI keyboard (a 25-key Akai mini, say) is heard exactly, where the microphone misses
notes from a small speaker: plugged into the computer by USB, the Play page hears it
through the browser (Web MIDI: Chrome or Edge, not Safari) and offers it by name under
**Real** (**Who plays**, **Piano**), beside the board's microphone. The board still lights
the keys; the notes go to the site as the page's keys (input `Browser`). Tested with a stand-in for Web MIDI, not
yet with a keyboard.

### Teach it the piano

A small keyboard's speaker can make a key sound thin, so that it is missed or taken for
another. The site can learn each key's sound from one press of it
([how, and where it is used](internals.md#hearing-the-pianist)).

1. Set up **Piano and lights** (above), and link the board to the website
   ([dialing a server](device-api.md#dialing-a-server)).
2. On the rig's own page, press **Open the Play page**; there, under **Who plays**, open
   **Test the microphone**.
3. Choose **Standard: this piano's profile**, press **Learn this keyboard**, and play each
   key once, alone, as it lights. **Skip** passes over a key; **Stop learning** keeps the
   keys learned so far.
4. Press **Start listening** and play a few keys to try it.
5. Press **Save for the Play page**: practices then use this way (kept in that browser).

A key "not heard" is left as it was: learn again to retry. What is learned is kept for that
rig; **Forget** clears it, for when the board moves to another piano.

### Why each connection is the way it is

These come from the datasheets and Adafruit's guides (see
[Checked against datasheets](#checked-against-datasheets)).

```mermaid
flowchart LR
    esp["ESP32 output<br/>high ≥ 2.64 V"]
    esp -->|"VDD 3.3 V: inputs accept 3.3 V logic ✓"| tmc["TMC2209 breakout<br/>STEP · DIR"]
    esp -->|"needs ≥ 2.5 V ✓"| mos["MOSFET Driver In<br/>AO3406 + 1N4007"]
    esp -->|"needs ≥ 0.7 × 5 V = 3.5 V ✗"| ws["WS2812B DIN"]
    esp -->|"needs ≥ 2 V ✓"| ahct["74AHCT125<br/>outputs 5 V"]
    ahct -->|"5 V ✓"| ws
```

- **TMC2209 logic at 3.3 V.** Adafruit: give VDD "the same power as the logic level of
  your microcontroller … from 3.3V to 5V". For the ESP32 that is 3.3 V.
- **TMC2209 MS1 and MS2 tied high.** The breakout defaults to **1/8** microstepping with
  both pins open; "if you wanted to use 1/16 microstep mode, you would tie both MS1 and
  MS2 high". The firmware's 80 steps per mm assumes 1/16. With them open, every move goes
  **twice** too far.
- **TMC2209 EN is active low.** "Pull this pin high to disable the output to the motors."
  It is tied to GND, so the driver is always enabled and holds the carriage at rest.
- **TMC2209 current.** Turn the onboard knob to set the motor current (up to 2 A, fully
  clockwise). Start low; more current means more heat and more draw from the 12 V adapter.
- **MOSFET Driver from GPIO 26 directly.** Its input takes "between 2.5V and 20V", and the
  ESP32 gives at least 2.64 V. The board's own schematic has a pull-down on the input
  (so the solenoid stays off while the ESP32 boots) and a flyback diode across the output.
  Wire the solenoid to the output's **+** and **−** terminals; **−** is switched to ground
  when In is high.
- **74AHCT125 tidy-up.** Only channel 1 is used (LED data). Its output enable 1OE is
  active low: tie it to GND. Unused inputs must not float: tie 2A, 3A and 4A to GND, and
  2OE, 3OE and 4OE to 5 V.
- **Home sensor through a divider.** The sensor's sheet gives only "NPN, sink, 6–36 V",
  not its output circuit, and some modules have an internal pull-up to their own supply.
  So the output is pulled up to 12 V (4.7 kΩ) and divided down (27 kΩ / 10 kΩ). The sheet
  gives no output-low voltage either, which is why the triggered case is a condition:

  | Sensor state | GPIO 33 voltage | ESP32 needs |
  |---|---|---|
  | idle, 11.4 V supply, no internal pull-up | 11.4 × (37 / 41.7) × (10 / 37) = **2.73 V** | high ≥ 2.475 V |
  | idle, 12.6 V supply, strong internal pull-up | 12.6 × (10 / 37) = **3.40 V** | at most 3.6 V |
  | triggered (output sinking) | V_low × 10 / 37: **under 0.825 V while the sensor's low output is under 3 V** | low ≤ 0.825 V |

  **Measure before connecting:** power the sensor, hold steel near it and away from it,
  and check GPIO 33's side of the divider reads in those ranges before you plug it in.

### Power budget

The 12 V 1 A adapter feeds the motor (through the TMC2209) and the solenoid.

- **Solenoid:** about 0.4 A (seller data), but only for each 15–30 ms strike, and the
  firmware keeps it on under 20% of any 10 s.
- **Motor:** depends on your motor and the current knob. A chopper driver draws less from
  the supply than the coil current, but how much less is not in any datasheet here.

So 1 A is probably enough with a moderate current setting. Check it: set the knob low,
run a dense piece (`duet play … --device …`), and watch for the ESP32 resetting or the
motor losing steps (`NOT_ARRIVED`). If either happens, lower the motor current or use a
bigger 12 V supply. The LED strip is on its own 5 V supply.

### Before you power it on

```mermaid
flowchart TD
    a["All grounds joined?"] -->|"yes"| b["Solenoid on the MOSFET Driver's<br/>+ and − terminals?"]
    b -->|"yes"| c["Emergency stop button<br/>between GPIO 23 and GND?"]
    c -->|"yes"| c2["Sensor divider measured:<br/>GPIO 33 side 2.7–3.4 V idle?"]
    c2 -->|"yes"| c3["TMC2209 VDD, MS1 and MS2<br/>on 3.3 V?"]
    c3 -->|"yes"| d["LED strip powered from the 5 V supply,<br/>not the ESP32?"]
    d -->|"yes"| e["TMC2209 current knob turned low?<br/>Motor coils paired correctly?"]
    e -->|"yes"| f["Carriage moves freely by hand<br/>end to end?"]
    f -->|"yes"| go["Power on"]
    a -->|"no"| fix["Fix it first"]
    b -->|"no"| fix
    c -->|"no"| fix
    c2 -->|"no"| fix
    c3 -->|"no"| fix
    d -->|"no"| fix
    e -->|"no"| fix
    f -->|"no"| fix
```

### Built from discrete parts instead

The design was first checked with discrete parts, and those notes still hold:
an **A4988** in place of the TMC2209 needs its VDD from 3.3 V (inputs need 0.7 × VDD),
MS1, MS2 and MS3 tied to 3.3 V (they have pull-downs, and full steps go 16 times too
far) and SLEEP and RESET tied to 3.3 V
([datasheet](https://www.allegromicro.com/-/media/files/datasheets/a4988-datasheet.pdf):
all MSx high = 1/16, ENABLE active low, VDD 3–5.5 V, VBB 8–35 V, STEP ≥ 1 µs,
I = VREF / (8 × Rs)). An **IRLZ44N** in place of the MOSFET Driver has its on-resistance
specified only at VGS 10, 5 and 4 V
([datasheet](https://www.infineon.com/dgdl/irlz44npbf.pdf?fileId=5546d462533600a40153567217c32725):
threshold 1–2 V, VGS max ±16 V), so drive its gate at 5 V (a spare 74AHCT125 channel,
through 220 Ω), add 10 kΩ gate-to-ground, and put a **1N5819** flyback diode
([datasheet](https://www.onsemi.com/pdf/datasheet/1n5817-d.pdf): 40 V reverse, 1 A
average) across the solenoid, stripe to +12 V.

## The LED strip over the keys

![Which LEDs light for which key](images/led-strip.svg)

- The strip runs along the cabinet edge just above the keys, LED 0 over the left edge of
  the lowest key (A0).
- Each key lights the LEDs over the part of it you can see at the back of the keyboard,
  as KeyGlow does: a white key between its black neighbours, a black key where it really
  sits (black keys split C–E into 5 equal parts and F–B into 7, so they are off-centre),
  with a small dark gap between keys, so no LED lights two keys. So that every key looks
  the same, a white key lights at most 3 of those LEDs and a black key at most 2, the
  middle ones (`white_key_leds`, `black_key_leds` in the piano profile); the highest key
  (C8, or C5 on a 25-key board), with no black key beside it, lights all those over it.
  A sparser strip has fewer over a key: about two LEDs per key at 144 LED/m. The mapping is `led_span()` in `duet.instruments.lights` (and the same in the rig's own
  planner); the picture above is drawn from it. The key sizes are in the piano profile:
  `white_key_mm`, `black_key_mm`, `key_gap_mm`.
- To line the strip up: `duet calibrate-lights --device <link>` lights every C red and
  middle C white. If they sit to the right of the C keys, raise `first_led_mm` in
  `src/duet/instruments/profiles/piano-88.yaml` by that distance in millimetres (how far
  the strip starts past A0's left edge); to the left, lower it. Then run it again.
- Colours (`timelines.py`): bright white on a key when it is to be played (in wait mode
  a key pressed up to a beat early counts, graded early), after a short dark gap if it
  was lit just before, so a key played twice in a row flashes twice; with "Show next
  key", dim azure on the next key until it turns white; blue for the count-in; the whole strip flashing white three times
  once a song has ended (as KeyGlow's does); soft blue over the whole strip for "your turn" in a jam.

## Mechanical setup

```mermaid
flowchart LR
    subgraph motor["Motor end (x = 0)"]
        m["Stepper + pulley"]
        s["Home sensor<br/>1–4 mm from the carriage's<br/>steel target"]
    end
    subgraph rail["Rail"]
        c["Carriage<br/>solenoid + striker rod"]
    end
    subgraph idler["Idler end"]
        i["Idler pulley"]
    end
    m ---|"belt"| c
    c ---|"belt"| i
    s -.->|"sees the carriage<br/>at home"| c
```

- **Homing direction:** on `home`, the carriage drives toward negative steps (the motor
  end) at 4000 steps/s until the sensor triggers. If it runs the other way, swap one
  motor coil pair (or invert DIR).
- **Sensor gap:** the LJ12A3 sees steel at up to about 4 mm. Put a small steel target on
  the carriage. Homing gives up after 20 s with `HOMING_TIMEOUT`.
- **Travel:** the firmware refuses moves outside 0 … 18 288 steps (229 mm), the bench
  rail's length as measured with the calibrate sketch (1143 full steps). On another rail,
  set `travel_steps` in `firmware/lib/duet_core/src/duet_config.hpp` and in the profile.
- **Belt tension:** firm, no slack. A slipping belt shows up as `NOT_ARRIVED` faults or
  strikes that miss the bottle.
- **Bottles:** rubber caps on the necks let the glass ring and stop it swinging. The
  striker should hit the bottom of each bottle squarely when the carriage is at its
  position.

### Building on an ESP32-S3 instead

The same rig runs on an **ESP32-S3-DevKitC-1 N16R8** (16 MB flash, 8 MB PSRAM), which
has room for everything planned (docs/design/esp-first.md). Only the pins change; they
are in `firmware/boards/esp32-s3/board.h`:

| Signal | ESP32 classic | ESP32-S3 | Notes on the S3 |
|---|---|---|---|
| STEP | GPIO 25 | GPIO 4 | |
| DIR | GPIO 27 | GPIO 5 | |
| EN | tied to GND | GPIO 6 | the S3 build drives it: low while moving |
| Solenoid (MOSFET Driver In) | GPIO 26 | GPIO 7 | |
| Home sensor (through the divider) | GPIO 33 | GPIO 15 | the classic build turns on the pin's pull-up; the S3 build relies on the divider |
| Emergency stop | GPIO 23 | GPIO 16 | |
| Play button | GPIO 32 | GPIO 17 | |
| LED strip (through the 74AHCT125) | GPIO 13 | GPIO 18 | |
| MIDI out (FeatherWing TX pad) | GPIO 17 | GPIO 8 | |

Not usable on the N16R8 (Espressif's DevKitC-1 user guide): GPIO 35–37 (taken by the
octal PSRAM), GPIO 38 (the on-board RGB LED), GPIO 19–20 (USB, kept free for a MIDI
keyboard). Strapping pins 0, 3, 45 and 46 are avoided. Logic levels are 3.3 V, as on the
classic board, so the divider, the 74AHCT125 and the MOSFET Driver are unchanged.

## Flashing the firmware

On a Mac, `tools/mac_setup.sh` does all of it: it installs the developer tools,
Homebrew and PlatformIO, gets the code, builds the firmware and, with `upload`, burns it:

```bash
bash tools/mac_setup.sh esp32-bench upload
```

> **A board that ran other sketches first** (from the Arduino IDE) can keep their flash
> storage, and the Duet firmware then restarts over and over (`assert failed:
> lfs_fs_grow_` in the monitor). Burn it with `fresh` in place of `upload`, which erases
> the board first. Erasing also clears what the board kept: its Wi-Fi, PIN, linked
> server and stored songs. With PlatformIO alone: `pio run -e esp32-bench -t erase`, then
> upload.

```mermaid
flowchart TD
    t["make -C firmware test<br/>(native core tests, no board)"] --> p["Install PlatformIO"]
    p --> f["cd firmware &&<br/>pio run -e esp32-classic -t upload<br/>(esp32-bench: no e-stop button yet)"]
    f --> m["pio device monitor"]
    m --> setup["Prints<br/>duet: no Wi-Fi; join #quot;Duet-setup#quot;<br/>and open http://192.168.4.1"]
    setup --> phone["Phone: join the Duet-setup network;<br/>the setup page opens<br/>(or open http://192.168.4.1)"]
    phone --> save["Choose your Wi-Fi, Save;<br/>the rig restarts"]
    save --> ok{"Prints<br/>duet: duet-rig-1 on ws://IP:8765,<br/>the app on http://duet-rig-1.local ?"}
    ok -->|"yes"| next["Bench test over serial"]
    ok -->|"no: Duet-setup is back after 20 s"| wifi["Check the name and password;<br/>the ESP32 needs 2.4 GHz Wi-Fi"]
```

The first time, the rig opens its own Wi-Fi network, `Duet-setup` (the bottle rig: `Duet-setup-bottles`): join it from a phone,
choose your Wi-Fi on the setup page and save ([how Wi-Fi setup works](device-api.md#wi-fi-setup)).
The rig's own page is then at `http://duet-rig-1.local`
([device API](device-api.md)).

Commands, in order:

```bash
make -C firmware test
```

```bash
cd firmware && pio run -e esp32-classic -t upload && pio device monitor
```

Use the environment for your board, say `esp32-bench` until the emergency stop button is
wired ([boards](../firmware/README.md#boards)).

### Update the firmware

A rig on firmware of another protocol than the site's is refused (`device <id> speaks
protocol <n>; this Hub speaks <m>: its firmware is older: update it`); the Play and Microphone pages
then link to these steps on the site's Setup page (`/v1/setup#update-firmware`), which
gives the same commands (`duet.studio.api.routes.setup`).

1. Once, on the computer: `pip install platformio`
2. Get the latest version from GitHub: in the Duet code's folder, run `git pull`
3. Plug the board into the computer by USB.
4. In the Duet code's `firmware` folder (the one that holds `platformio.ini`), run the
   board's command:
   - the bottle rig: `pio run -e esp32-bench -t upload && pio device monitor`
   - the piano rig (SP805E): `pio run -e piano-sp805e -t upload && pio device monitor`
5. A good upload ends with `[SUCCESS]`. The board then restarts on its saved Wi-Fi, and the
   computer shows what it says: `duet: <name> on ws://<IP address>:8765`. Not there after
   half a minute: press the board's reset button.
6. That IP address, after `http://` in a browser on the same Wi-Fi, opens the rig's own
   page. Ctrl+C stops showing what the rig says; the rig keeps running.
7. On Play, opened from the rig's own page, the rig's light is green. With firmware of
   another protocol than the Hub's it stays grey, and a line under it says so.

A bottle rig that stored songs with firmware from before it said which bottles it has cannot
play them any more (`PLAN_CORRUPT`): store them again.

A board that restarts over and over (it ran other sketches before): run its command only up
to `&&`, with `erase` in place of `upload`, then the whole command as it was. Erasing clears
its Wi-Fi: connect it again through `Duet-setup`.

**Example: the piano rig, from a Mac**, with the Duet code in `~/Duet` and the rig on USB.
For the bottle rig, use `-e esp32-bench` instead. Get the latest version:

```bash
cd ~/Duet && git pull
```

Build and upload, then watch it start (it says its IP address, at 115200 baud; Ctrl+C to
leave):

```bash
cd ~/Duet/firmware && pio run -e piano-sp805e -t upload && pio device monitor
```

If the board is not found, name its port. `ls /dev/cu.*` lists them; here it is
`/dev/cu.usbserial-110`:

```bash
cd ~/Duet/firmware && pio run -e piano-sp805e -t upload --upload-port /dev/cu.usbserial-110 && pio device monitor --port /dev/cu.usbserial-110
```

## Bench test over serial

With the monitor open, type one JSON message per line. A command with `"t_us":0` is
already due, so it runs at once. That makes hand testing easy, though it also counts as
"late" in the device's statistics.

Every timed command names its channel (`"ch"`: 0 the carriage, 1 the LED strip); without it the
rig refuses the line (`error: cannot parse`). Each answers `ack ok`: `home` then sends
telemetry (homed, position 0), `ready_at` takes the carriage to G5, `ring_at` rings it,
the first LED frame lights C4, and the last turns the strip off:

```json
{"type":"home","seq":1}
{"type":"ready_at","seq":2,"t_us":0,"pitch":79,"ch":0}
{"type":"ring_at","seq":3,"t_us":0,"pitch":79,"vel":90,"ch":0}
{"type":"led_frame_at","seq":4,"t_us":0,"first":78,"count":2,"rgb":[255,255,255],"ch":1}
{"type":"led_frame_at","seq":5,"t_us":0,"first":0,"count":176,"rgb":[0,0,0],"ch":1}
```

The speeds are the firmware's own: the bench's build (`esp32-bench`) is slow (100 mm/s), for
first tests. Press the emergency-stop
button once to check it: everything should stop and further commands answer
`error: emergency stop` until you power-cycle.

> Watchdog: on serial there is no Hub sending heartbeats. A move that takes longer than
> 1 s after your last message is stopped with `WATCHDOG`. Send short moves, or any line
> (even `{"type":"heartbeat","seq":0}`) while it moves.

## First performance from the Hub

```bash
duet play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765
```

If `.local` names don't resolve on your network, use the IP address the serial monitor
printed. Rehearse without the rig first, on the simulated device:

```bash
duet device-sim --port 8765
```

```bash
duet play examples/rain-on-the-bottles.json --device ws://127.0.0.1:8765
```

```mermaid
sequenceDiagram
    autonumber
    participant Hub
    participant Rig
    Hub->>Rig: connect
    Rig-->>Hub: hello
    Hub->>Rig: 16 clock pings
    Note over Hub: prints "connected to duet-rig-1 (…)"<br/>and "clock offset N us (+/- M us)"
    Hub->>Rig: home
    Rig-->>Hub: telemetry homed
    Hub->>Rig: count-in lights, then each bottle's note, 500 ms ahead
    Note over Hub,Rig: heartbeats every 250 ms, resync every 2 s
    Note over Hub: prints the teacher's summary,<br/>e.g. "played N commands"
```

## Calibration

The profile's numbers are placeholders until you measure your rig. Calibration measures
each bottle's real pitch and how long it rings, for the Hub to listen by, and the delay from
strike to sound, which is the rig's to make up for: it strikes that much early, by its
firmware's own number (`make -C firmware instruments`, then flash).

Write the sweep (every bottle once per second), record the rig with a microphone while it
plays it (`duet play sweep.json --device ws://…`), then measure the recording and use the
result from then on:

```bash
duet sweep sweep.json
```

```bash
duet calibrate sweep.wav --out calibrated.yaml
```

```bash
duet --robot calibrated.yaml play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765
```

### Reading the results

| Result | What it means | What to do |
|---|---|---|
| `bottle N (E5) is +25 cents off: add a little water` | it sounds sharp | add water (lowers a struck bottle's pitch), then sweep again |
| `… -30 cents off: pour out a little water` | it sounds flat | pour a little out, then sweep again |
| `bottle N now sounds G#5, not G5; it was renamed` | more than 50 cents off | retune it, or keep the new note and [tell the rig](#a-renamed-bottle) |
| `bottle N (C6) was not heard` | no strike in its window | check that bottle's position and the striker |
| latency far above 20 ms | slow solenoid or a far microphone | put the microphone near the bottles; then put it in `latency_ms` of the instrument file, and flash the firmware made with it |

Each run writes a new version (`calibration.version`) with the date, so you can compare.
Warnings start at 15 cents.

### A renamed bottle

The rig says which notes it has, so a bottle's new name must be on the rig too. Until it is,
the Hub refuses to play with the calibrated file ("has no bottle for the rig's G5"). Put the
new name in `notes:` of the instrument file
(`src/duet/instruments/profiles/bottles-v1.yaml`), then put it in the firmware and flash it:

```bash
make -C firmware instruments
```

### Strike positions

If a bottle sounds dull, the striker may be hitting off-centre. A rig with a distance sensor
finds the middle of each bottle itself ([Find bottles](device-api.md#the-bottles)). For one
without, change that bottle's place in `positions:` in the instrument file, a little at a
time, put it in the firmware (`make -C firmware instruments`, then flash), and keep the place
that rings best.

## Troubleshooting

| Symptom | Likely cause | Check |
|---|---|---|
| The Hub does not connect (no `connected to …`) | Wi-Fi, or a name that does not resolve | serial monitor: did it join? same network as the Hub? try the IP instead of `.local` |
| It does not home (`HOMING_TIMEOUT`) | the sensor or its wiring | the sensor's LED lights near steel; the 4.7 kΩ pull-up to 12 V and the 27k/10k divider into GPIO 33 (on the bench: the white wire on GPIO 33, and 5 V on the sensor's brown wire); the carriage moves toward the motor end |
| `NOT_ARRIVED` faults | the carriage is slower than the firmware has it | belt tension and driver current, or lower `v_max_mm_s` / `a_max_mm_s2` in the instrument file, and flash the firmware made with it |
| `WATCHDOG` faults | Wi-Fi dropped for a second | move the router closer, or use USB serial |
| `DUTY_CYCLE` faults | too many strikes in 10 s: the score is too dense | `duet repair` |
| `SOFT_LIMIT` faults | a bottle position beyond travel | find the bottles again, or fix the positions in the instrument file |
| All notes late or early by the same amount | the latency is off | measure it again (`duet calibrate`), put it in the instrument file, flash the firmware made with it |
| Notes drift later or earlier over time | clock drift | check that resync runs (it is on by default) |
| Lights over the wrong keys | the strip's offset | set `first_led_mm` in `piano-88.yaml` (`duet calibrate-lights`) |
| Carriage moves twice as far as it should | TMC2209 in its default 1/8 mode | MS1 and MS2 tied to 3.3 V |
| Motor does not move at all | TMC2209 disabled, or no current | EN on GND; current knob not fully counter-clockwise; 12 V on the motor terminals |
| ESP32 resets when the solenoid fires or the motor accelerates | supply dip: the 12 V adapter overloaded | separate 12 V and 5 V supplies; common ground; lower the TMC2209 current, or a bigger 12 V supply; see the power budget |
| Solenoid never fires | wrong terminals or no V+ | solenoid on + and −; 12 V on the MOSFET Driver's V+; its Sig LED lights when GPIO 26 is high. On the bench relay: 5 V on its +, the two switched wires on COM and NO |
| Emergency stop trips by itself | its wire touches GND, or the button is a normally closed one | a normally open button between GPIO 23 and GND |
| First LED wrong colour or flickers | 3.3 V data into a 5 V strip | level shifter; 1OE to GND; 330 Ω at DIN; short data wire |
| LEDs dim or red at the far end | voltage drop | feed 5 V at both ends of the strip |
| Strikes miss the bottle | belt slip or wrong positions | belt tension; strike positions |
| Motor hot or stalls | driver current too high or too low | set the current limit for your motor |

## Safety

The firmware keeps its own [safety rules](device-protocol.md#safety-rules-the-device-keeps-on-its-own)
whatever the Hub sends. Yours: a fuse on the 12 V rail, the emergency stop button in
reach, the bottles' caps secured and the bottles checked for cracks, and fingers off the
rail while the rig is homed.

- The solenoid coil heats up if held on. The firmware caps every pulse at 50 ms and keeps
  on-time under 20% of any 10 s. **Do not raise these limits** without measuring the
  coil temperature.
- The emergency stop cuts motion and the solenoid and refuses all commands until power is
  cycled. Consider wiring it to also cut the 12 V rail through a relay.
- Glass can crack if struck too hard. Start with short pulses (15 ms) and raise them only
  as far as the sound needs.
- Children will want to touch it. The carriage moves fast (up to 2000 mm/s): keep hands
  away from the rail and belt while the rig is homed.

## Checked against datasheets

The wiring above was checked against these documents (downloaded from the makers' own
sites, except the sensor sheet, which is a distributor's):

| Part | Source | What was checked |
|---|---|---|
| ESP32 | [ESP32 Series Datasheet](https://www.espressif.com/sites/default/files/documentation/esp32_datasheet_en.pdf) (Espressif) | GPIO 34–39 input-only with no pull-ups; strapping pins 0, 2, 5, 12, 15 (none used); input high ≥ 0.75 × VDD, low ≤ 0.25 × VDD, max VDD + 0.3 V; output high ≥ 0.8 × VDD |
| Adafruit TMC2209 breakout (#6121) | [product page](https://www.adafruit.com/product/6121), [learn guide](https://learn.adafruit.com/adafruit-tmc2209-stepper-motor-driver-breakout-board) (Adafruit) | VDD 3–5 V; motor 5–29 V; default 1/8, MS1 and MS2 high = 1/16; EN high disables; current knob up to 2 A |
| Adafruit MOSFET Driver (#5648) | [product page](https://www.adafruit.com/product/5648), [learn guide](https://learn.adafruit.com/adafruit-mosfet-driver) with schematic (Adafruit) | In accepts 2.5–20 V; V+ 3–30 V; AO3406 + 1N4007; pull-down on the input (schematic R2); 1.5 A continuous, 3 A peak; JST PH 2 A |
| Adafruit 12 V 1 A adapter (#798) | [product page](https://www.adafruit.com/product/798) (Adafruit) | regulated 12 V, up to 1 A; 5.5/2.1 mm barrel, positive tip |
| 74AHCT125 | [SN74AHCT125](https://www.ti.com/lit/ds/symlink/sn74ahct125.pdf) (Texas Instruments) | VCC 4.5–5.5 V; input high ≥ 2 V; OE active low; output ±25 mA; unused inputs tied |
| WS2812B | [WS2812B](https://cdn-shop.adafruit.com/datasheets/WS2812B.pdf) (Worldsemi, hosted by Adafruit) | supply 3.5–5.3 V (absolute maximum); DIN high ≥ 0.7 × VDD; current per LED not given |
| LJ12A3-4-Z/BX | [distributor sheet](https://www.electrokit.com/upload/product/41014/41014825/LJ12A3-4.pdf) (Electrokit) | 6–36 V, NPN normally open, sink output, 4 mm range, wire colours; **output circuit not documented** |

**Not verified:**
- **TMC2209 chip datasheet:** Analog Devices' site refused automated downloads, so the
  checks above rely on Adafruit's guide for its breakout, which is the board's own
  documentation.
- **JF-1039B solenoid:** no manufacturer datasheet found. The ~0.4 A figure comes from
  seller listings.
- **Supply sizes:** whether the 12 V 1 A adapter is enough depends on the motor and the
  current setting (see [power budget](#power-budget)); the 5 V 4 A figure is an estimate.
- **Not yet measured on the bench build.** These checks are on paper; measure before
  connecting.
