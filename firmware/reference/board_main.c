/* Board entry point. It refuses to run until the pin map is confirmed.

   Compiling this file does not flash a device and does not open a port.
*/
#include "pins.h"

#include <stdio.h>

int main(void) {
    if (kcp_pin_led == KCP_PIN_UNASSIGNED && kcp_pin_dry_contact == KCP_PIN_UNASSIGNED) {
        fprintf(stderr, "pins are unassigned; board identity is not confirmed; no port was opened\n");
        return 2;
    }
    fprintf(stderr, "board identity is not confirmed; no port was opened\n");
    return 2;
}
