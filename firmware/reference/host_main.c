/* Host build of the firmware reference.

   It speaks KCP wire v1 on standard streams. It does not open a device port
   and it does not flash a board. Observations stay modeled.
*/
#include "device.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *read_file(const char *path, size_t *length) {
    FILE *handle = fopen(path, "rb");
    long size;
    char *buffer;
    if (handle == NULL) {
        return NULL;
    }
    if (fseek(handle, 0, SEEK_END) != 0) {
        fclose(handle);
        return NULL;
    }
    size = ftell(handle);
    if (size < 0 || size > (1 << 20)) {
        fclose(handle);
        return NULL;
    }
    rewind(handle);
    buffer = (char *)malloc((size_t)size + 1);
    if (buffer == NULL) {
        fclose(handle);
        return NULL;
    }
    if (fread(buffer, 1, (size_t)size, handle) != (size_t)size) {
        fclose(handle);
        free(buffer);
        return NULL;
    }
    fclose(handle);
    buffer[size] = '\0';
    *length = (size_t)size;
    return buffer;
}

static void note_event(const char *path, const char *prefix, const char *text) {
    char event_path[4096];
    FILE *handle;
    if (snprintf(event_path, sizeof event_path, "%s.events.jsonl", path) >= (int)sizeof event_path) {
        return;
    }
    handle = fopen(event_path, "ab");
    if (handle == NULL) {
        return;
    }
    fprintf(handle, "%s %s\n", prefix, text);
    fclose(handle);
}

int main(int argc, char **argv) {
    size_t length = 0;
    char *text;
    char profile[128];
    char backend_id[128];
    char true_initial[128];
    const char *error = NULL;
    KcpDevice *device;
    if (argc != 2) {
        fprintf(stderr, "usage: kcp-reference SCENARIO.json\n");
        return 2;
    }
    text = read_file(argv[1], &length);
    if (text == NULL) {
        fprintf(stderr, "scenario file was not found\n");
        return 2;
    }
    if (kcp_read_identity(text, length, profile, backend_id, true_initial, &error) != 0) {
        fprintf(stderr, "%s\n", error != NULL ? error : "scenario was rejected");
        free(text);
        return 2;
    }
    free(text);
    device = kcp_device_create(profile, backend_id, true_initial, &error);
    if (device == NULL) {
        fprintf(stderr, "%s\n", error != NULL ? error : "profile was rejected");
        return 2;
    }
    for (;;) {
        char line[65536];
        size_t used = 0;
        int ch;
        int saw = 0;
        char reply[2048];
        while ((ch = fgetc(stdin)) != EOF) {
            saw = 1;
            if (ch == '\r') {
                continue;
            }
            if (ch == '\n') {
                break;
            }
            if (used + 1 >= sizeof line) {
                fprintf(stderr, "message exceeds 65536 bytes\n");
                kcp_device_free(device);
                return 2;
            }
            line[used++] = (char)ch;
        }
        if (!saw && ch == EOF) {
            break;
        }
        if (ch == EOF && used > 0) {
            note_event(argv[1], "!", "interrupted");
            fprintf(stderr, "interrupted execution\n");
            kcp_device_free(device);
            return 3;
        }
        line[used] = '\0';
        if (used == 0) {
            continue;
        }
        note_event(argv[1], ">", line);
        if (kcp_device_line(device, line, reply, sizeof reply) != 0 && reply[0] != '\0') {
            note_event(argv[1], "<", reply);
            fputs(reply, stdout);
            fputc('\n', stdout);
            fflush(stdout);
        }
    }
    kcp_device_free(device);
    return 0;
}
