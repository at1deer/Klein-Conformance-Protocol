/* Host-side emulator for First Contact preparation.

   Board identities are not confirmed. This file has no pin map, does not open
   a serial port, and does not energize hardware. A pulse is a software event.
*/
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    long pulses = argc > 1 ? strtol(argv[1], NULL, 10) : 0;
    if (pulses < 0) {
        fprintf(stderr, "pulse count must be non-negative\n");
        return 2;
    }
    printf("{\"profile\":\"klein.first-contact.emulator.v1\",\"pulses\":%ld,\"physical_execution_proved\":false}\n", pulses);
    return 0;
}
