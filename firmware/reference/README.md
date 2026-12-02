# Low-voltage firmware reference

This tree is a portable device core for two harmless profiles:

- `klein.profile.led.v1` — `led_on` and `led_off`
- `klein.profile.dry-contact.v1` — `contact`

The core speaks KCP wire v1 on the host build (`host_main.c`). It reports capabilities, keeps a session id, acknowledges operations, sequences observations, deduplicates `exec_id`, and counts faults. Every observation is `modeled`. `physical_execution_proved` is false. `energizes_high_voltage` is false.

`pins.h` is the only pin map. Both slots are `KCP_PIN_UNASSIGNED`. Board names are not confirmed, so the file has no GPIO numbers. `board_main.c` compiles and then refuses to start. It does not open a port and it must not be used to flash a board.

Host compile, from this directory:

```
gcc -std=c11 -Wall -Wextra -Wpedantic -Werror -o kcp-reference device.c host_main.c
gcc -std=c11 -Wall -Wextra -Wpedantic -Werror -o kcp-board board_main.c
```

On Windows, the same sources build with MSVC `/std:c11 /W4 /WX`. `idf.py`, `arduino-cli`, PlatformIO, and `ufbt` were not installed on the qualification machine. No board image was compiled and no device was flashed.
