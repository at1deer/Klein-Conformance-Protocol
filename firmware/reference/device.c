#include "device.h"

#include <ctype.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAX_NAME 128
#define MAX_ACK 32

typedef struct Json Json;
typedef struct Pair Pair;

struct Pair {
    char *key;
    Json *value;
    Pair *next;
};

struct Json {
    enum { J_NULL, J_BOOL, J_NUM, J_STR, J_ARR, J_OBJ } kind;
    int boolean;
    long long number;
    char *text;
    Json **items;
    size_t nitems;
    Pair *pairs;
};

typedef struct Ack Ack;
struct Ack {
    char exec_id[MAX_NAME];
    long long corr;
    char status[16];
    char message[160];
    int used;
};

struct KcpDevice {
    char profile[MAX_NAME];
    char backend_id[MAX_NAME];
    char session_id[MAX_NAME];
    char state[MAX_NAME];
    char initial[MAX_NAME];
    char last_exec[MAX_NAME];
    char pending[MAX_NAME];
    int led;
    long long sequence;
    long long faults;
    long long contacts;
    long long transitions;
    Ack acks[MAX_ACK];
};

static void fail_oom(void) {
    fprintf(stderr, "out of memory\n");
    exit(2);
}

static void skip(const char **cursor, const char *end) {
    while (*cursor < end && isspace((unsigned char)**cursor)) {
        (*cursor)++;
    }
}

static Json *make_json(int kind) {
    Json *value = (Json *)calloc(1, sizeof(Json));
    if (value == NULL) {
        fail_oom();
    }
    value->kind = kind;
    return value;
}

static int parse_value(const char **cursor, const char *end, Json **out, const char **error);

static int parse_string(const char **cursor, const char *end, char **out, const char **error) {
    char *buffer;
    char *write;
    if (*cursor >= end || **cursor != '"') {
        *error = "malformed JSON";
        return -1;
    }
    (*cursor)++;
    buffer = (char *)malloc((size_t)(end - *cursor) + 1);
    if (buffer == NULL) {
        fail_oom();
    }
    write = buffer;
    while (*cursor < end) {
        unsigned char ch = (unsigned char)**cursor;
        (*cursor)++;
        if (ch == '"') {
            *write = '\0';
            *out = buffer;
            return 0;
        }
        if (ch == '\\') {
            if (*cursor >= end) {
                break;
            }
            ch = (unsigned char)**cursor;
            (*cursor)++;
            if (ch == '"' || ch == '\\' || ch == '/') {
                *write++ = (char)ch;
            } else if (ch == 'n') {
                *write++ = '\n';
            } else if (ch == 't') {
                *write++ = '\t';
            } else {
                free(buffer);
                *error = "malformed JSON";
                return -1;
            }
        } else if (ch < 0x20) {
            free(buffer);
            *error = "malformed JSON";
            return -1;
        } else {
            *write++ = (char)ch;
        }
    }
    free(buffer);
    *error = "malformed JSON";
    return -1;
}

static int parse_number(const char **cursor, const char *end, Json **out, const char **error) {
    int negative = 0;
    unsigned long long value = 0;
    Json *node;
    if (*cursor < end && **cursor == '-') {
        negative = 1;
        (*cursor)++;
    }
    if (*cursor >= end || !isdigit((unsigned char)**cursor)) {
        *error = "malformed JSON";
        return -1;
    }
    if (**cursor == '0') {
        (*cursor)++;
        if (*cursor < end && isdigit((unsigned char)**cursor)) {
            *error = "malformed JSON";
            return -1;
        }
    }
    while (*cursor < end && isdigit((unsigned char)**cursor)) {
        unsigned digit = (unsigned)(**cursor - '0');
        if (value > (unsigned long long)LLONG_MAX / 10) {
            *error = "integer overflow";
            return -1;
        }
        value = value * 10 + digit;
        (*cursor)++;
    }
    if (*cursor < end && (**cursor == '.' || **cursor == 'e' || **cursor == 'E')) {
        *error = "malformed JSON";
        return -1;
    }
    node = make_json(J_NUM);
    node->number = negative ? -(long long)value : (long long)value;
    *out = node;
    return 0;
}

static int parse_array(const char **cursor, const char *end, Json **out, const char **error) {
    Json *node = make_json(J_ARR);
    size_t cap = 0;
    (*cursor)++;
    skip(cursor, end);
    if (*cursor < end && **cursor == ']') {
        (*cursor)++;
        *out = node;
        return 0;
    }
    for (;;) {
        Json *item = NULL;
        if (parse_value(cursor, end, &item, error) != 0) {
            return -1;
        }
        if (node->nitems == cap) {
            Json **grown;
            cap = cap == 0 ? 4 : cap * 2;
            grown = (Json **)realloc(node->items, cap * sizeof(Json *));
            if (grown == NULL) {
                fail_oom();
            }
            node->items = grown;
        }
        node->items[node->nitems++] = item;
        skip(cursor, end);
        if (*cursor < end && **cursor == ',') {
            (*cursor)++;
            skip(cursor, end);
            continue;
        }
        if (*cursor < end && **cursor == ']') {
            (*cursor)++;
            *out = node;
            return 0;
        }
        *error = "malformed JSON";
        return -1;
    }
}

static int parse_object(const char **cursor, const char *end, Json **out, const char **error) {
    Json *node = make_json(J_OBJ);
    Pair **tail = &node->pairs;
    (*cursor)++;
    skip(cursor, end);
    if (*cursor < end && **cursor == '}') {
        (*cursor)++;
        *out = node;
        return 0;
    }
    for (;;) {
        char *key = NULL;
        Json *item = NULL;
        Pair *pair;
        Pair *existing;
        skip(cursor, end);
        if (parse_string(cursor, end, &key, error) != 0) {
            return -1;
        }
        for (existing = node->pairs; existing != NULL; existing = existing->next) {
            if (strcmp(existing->key, key) == 0) {
                free(key);
                *error = "duplicate JSON key";
                return -1;
            }
        }
        skip(cursor, end);
        if (*cursor >= end || **cursor != ':') {
            free(key);
            *error = "malformed JSON";
            return -1;
        }
        (*cursor)++;
        if (parse_value(cursor, end, &item, error) != 0) {
            free(key);
            return -1;
        }
        pair = (Pair *)calloc(1, sizeof(Pair));
        if (pair == NULL) {
            fail_oom();
        }
        pair->key = key;
        pair->value = item;
        *tail = pair;
        tail = &pair->next;
        skip(cursor, end);
        if (*cursor < end && **cursor == ',') {
            (*cursor)++;
            continue;
        }
        if (*cursor < end && **cursor == '}') {
            (*cursor)++;
            *out = node;
            return 0;
        }
        *error = "malformed JSON";
        return -1;
    }
}

static int parse_value(const char **cursor, const char *end, Json **out, const char **error) {
    skip(cursor, end);
    if (*cursor >= end) {
        *error = "malformed JSON";
        return -1;
    }
    if (**cursor == '"') {
        char *text = NULL;
        Json *node;
        if (parse_string(cursor, end, &text, error) != 0) {
            return -1;
        }
        node = make_json(J_STR);
        node->text = text;
        *out = node;
        return 0;
    }
    if (**cursor == '{') {
        return parse_object(cursor, end, out, error);
    }
    if (**cursor == '[') {
        return parse_array(cursor, end, out, error);
    }
    if (**cursor == 't' && end - *cursor >= 4 && strncmp(*cursor, "true", 4) == 0) {
        Json *node = make_json(J_BOOL);
        node->boolean = 1;
        *cursor += 4;
        *out = node;
        return 0;
    }
    if (**cursor == 'f' && end - *cursor >= 5 && strncmp(*cursor, "false", 5) == 0) {
        *cursor += 5;
        *out = make_json(J_BOOL);
        return 0;
    }
    if (**cursor == 'n' && end - *cursor >= 4 && strncmp(*cursor, "null", 4) == 0) {
        *cursor += 4;
        *out = make_json(J_NULL);
        return 0;
    }
    if (**cursor == '-' || isdigit((unsigned char)**cursor)) {
        return parse_number(cursor, end, out, error);
    }
    *error = "malformed JSON";
    return -1;
}

static int parse_document(const char *text, size_t length, Json **out, const char **error) {
    const char *cursor = text;
    const char *end = text + length;
    if (parse_value(&cursor, end, out, error) != 0) {
        return -1;
    }
    skip(&cursor, end);
    if (cursor != end) {
        *error = "trailing characters";
        return -1;
    }
    return 0;
}

static const Json *jget(const Json *object, const char *key) {
    Pair *pair;
    if (object == NULL || object->kind != J_OBJ) {
        return NULL;
    }
    for (pair = object->pairs; pair != NULL; pair = pair->next) {
        if (strcmp(pair->key, key) == 0) {
            return pair->value;
        }
    }
    return NULL;
}

static const char *jstring(const Json *object, const char *key) {
    const Json *value = jget(object, key);
    if (value == NULL || value->kind != J_STR) {
        return NULL;
    }
    return value->text;
}

static int copy_field(char *dest, size_t cap, const char *text) {
    size_t length = strlen(text);
    if (length + 1 > cap) {
        return -1;
    }
    memcpy(dest, text, length + 1);
    return 0;
}

static int is_led(const KcpDevice *device) {
    return strcmp(device->profile, "klein.profile.led.v1") == 0 || strcmp(device->profile, "led") == 0;
}

static int is_contact(const KcpDevice *device) {
    return strcmp(device->profile, "klein.profile.dry-contact.v1") == 0 || strcmp(device->profile, "dry-contact") == 0;
}

int kcp_read_identity(const char *text, size_t length, char *profile, char *backend_id, char *true_initial, const char **error) {
    Json *root = NULL;
    const char *found_profile;
    const char *found_backend;
    const char *found_initial;
    if (parse_document(text, length, &root, error) != 0 || root->kind != J_OBJ) {
        if (*error == NULL) {
            *error = "scenario file is not an object";
        }
        return -1;
    }
    found_profile = jstring(root, "profile");
    found_backend = jstring(root, "backend_id");
    found_initial = jstring(root, "true_initial");
    if (found_profile == NULL || found_backend == NULL || found_initial == NULL) {
        *error = "scenario is missing profile, backend_id, or true_initial";
        return -1;
    }
    if (copy_field(profile, MAX_NAME, found_profile) != 0 || copy_field(backend_id, MAX_NAME, found_backend) != 0 || copy_field(true_initial, MAX_NAME, found_initial) != 0) {
        *error = "scenario identity exceeds 127 characters";
        return -1;
    }
    return 0;
}

KcpDevice *kcp_device_create(const char *profile, const char *backend_id, const char *true_initial, const char **error) {
    KcpDevice *device = (KcpDevice *)calloc(1, sizeof(KcpDevice));
    if (device == NULL) {
        fail_oom();
    }
    if (copy_field(device->profile, sizeof device->profile, profile) != 0 || copy_field(device->backend_id, sizeof device->backend_id, backend_id) != 0 || copy_field(device->initial, sizeof device->initial, true_initial) != 0) {
        free(device);
        *error = "identity exceeds 127 characters";
        return NULL;
    }
    if (is_led(device)) {
        if (strcmp(true_initial, "dark") != 0 && strcmp(true_initial, "lit") != 0) {
            free(device);
            *error = "LED true_initial must be dark or lit";
            return NULL;
        }
        device->led = strcmp(true_initial, "lit") == 0;
    } else if (is_contact(device)) {
        if (strcmp(true_initial, "open") != 0 && strcmp(true_initial, "counted") != 0) {
            free(device);
            *error = "dry-contact true_initial must be open or counted";
            return NULL;
        }
    } else {
        free(device);
        *error = "profile must be the LED or dry-contact reference";
        return NULL;
    }
    copy_field(device->state, sizeof device->state, true_initial);
    snprintf(device->session_id, sizeof device->session_id, "fw-%08lx", (unsigned long)time(NULL));
    return device;
}

void kcp_device_free(KcpDevice *device) {
    free(device);
}

static void escape(const char *text, char *dest, size_t cap) {
    size_t used = 0;
    if (text == NULL) {
        text = "";
    }
    while (*text != '\0') {
        const char *piece = text;
        char one[2];
        size_t length = 1;
        if (*text == '"' || *text == '\\') {
            piece = *text == '"' ? "\\\"" : "\\\\";
            length = 2;
        } else {
            one[0] = *text;
            one[1] = '\0';
            piece = one;
        }
        if (used + length >= cap) {
            dest[0] = '\0';
            return;
        }
        memcpy(dest + used, piece, length);
        used += length;
        text++;
    }
    dest[used] = '\0';
}

static int reply_fmt(char *reply, size_t cap, const char *text) {
    if (strlen(text) + 1 > cap) {
        return -1;
    }
    memcpy(reply, text, strlen(text) + 1);
    return 1;
}

static int emit_error(char *reply, size_t cap, long long corr, const char *text) {
    char escaped[200];
    char line[320];
    escape(text, escaped, sizeof escaped);
    snprintf(line, sizeof line, "{\"corr\":%lld,\"message\":\"%s\",\"type\":\"error\",\"v\":1}", corr, escaped);
    return reply_fmt(reply, cap, line);
}

static const Ack *find_ack(const KcpDevice *device, const char *exec_id) {
    size_t i;
    for (i = 0; i < MAX_ACK; i++) {
        if (device->acks[i].used && strcmp(device->acks[i].exec_id, exec_id) == 0) {
            return &device->acks[i];
        }
    }
    return NULL;
}

static void remember(KcpDevice *device, const char *exec_id, long long corr, const char *status, const char *message) {
    size_t i;
    for (i = 0; i < MAX_ACK; i++) {
        if (!device->acks[i].used) {
            copy_field(device->acks[i].exec_id, sizeof device->acks[i].exec_id, exec_id);
            device->acks[i].corr = corr;
            snprintf(device->acks[i].status, sizeof device->acks[i].status, "%s", status);
            snprintf(device->acks[i].message, sizeof device->acks[i].message, "%s", message);
            device->acks[i].used = 1;
            return;
        }
    }
}

static int apply_action(KcpDevice *device, const char *action) {
    if (is_led(device) && strcmp(action, "led_on") == 0) {
        if (!device->led) {
            device->led = 1;
            device->transitions++;
        }
        copy_field(device->state, sizeof device->state, "lit");
        copy_field(device->pending, sizeof device->pending, "lit");
        return 1;
    }
    if (is_led(device) && strcmp(action, "led_off") == 0) {
        if (device->led) {
            device->led = 0;
            device->transitions++;
        }
        copy_field(device->state, sizeof device->state, "dark");
        copy_field(device->pending, sizeof device->pending, "dark");
        return 1;
    }
    if (is_contact(device) && strcmp(action, "contact") == 0) {
        device->contacts++;
        device->transitions++;
        copy_field(device->state, sizeof device->state, "counted");
        copy_field(device->pending, sizeof device->pending, "counted");
        return 1;
    }
    device->faults++;
    copy_field(device->pending, sizeof device->pending, "fault");
    return 0;
}

static const char *action_of(const Json *message) {
    const Json *args = jget(message, "args");
    const char *action = args == NULL ? NULL : jstring(args, "action");
    if (action == NULL || action[0] == '\0') {
        action = jstring(message, "operation");
    }
    return action == NULL ? "" : action;
}

static long long corr_of(const Json *message) {
    const Json *value = jget(message, "corr");
    if (value == NULL || value->kind != J_NUM) {
        return 0;
    }
    return value->number;
}

static int handle(KcpDevice *device, const Json *message, char *reply, size_t cap) {
    const char *kind = jstring(message, "type");
    long long corr = corr_of(message);
    char line[1600];
    if (kind == NULL) {
        device->faults++;
        return emit_error(reply, cap, corr, "message type is missing");
    }
    if (strcmp(kind, "hello") == 0) {
        const Json *protocols = jget(message, "protocols");
        size_t i;
        int matched = 0;
        if (protocols != NULL && protocols->kind == J_ARR) {
            for (i = 0; i < protocols->nitems; i++) {
                if (protocols->items[i]->kind == J_STR && strcmp(protocols->items[i]->text, "kcp.wire.v1") == 0) {
                    matched = 1;
                }
            }
        }
        if (!matched) {
            device->faults++;
            return emit_error(reply, cap, corr, "no compatible protocol");
        }
        snprintf(
            line,
            sizeof line,
            "{\"backend_id\":\"%s\",\"corr\":%lld,\"label\":\"firmware-reference\",\"physical_execution_proved\":false,\"selected_protocol\":\"kcp.wire.v1\",\"session_id\":\"%s\",\"type\":\"hello_ack\",\"v\":1}",
            device->backend_id,
            corr,
            device->session_id
        );
        return reply_fmt(reply, cap, line);
    }
    if (strcmp(kind, "capabilities_query") == 0) {
        const char *ops = is_led(device) ? "\"led_off\",\"led_on\",\"observe\",\"reset\",\"stop\"" : "\"contact\",\"observe\",\"reset\",\"stop\"";
        snprintf(
            line,
            sizeof line,
            "{\"backend_id\":\"%s\",\"corr\":%lld,\"energizes_high_voltage\":false,\"label\":\"firmware-reference\",\"observation_quality\":\"modeled\",\"operations\":[%s],\"physical_execution_proved\":false,\"profile\":\"%s\",\"protocol\":\"kcp.wire.v1\",\"type\":\"capabilities\",\"v\":1}",
            device->backend_id,
            corr,
            ops,
            device->profile
        );
        return reply_fmt(reply, cap, line);
    }
    if (strcmp(kind, "topology_query") == 0) {
        const char *states = is_led(device) ? "\"dark\",\"lit\"" : "\"counted\",\"open\"";
        snprintf(line, sizeof line, "{\"corr\":%lld,\"profile\":\"%s\",\"states\":[%s],\"type\":\"topology\",\"v\":1}", corr, device->profile, states);
        return reply_fmt(reply, cap, line);
    }
    if (strcmp(kind, "health_query") == 0) {
        snprintf(
            line,
            sizeof line,
            "{\"clock_ms\":%lld,\"corr\":%lld,\"faults\":%lld,\"ok\":true,\"sequence\":%lld,\"type\":\"health\",\"v\":1}",
            device->sequence,
            corr,
            device->faults,
            device->sequence
        );
        return reply_fmt(reply, cap, line);
    }
    if (strcmp(kind, "submit") == 0) {
        const char *exec_id = jstring(message, "exec_id");
        const Ack *previous;
        const char *action;
        int applied;
        const char *status;
        const char *text;
        if (exec_id == NULL || exec_id[0] == '\0') {
            device->faults++;
            return emit_error(reply, cap, corr, "submit requires exec_id");
        }
        copy_field(device->last_exec, sizeof device->last_exec, exec_id);
        previous = find_ack(device, exec_id);
        if (previous != NULL) {
            snprintf(
                line,
                sizeof line,
                "{\"corr\":%lld,\"exec_id\":\"%s\",\"message\":\"%s\",\"physical_execution_proved\":false,\"status\":\"%s\",\"type\":\"ack\",\"v\":1}",
                previous->corr,
                previous->exec_id,
                previous->message,
                previous->status
            );
            return reply_fmt(reply, cap, line);
        }
        action = action_of(message);
        applied = apply_action(device, action);
        status = applied ? "applied" : "rejected";
        text = applied ? "command accepted" : "fault: unknown operation";
        remember(device, exec_id, corr, status, text);
        snprintf(
            line,
            sizeof line,
            "{\"corr\":%lld,\"exec_id\":\"%s\",\"message\":\"%s\",\"operation\":\"%s\",\"physical_execution_proved\":false,\"status\":\"%s\",\"type\":\"ack\",\"v\":1}",
            corr,
            exec_id,
            text,
            action,
            status
        );
        return reply_fmt(reply, cap, line);
    }
    if (strcmp(kind, "observe_query") == 0) {
        char observation[MAX_NAME];
        device->sequence++;
        if (device->pending[0] == '\0') {
            copy_field(device->pending, sizeof device->pending, device->state);
        }
        escape(device->pending, observation, sizeof observation);
        snprintf(
            line,
            sizeof line,
            "{\"corr\":%lld,\"exec_id\":\"%s\",\"label\":\"firmware-reference\",\"physical_execution_proved\":false,\"quality\":\"modeled\",\"seq\":%lld,\"signals\":{\"contact_count\":%lld,\"faults\":%lld,\"led\":\"%s\",\"observation\":\"%s\",\"physical_execution_proved\":\"false\",\"transitions\":%lld},\"source\":\"sensor\",\"type\":\"observation\",\"v\":1}",
            corr,
            device->last_exec,
            device->sequence,
            device->contacts,
            device->faults,
            device->led ? "lit" : "dark",
            observation,
            device->transitions
        );
        return reply_fmt(reply, cap, line);
    }
    if (strcmp(kind, "stop") == 0) {
        snprintf(line, sizeof line, "{\"corr\":%lld,\"message\":\"stop\",\"operation\":\"stop\",\"physical_execution_proved\":false,\"status\":\"applied\",\"type\":\"ack\",\"v\":1}", corr);
        return reply_fmt(reply, cap, line);
    }
    if (strcmp(kind, "reset") == 0) {
        copy_field(device->state, sizeof device->state, device->initial);
        device->led = strcmp(device->initial, "lit") == 0;
        device->pending[0] = '\0';
        snprintf(line, sizeof line, "{\"corr\":%lld,\"message\":\"reset\",\"operation\":\"reset\",\"physical_execution_proved\":false,\"status\":\"applied\",\"type\":\"ack\",\"v\":1}", corr);
        return reply_fmt(reply, cap, line);
    }
    device->faults++;
    return emit_error(reply, cap, corr, "unknown message");
}

int kcp_device_line(KcpDevice *device, const char *line, char *reply, size_t reply_cap) {
    Json *message = NULL;
    const char *error = NULL;
    size_t length = strlen(line);
    reply[0] = '\0';
    if (parse_document(line, length, &message, &error) != 0 || message->kind != J_OBJ) {
        device->faults++;
        return emit_error(reply, reply_cap, 0, error != NULL ? error : "malformed JSON");
    }
    if (jget(message, "v") == NULL || jget(message, "v")->kind != J_NUM || jget(message, "v")->number != 1) {
        device->faults++;
        return emit_error(reply, reply_cap, 0, "unsupported wire version");
    }
    return handle(device, message, reply, reply_cap);
}
