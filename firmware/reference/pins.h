/* Pin slots for a future confirmed board.

   The attached boards are not identified. ESP32-C6 and Teensy 3.0 are
   provisional names only. Leave every slot unassigned. Do not put a GPIO
   number in this file until the exact board is confirmed. The protocol core
   does not include this header and does not open a port.
*/
#ifndef KCP_REFERENCE_PINS_H
#define KCP_REFERENCE_PINS_H

enum { KCP_PIN_UNASSIGNED = -1 };

static const int kcp_pin_led = KCP_PIN_UNASSIGNED;
static const int kcp_pin_dry_contact = KCP_PIN_UNASSIGNED;

#endif
