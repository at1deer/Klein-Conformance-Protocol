/* Portable low-voltage KCP device core.

   LED and dry-contact profiles only. No pin map and no device port.
   physical_execution_proved stays false. This is a firmware reference,
   not a measurement.
*/
#ifndef KCP_REFERENCE_DEVICE_H
#define KCP_REFERENCE_DEVICE_H

#include <stddef.h>

typedef struct KcpDevice KcpDevice;

int kcp_read_identity(const char *text, size_t length, char *profile, char *backend_id, char *true_initial, const char **error);
KcpDevice *kcp_device_create(const char *profile, const char *backend_id, const char *true_initial, const char **error);
void kcp_device_free(KcpDevice *device);
int kcp_device_line(KcpDevice *device, const char *line, char *reply, size_t reply_cap);

#endif
