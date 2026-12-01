/* First Contact host emulator.

   This process is an emulator. It speaks KCP wire v1 on stdin and stdout,
   models a tipping bucket in software, and does not open a device port.
   A modeled orientation is not a measurement. physical_execution_proved
   stays false.

   argv[1] is a scenario JSON file, or a non-negative decimal pulse count.
*/
#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAX_LINE 65536
#define MAX_NAME 128
#define MAX_APPLIED 64
#define MAX_DISABLED 32
#define MAX_TEXT 160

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
    char message[MAX_TEXT];
    int used;
};

typedef struct Device Device;
struct Device {
    Json *scenario;
    char backend_id[MAX_NAME];
    char profile[MAX_NAME];
    char true_initial[MAX_NAME];
    char state[MAX_NAME];
    char session_id[MAX_NAME];
    char disabled[MAX_DISABLED][MAX_NAME];
    size_t n_disabled;
    char pending_obs[MAX_NAME];
    char pending_examiner[MAX_NAME];
    int have_pending;
    char last_exec[MAX_NAME];
    Ack applied[MAX_APPLIED];
    long long pulses;
    long long missed;
    long long sequence;
    long long clock_ms;
    int uncertain;
    int miss;
    int drop_ack;
    int prefer_faults;
    int allow_disturbance;
    int energizes;
    int resumed;
    char state_path[4096];
    char event_path[4096];
};

static void die(const char *text) {
    fprintf(stderr, "%s\n", text);
    exit(2);
}

static int parse_pulses(const char *text, long long *out) {
    unsigned long long value = 0;
    size_t i;
    if (text[0] == '\0') {
        return -1;
    }
    for (i = 0; text[i] != '\0'; i++) {
        unsigned digit;
        if (!isdigit((unsigned char)text[i])) {
            return -1;
        }
        digit = (unsigned)(text[i] - '0');
        if (value > (unsigned long long)LLONG_MAX / 10) {
            return -2;
        }
        value *= 10;
        if (value > (unsigned long long)LLONG_MAX - digit) {
            return -2;
        }
        value += digit;
    }
    *out = (long long)value;
    return 0;
}

static int file_exists(const char *path) {
    FILE *handle = fopen(path, "rb");
    if (handle == NULL) {
        return 0;
    }
    fclose(handle);
    return 1;
}

static void skip(const char **cursor, const char *end) {
    while (*cursor < end && isspace((unsigned char)**cursor)) {
        (*cursor)++;
    }
}

static Json *make_json(int kind) {
    Json *value = (Json *)calloc(1, sizeof(Json));
    if (value == NULL) {
        die("out of memory");
    }
    value->kind = kind;
    return value;
}

static int parse_value(const char **cursor, const char *end, Json **out, const char **error);

static int parse_string(const char **cursor, const char *end, char **out, const char **error) {
    const char *start;
    char *buffer;
    char *write;
    if (*cursor >= end || **cursor != '"') {
        *error = "malformed JSON";
        return -1;
    }
    (*cursor)++;
    start = *cursor;
    buffer = (char *)malloc((size_t)(end - start) + 1);
    if (buffer == NULL) {
        die("out of memory");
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
            } else if (ch == 'b') {
                *write++ = '\b';
            } else if (ch == 'f') {
                *write++ = '\f';
            } else if (ch == 'n') {
                *write++ = '\n';
            } else if (ch == 'r') {
                *write++ = '\r';
            } else if (ch == 't') {
                *write++ = '\t';
            } else if (ch == 'u') {
                unsigned code = 0;
                int n;
                for (n = 0; n < 4; n++) {
                    unsigned char hex;
                    if (*cursor >= end) {
                        free(buffer);
                        *error = "malformed JSON";
                        return -1;
                    }
                    hex = (unsigned char)**cursor;
                    (*cursor)++;
                    code <<= 4;
                    if (hex >= '0' && hex <= '9') {
                        code += (unsigned)(hex - '0');
                    } else if (hex >= 'a' && hex <= 'f') {
                        code += (unsigned)(hex - 'a' + 10);
                    } else if (hex >= 'A' && hex <= 'F') {
                        code += (unsigned)(hex - 'A' + 10);
                    } else {
                        free(buffer);
                        *error = "malformed JSON";
                        return -1;
                    }
                }
                if (code >= 0xD800) {
                    free(buffer);
                    *error = "malformed JSON";
                    return -1;
                }
                if (code < 0x80) {
                    *write++ = (char)code;
                } else if (code < 0x800) {
                    *write++ = (char)(0xC0 | (code >> 6));
                    *write++ = (char)(0x80 | (code & 0x3F));
                } else {
                    *write++ = (char)(0xE0 | (code >> 12));
                    *write++ = (char)(0x80 | ((code >> 6) & 0x3F));
                    *write++ = (char)(0x80 | (code & 0x3F));
                }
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
    int digits = 0;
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
        digits = 1;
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
        if (!negative && value > (unsigned long long)LLONG_MAX) {
            *error = "integer overflow";
            return -1;
        }
        if (negative && value > (unsigned long long)LLONG_MAX + 1ULL) {
            *error = "integer overflow";
            return -1;
        }
        (*cursor)++;
        digits++;
    }
    if (*cursor < end && (**cursor == '.' || **cursor == 'e' || **cursor == 'E')) {
        *error = "malformed JSON";
        return -1;
    }
    if (digits == 0) {
        *error = "malformed JSON";
        return -1;
    }
    node = make_json(J_NUM);
    if (negative) {
        node->number = -(long long)value;
    } else {
        node->number = (long long)value;
    }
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
            cap = cap == 0 ? 4 : cap * 2;
            node->items = (Json **)realloc(node->items, cap * sizeof(Json *));
            if (node->items == NULL) {
                die("out of memory");
            }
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
            die("out of memory");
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
        Json *node = make_json(J_BOOL);
        *cursor += 5;
        *out = node;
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

static int jbool(const Json *object, const char *key) {
    const Json *value = jget(object, key);
    return value != NULL && value->kind == J_BOOL && value->boolean;
}

static int jcorr(const Json *object, long long *out) {
    const Json *value = jget(object, "corr");
    if (value == NULL) {
        *out = 0;
        return 0;
    }
    if (value->kind != J_NUM) {
        return -1;
    }
    *out = value->number;
    return 0;
}

static void copy_name(char *dest, const char *text) {
    size_t length = strlen(text);
    if (length >= MAX_NAME) {
        die("name exceeds 127 characters");
    }
    memcpy(dest, text, length + 1);
}

static void event_write(const Device *device, const char *prefix, const char *text) {
    FILE *handle = fopen(device->event_path, "ab");
    if (handle == NULL) {
        return;
    }
    fprintf(handle, "%s %s\n", prefix, text);
    fclose(handle);
}

static void save_state(const Device *device) {
    FILE *handle = fopen(device->state_path, "wb");
    size_t i;
    if (handle == NULL) {
        die("the emulator could not record its session");
    }
    fprintf(handle, "kcp-emulator-state 1\n");
    fprintf(handle, "session_id\t%s\n", device->session_id);
    fprintf(handle, "state\t%s\n", device->state);
    fprintf(handle, "pulses\t%lld\n", device->pulses);
    fprintf(handle, "missed\t%lld\n", device->missed);
    fprintf(handle, "sequence\t%lld\n", device->sequence);
    fprintf(handle, "clock\t%lld\n", device->clock_ms);
    for (i = 0; i < device->n_disabled; i++) {
        fprintf(handle, "disabled\t%s\n", device->disabled[i]);
    }
    for (i = 0; i < MAX_APPLIED; i++) {
        if (!device->applied[i].used) {
            continue;
        }
        fprintf(
            handle,
            "applied\t%s\t%lld\t%s\t%s\n",
            device->applied[i].exec_id,
            device->applied[i].corr,
            device->applied[i].status,
            device->applied[i].message
        );
    }
    fclose(handle);
}

static int load_state(Device *device) {
    FILE *handle = fopen(device->state_path, "rb");
    char line[1024];
    if (handle == NULL) {
        return 0;
    }
    if (fgets(line, sizeof line, handle) == NULL || strcmp(line, "kcp-emulator-state 1\n") != 0) {
        fclose(handle);
        die("emulator session file is not recognizable");
    }
    device->n_disabled = 0;
    while (fgets(line, sizeof line, handle) != NULL) {
        char *kind = line;
        char *rest = strchr(line, '\t');
        size_t end;
        if (rest == NULL) {
            fclose(handle);
            die("emulator session file is not recognizable");
        }
        *rest++ = '\0';
        end = strlen(rest);
        while (end > 0 && (rest[end - 1] == '\n' || rest[end - 1] == '\r')) {
            rest[--end] = '\0';
        }
        if (strcmp(kind, "session_id") == 0) {
            copy_name(device->session_id, rest);
        } else if (strcmp(kind, "state") == 0) {
            copy_name(device->state, rest);
        } else if (strcmp(kind, "pulses") == 0) {
            if (parse_pulses(rest, &device->pulses) != 0) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
        } else if (strcmp(kind, "missed") == 0) {
            if (parse_pulses(rest, &device->missed) != 0) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
        } else if (strcmp(kind, "sequence") == 0) {
            if (parse_pulses(rest, &device->sequence) != 0) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
        } else if (strcmp(kind, "clock") == 0) {
            if (parse_pulses(rest, &device->clock_ms) != 0) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
        } else if (strcmp(kind, "disabled") == 0) {
            if (device->n_disabled >= MAX_DISABLED) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
            copy_name(device->disabled[device->n_disabled++], rest);
        } else if (strcmp(kind, "applied") == 0) {
            char *exec_id = rest;
            char *corr_text;
            char *status;
            char *message;
            Ack *slot = NULL;
            size_t i;
            corr_text = strchr(exec_id, '\t');
            if (corr_text == NULL) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
            *corr_text++ = '\0';
            status = strchr(corr_text, '\t');
            if (status == NULL) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
            *status++ = '\0';
            message = strchr(status, '\t');
            if (message == NULL) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
            *message++ = '\0';
            for (i = 0; i < MAX_APPLIED; i++) {
                if (!device->applied[i].used) {
                    slot = &device->applied[i];
                    break;
                }
            }
            if (slot == NULL || parse_pulses(corr_text, &slot->corr) != 0) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
            copy_name(slot->exec_id, exec_id);
            if (strlen(status) >= sizeof slot->status || strlen(message) >= sizeof slot->message) {
                fclose(handle);
                die("emulator session file is not recognizable");
            }
            memcpy(slot->status, status, strlen(status) + 1);
            memcpy(slot->message, message, strlen(message) + 1);
            slot->used = 1;
        } else {
            fclose(handle);
            die("emulator session file is not recognizable");
        }
    }
    fclose(handle);
    device->resumed = 1;
    return 1;
}

static void new_session_id(Device *device) {
    snprintf(device->session_id, sizeof device->session_id, "emu-%08lx", (unsigned long)time(NULL));
}

static const Json *contract_of(const Device *device) {
    return jget(device->scenario, "contract");
}

static int state_known(const Device *device, const char *state_id) {
    const Json *states = jget(contract_of(device), "states");
    size_t i;
    if (states == NULL || states->kind != J_ARR) {
        return 0;
    }
    for (i = 0; i < states->nitems; i++) {
        const char *id = jstring(states->items[i], "id");
        if (id != NULL && strcmp(id, state_id) == 0) {
            return 1;
        }
    }
    return 0;
}

static const char *state_field(const Device *device, const char *state_id, const char *field) {
    const Json *states = jget(contract_of(device), "states");
    size_t i;
    if (states == NULL || states->kind != J_ARR) {
        return "";
    }
    for (i = 0; i < states->nitems; i++) {
        const char *id = jstring(states->items[i], "id");
        const char *value;
        if (id != NULL && strcmp(id, state_id) == 0) {
            value = jstring(states->items[i], field);
            return value == NULL ? "" : value;
        }
    }
    return "";
}

static int disabled_has(const Device *device, const char *name) {
    size_t i;
    for (i = 0; i < device->n_disabled; i++) {
        if (strcmp(device->disabled[i], name) == 0) {
            return 1;
        }
    }
    return 0;
}

static void disabled_add(Device *device, const char *name) {
    if (disabled_has(device, name) || device->n_disabled >= MAX_DISABLED) {
        return;
    }
    copy_name(device->disabled[device->n_disabled++], name);
}

static void disabled_drop(Device *device, const char *name) {
    size_t i;
    for (i = 0; i < device->n_disabled; i++) {
        if (strcmp(device->disabled[i], name) == 0) {
            memmove(&device->disabled[i], &device->disabled[i + 1], (device->n_disabled - i - 1) * MAX_NAME);
            device->n_disabled--;
            return;
        }
    }
}

static int forbidden(const Device *device, const char *state_id) {
    const Json *invariants = jget(contract_of(device), "invariants");
    const Json *states;
    size_t i;
    if (invariants == NULL || invariants->kind != J_ARR) {
        return 0;
    }
    for (i = 0; i < invariants->nitems; i++) {
        const Json *blocked = jget(invariants->items[i], "forbidden_states");
        const Json *tags = jget(invariants->items[i], "forbidden_tags");
        size_t j;
        if (blocked != NULL && blocked->kind == J_ARR) {
            for (j = 0; j < blocked->nitems; j++) {
                if (blocked->items[j]->kind == J_STR && strcmp(blocked->items[j]->text, state_id) == 0) {
                    return 1;
                }
            }
        }
        if (tags == NULL || tags->kind != J_ARR) {
            continue;
        }
        states = jget(contract_of(device), "states");
        if (states == NULL || states->kind != J_ARR) {
            continue;
        }
        for (j = 0; j < states->nitems; j++) {
            const char *id = jstring(states->items[j], "id");
            const Json *state_tags = jget(states->items[j], "tags");
            size_t t;
            size_t tag;
            if (id == NULL || strcmp(id, state_id) != 0 || state_tags == NULL || state_tags->kind != J_ARR) {
                continue;
            }
            for (t = 0; t < state_tags->nitems; t++) {
                if (state_tags->items[t]->kind != J_STR) {
                    continue;
                }
                for (tag = 0; tag < tags->nitems; tag++) {
                    if (tags->items[tag]->kind == J_STR && strcmp(tags->items[tag]->text, state_tags->items[t]->text) == 0) {
                        return 1;
                    }
                }
            }
        }
    }
    return 0;
}

static void set_pending(Device *device, const char *observation, const char *examiner) {
    copy_name(device->pending_obs, observation);
    copy_name(device->pending_examiner, examiner == NULL ? "" : examiner);
    device->have_pending = 1;
}

static int apply_action(Device *device, const char *action_name) {
    const Json *actions = jget(contract_of(device), "actions");
    const Json *action = NULL;
    const Json *transitions;
    const Json *edge = NULL;
    const Json *outcomes;
    const Json *chosen = NULL;
    const char *chosen_obs = NULL;
    size_t i;
    if (disabled_has(device, action_name) || actions == NULL || actions->kind != J_ARR) {
        set_pending(device, "rejected", "");
        return 0;
    }
    for (i = 0; i < actions->nitems; i++) {
        const char *name = jstring(actions->items[i], "name");
        if (name != NULL && strcmp(name, action_name) == 0) {
            action = actions->items[i];
            break;
        }
    }
    if (action == NULL) {
        set_pending(device, "rejected", "");
        return 0;
    }
    transitions = jget(action, "transitions");
    if (transitions == NULL || transitions->kind != J_ARR) {
        set_pending(device, "rejected", "");
        return 0;
    }
    for (i = 0; i < transitions->nitems; i++) {
        const char *source = jstring(transitions->items[i], "source");
        if (source != NULL && strcmp(source, device->state) == 0) {
            if (edge != NULL) {
                set_pending(device, "rejected", "");
                return 0;
            }
            edge = transitions->items[i];
        }
    }
    if (edge == NULL) {
        set_pending(device, "rejected", "");
        return 0;
    }
    outcomes = jget(edge, "outcomes");
    if (outcomes == NULL || outcomes->kind != J_ARR || outcomes->nitems == 0) {
        set_pending(device, "rejected", "");
        return 0;
    }
    for (i = 0; i < outcomes->nitems; i++) {
        const Json *outcome = outcomes->items[i];
        const char *observation = jstring(outcome, "observation");
        const char *dest = jstring(outcome, "to");
        const Json *fault = jget(outcome, "fault");
        if (observation == NULL || dest == NULL || forbidden(device, dest)) {
            set_pending(device, "rejected", "");
            return 0;
        }
        if (device->prefer_faults && fault != NULL && fault->kind == J_STR && fault->text[0] != '\0') {
            chosen = outcome;
            chosen_obs = observation;
            break;
        }
        if (chosen_obs == NULL || strcmp(observation, chosen_obs) < 0) {
            chosen = outcome;
            chosen_obs = observation;
        }
    }
    if (chosen == NULL || chosen_obs == NULL) {
        set_pending(device, "rejected", "");
        return 0;
    }
    {
        const Json *disables = jget(chosen, "disables");
        const Json *enables = jget(chosen, "enables");
        const char *dest = jstring(chosen, "to");
        if (disables != NULL && disables->kind == J_ARR) {
            for (i = 0; i < disables->nitems; i++) {
                if (disables->items[i]->kind == J_STR) {
                    disabled_add(device, disables->items[i]->text);
                }
            }
        }
        if (enables != NULL && enables->kind == J_ARR) {
            for (i = 0; i < enables->nitems; i++) {
                if (enables->items[i]->kind == J_STR) {
                    disabled_drop(device, enables->items[i]->text);
                }
            }
        }
        copy_name(device->state, dest);
        set_pending(device, chosen_obs, state_field(device, device->state, "examiner_observation"));
    }
    if (strcmp(action_name, "pulse") == 0) {
        if (device->pulses == LLONG_MAX) {
            die("pulse count overflows");
        }
        device->pulses++;
        if (strcmp(device->state, "unknown") == 0 || strcmp(chosen_obs, "missed") == 0) {
            if (device->missed < LLONG_MAX) {
                device->missed++;
            }
        }
    }
    return 1;
}

static Ack *remember(Device *device, const char *exec_id, long long corr, const char *status, const char *message) {
    size_t i;
    for (i = 0; i < MAX_APPLIED; i++) {
        if (!device->applied[i].used) {
            copy_name(device->applied[i].exec_id, exec_id);
            device->applied[i].corr = corr;
            snprintf(device->applied[i].status, sizeof device->applied[i].status, "%s", status);
            snprintf(device->applied[i].message, sizeof device->applied[i].message, "%s", message);
            device->applied[i].used = 1;
            return &device->applied[i];
        }
    }
    die("the emulator retained too many acknowledgments");
    return NULL;
}

static Ack *find_ack(Device *device, const char *exec_id) {
    size_t i;
    for (i = 0; i < MAX_APPLIED; i++) {
        if (device->applied[i].used && strcmp(device->applied[i].exec_id, exec_id) == 0) {
            return &device->applied[i];
        }
    }
    return NULL;
}

static void emit_raw(Device *device, const char *json) {
    event_write(device, "<", json);
    fputs(json, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

static void json_escape(FILE *unused, const char *text, char *dest, size_t cap) {
    size_t used = 0;
    (void)unused;
    while (*text != '\0') {
        const char *extra = NULL;
        char ordinary[2];
        if (*text == '"' || *text == '\\') {
            extra = *text == '"' ? "\\\"" : "\\\\";
        }
        ordinary[0] = *text;
        ordinary[1] = '\0';
        if (extra == NULL) {
            extra = ordinary;
        }
        if (used + strlen(extra) >= cap) {
            die("wire reply is too long");
        }
        memcpy(dest + used, extra, strlen(extra));
        used += strlen(extra);
        text++;
    }
    dest[used] = '\0';
}

static void emit_hello(Device *device, long long corr) {
    char backend[MAX_NAME * 2];
    char session[MAX_NAME * 2];
    char line[1024];
    json_escape(NULL, device->backend_id, backend, sizeof backend);
    json_escape(NULL, device->session_id, session, sizeof session);
    snprintf(
        line,
        sizeof line,
        "{\"backend_id\":\"%s\",\"corr\":%lld,\"emulator\":true,\"label\":\"emulator\",\"physical_execution_proved\":false,\"resumed\":%s,\"selected_protocol\":\"kcp.wire.v1\",\"session_id\":\"%s\",\"type\":\"hello_ack\",\"v\":1}",
        backend,
        corr,
        device->resumed ? "true" : "false",
        session
    );
    emit_raw(device, line);
}

static void emit_error(Device *device, long long corr, const char *text) {
    char escaped[MAX_TEXT * 2];
    char line[512];
    json_escape(NULL, text, escaped, sizeof escaped);
    snprintf(line, sizeof line, "{\"corr\":%lld,\"message\":\"%s\",\"type\":\"error\",\"v\":1}", corr, escaped);
    emit_raw(device, line);
}

static void emit_ack(Device *device, long long corr, const char *exec_id, const char *status, const char *message, const char *operation) {
    char exec_escaped[MAX_NAME * 2];
    char message_escaped[MAX_TEXT * 2];
    char operation_escaped[MAX_NAME * 2];
    char line[1024];
    json_escape(NULL, exec_id == NULL ? "" : exec_id, exec_escaped, sizeof exec_escaped);
    json_escape(NULL, message, message_escaped, sizeof message_escaped);
    json_escape(NULL, operation == NULL ? "" : operation, operation_escaped, sizeof operation_escaped);
    snprintf(
        line,
        sizeof line,
        "{\"corr\":%lld,\"exec_id\":\"%s\",\"message\":\"%s\",\"operation\":\"%s\",\"physical_execution_proved\":false,\"status\":\"%s\",\"type\":\"ack\",\"v\":1}",
        corr,
        exec_escaped,
        message_escaped,
        operation_escaped,
        status
    );
    emit_raw(device, line);
}

static void emit_stored(Device *device, const Ack *ack) {
    emit_ack(device, ack->corr, ack->exec_id, ack->status, ack->message, NULL);
}

static int name_cmp(const void *left, const void *right) {
    return strcmp(*(const char *const *)left, *(const char *const *)right);
}

static void emit_capabilities(Device *device, long long corr) {
    const Json *actions = jget(contract_of(device), "actions");
    char *names[80];
    size_t count = 0;
    size_t i;
    char line[4096];
    size_t used;
    if (actions != NULL && actions->kind == J_ARR) {
        for (i = 0; i < actions->nitems && count < 64; i++) {
            const char *name = jstring(actions->items[i], "name");
            if (name != NULL) {
                names[count++] = (char *)name;
            }
        }
    }
    qsort(names, count, sizeof names[0], name_cmp);
    used = (size_t)snprintf(
        line,
        sizeof line,
        "{\"backend_id\":\"%s\",\"corr\":%lld,\"energizes_high_voltage\":%s,\"idempotency\":\"exec_id\",\"label\":\"emulator\",\"observation_quality\":\"modeled\",\"operations\":[",
        device->backend_id,
        corr,
        device->energizes ? "true" : "false"
    );
    for (i = 0; i < count; i++) {
        used += (size_t)snprintf(line + used, sizeof line - used, "%s\"%s\"", i == 0 ? "" : ",", names[i]);
    }
    snprintf(
        line + used,
        sizeof line - used,
        "%s\"observe\",\"stop\",\"reset\"],\"physical_execution_proved\":false,\"profile\":\"%s\",\"protocol\":\"kcp.wire.v1\",\"type\":\"capabilities\",\"v\":1}",
        count == 0 ? "" : ",",
        device->profile
    );
    emit_raw(device, line);
}

static void emit_topology(Device *device, long long corr) {
    const Json *states = jget(contract_of(device), "states");
    char line[4096];
    size_t used;
    size_t i;
    size_t written = 0;
    used = (size_t)snprintf(line, sizeof line, "{\"corr\":%lld,\"profile\":\"%s\",\"states\":[", corr, device->profile);
    if (states != NULL && states->kind == J_ARR) {
        for (i = 0; i < states->nitems; i++) {
            const char *id = jstring(states->items[i], "id");
            if (id == NULL) {
                continue;
            }
            used += (size_t)snprintf(line + used, sizeof line - used, "%s\"%s\"", written == 0 ? "" : ",", id);
            written++;
        }
    }
    snprintf(line + used, sizeof line - used, "],\"type\":\"topology\",\"v\":1}");
    emit_raw(device, line);
}

static void emit_health(Device *device, long long corr) {
    char line[256];
    snprintf(
        line,
        sizeof line,
        "{\"clock_ms\":%lld,\"corr\":%lld,\"ok\":true,\"sequence\":%lld,\"type\":\"health\",\"v\":1}",
        device->clock_ms,
        corr,
        device->sequence
    );
    emit_raw(device, line);
}

static const char *orientation_of(const Device *device) {
    if (strcmp(device->state, "left") == 0 || strcmp(device->state, "right") == 0 || strcmp(device->state, "unknown") == 0) {
        return device->state;
    }
    return "unlabeled";
}

static void emit_observation(Device *device, long long corr, int missing) {
    char line[2048];
    device->sequence++;
    device->clock_ms++;
    if (missing) {
        snprintf(
            line,
            sizeof line,
            "{\"corr\":%lld,\"exec_id\":\"%s\",\"quality\":\"missing\",\"seq\":%lld,\"signals\":{},\"source\":\"sensor\",\"type\":\"observation\",\"v\":1}",
            corr,
            device->last_exec,
            device->sequence
        );
    } else {
        char observation[MAX_NAME * 2];
        char examiner[MAX_NAME * 2];
        char orientation[MAX_NAME * 2];
        json_escape(NULL, device->have_pending ? device->pending_obs : "", observation, sizeof observation);
        json_escape(NULL, device->pending_examiner, examiner, sizeof examiner);
        json_escape(NULL, orientation_of(device), orientation, sizeof orientation);
        snprintf(
            line,
            sizeof line,
            "{\"corr\":%lld,\"exec_id\":\"%s\",\"label\":\"emulator\",\"physical_execution_proved\":false,\"quality\":\"modeled\",\"seq\":%lld,\"signals\":{\"emulator\":\"host\",\"examiner_observation\":\"%s\",\"missed_pulses\":%lld,\"observation\":\"%s\",\"orientation\":\"%s\",\"physical_execution_proved\":\"false\",\"pulse_count\":%lld},\"source\":\"sensor\",\"type\":\"observation\",\"v\":1}",
            corr,
            device->last_exec,
            device->sequence,
            examiner,
            device->missed,
            observation,
            orientation,
            device->pulses
        );
    }
    emit_raw(device, line);
    save_state(device);
}

static const char *action_of(const Json *message) {
    const Json *args = jget(message, "args");
    const char *action = NULL;
    if (args != NULL) {
        action = jstring(args, "action");
    }
    if (action == NULL || action[0] == '\0') {
        action = jstring(message, "operation");
    }
    return action == NULL ? "" : action;
}

static void handle(Device *device, Json *message) {
    const char *kind = jstring(message, "type");
    long long corr = 0;
    if (kind == NULL || jcorr(message, &corr) != 0) {
        emit_error(device, 0, "message type is missing");
        return;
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
            emit_error(device, corr, "no compatible protocol");
            return;
        }
        emit_hello(device, corr);
        return;
    }
    if (strcmp(kind, "capabilities_query") == 0) {
        emit_capabilities(device, corr);
        return;
    }
    if (strcmp(kind, "topology_query") == 0) {
        emit_topology(device, corr);
        return;
    }
    if (strcmp(kind, "health_query") == 0) {
        emit_health(device, corr);
        return;
    }
    if (strcmp(kind, "submit") == 0) {
        const char *exec_id = jstring(message, "exec_id");
        const char *action;
        Ack *previous;
        int applied;
        const char *status;
        const char *text;
        if (exec_id == NULL || exec_id[0] == '\0') {
            emit_error(device, corr, "submit requires exec_id");
            return;
        }
        copy_name(device->last_exec, exec_id);
        previous = find_ack(device, exec_id);
        if (previous != NULL) {
            emit_stored(device, previous);
            return;
        }
        if (device->uncertain) {
            device->uncertain = 0;
            remember(device, exec_id, corr, "uncertain", "outcome was not observed; operation was not repeated");
            emit_ack(device, corr, exec_id, "uncertain", "outcome was not observed; operation was not repeated", action_of(message));
            save_state(device);
            return;
        }
        action = action_of(message);
        applied = apply_action(device, action);
        status = applied ? "applied" : "rejected";
        text = applied ? "command accepted" : "operation rejected";
        remember(device, exec_id, corr, status, text);
        save_state(device);
        if (device->drop_ack) {
            device->drop_ack = 0;
            return;
        }
        emit_ack(device, corr, exec_id, status, text, action);
        return;
    }
    if (strcmp(kind, "observe_query") == 0) {
        int missing = device->miss;
        if (device->miss) {
            device->miss = 0;
        }
        emit_observation(device, corr, missing);
        return;
    }
    if (strcmp(kind, "stop") == 0) {
        emit_ack(device, corr, jstring(message, "exec_id"), "applied", "stop", "stop");
        return;
    }
    if (strcmp(kind, "reset") == 0) {
        copy_name(device->state, device->true_initial);
        device->n_disabled = 0;
        device->have_pending = 0;
        device->pending_obs[0] = '\0';
        device->pending_examiner[0] = '\0';
        save_state(device);
        emit_ack(device, corr, jstring(message, "exec_id"), "applied", "reset", "reset");
        return;
    }
    if (strcmp(kind, "disturb") == 0) {
        const Json *transitions;
        const char *next;
        if (!device->allow_disturbance) {
            emit_error(device, corr, "disturbance is not enabled for this scenario");
            return;
        }
        transitions = jget(message, "transitions");
        next = transitions == NULL ? NULL : jstring(transitions, device->state);
        if (next != NULL && next[0] != '\0') {
            copy_name(device->state, next);
            set_pending(device, state_field(device, device->state, "examiner_observation"), state_field(device, device->state, "examiner_observation"));
        }
        save_state(device);
        emit_ack(device, corr, NULL, "applied", "disturbance applied", "disturb");
        return;
    }
    emit_error(device, corr, "unknown message");
}

static char *read_file(const char *path, size_t *length) {
    FILE *handle = fopen(path, "rb");
    long size;
    char *buffer;
    if (handle == NULL) {
        die("scenario file was not found");
    }
    if (fseek(handle, 0, SEEK_END) != 0) {
        die("scenario file was not found");
    }
    size = ftell(handle);
    if (size < 0 || size > (1 << 20)) {
        fclose(handle);
        die("scenario file exceeds 1 MiB");
    }
    rewind(handle);
    buffer = (char *)malloc((size_t)size + 1);
    if (buffer == NULL) {
        die("out of memory");
    }
    if (fread(buffer, 1, (size_t)size, handle) != (size_t)size) {
        fclose(handle);
        die("scenario file was not found");
    }
    fclose(handle);
    buffer[size] = '\0';
    *length = (size_t)size;
    return buffer;
}

static void serve(Device *device) {
    char line[MAX_LINE + 2];
    for (;;) {
        size_t used = 0;
        int ch;
        int saw_char = 0;
        while ((ch = fgetc(stdin)) != EOF) {
            saw_char = 1;
            if (ch == '\r') {
                continue;
            }
            if (ch == '\n') {
                break;
            }
            if (used + 1 >= sizeof line) {
                emit_error(device, 0, "message exceeds 65536 bytes");
                while ((ch = fgetc(stdin)) != EOF && ch != '\n') {
                }
                used = 0;
                saw_char = 0;
                break;
            }
            line[used++] = (char)ch;
        }
        if (!saw_char && ch == EOF) {
            return;
        }
        if (ch == EOF && used > 0) {
            line[used] = '\0';
            event_write(device, "!", "interrupted");
            fprintf(stderr, "interrupted execution\n");
            exit(3);
        }
        line[used] = '\0';
        if (used == 0) {
            continue;
        }
        event_write(device, ">", line);
        {
            Json *message = NULL;
            const char *error = NULL;
            if (parse_document(line, used, &message, &error) != 0 || message->kind != J_OBJ || jget(message, "v") == NULL || jget(message, "v")->kind != J_NUM || jget(message, "v")->number != 1) {
                emit_error(device, 0, error != NULL ? error : "unsupported wire version");
                continue;
            }
            handle(device, message);
        }
    }
}

static void prepare(Device *device, const char *path) {
    size_t length = 0;
    char *text = read_file(path, &length);
    const char *error = NULL;
    const char *backend;
    const char *profile;
    const char *initial;
    memset(device, 0, sizeof(*device));
    if (parse_document(text, length, &device->scenario, &error) != 0 || device->scenario->kind != J_OBJ) {
        die(error != NULL ? error : "scenario file is not an object");
    }
    free(text);
    backend = jstring(device->scenario, "backend_id");
    profile = jstring(device->scenario, "profile");
    initial = jstring(device->scenario, "true_initial");
    if (backend == NULL || profile == NULL || initial == NULL || contract_of(device) == NULL) {
        die("scenario is missing backend_id, profile, true_initial, or contract");
    }
    if (!state_known(device, initial)) {
        die("true_initial is not a declared state");
    }
    copy_name(device->backend_id, backend);
    copy_name(device->profile, profile);
    copy_name(device->true_initial, initial);
    copy_name(device->state, initial);
    device->uncertain = jbool(device->scenario, "uncertain_once");
    device->miss = jbool(device->scenario, "missing_observation_once");
    device->drop_ack = jbool(device->scenario, "drop_ack_once");
    device->prefer_faults = jbool(device->scenario, "prefer_faults");
    device->allow_disturbance = jbool(device->scenario, "allow_disturbance");
    device->energizes = jbool(device->scenario, "energizes_high_voltage");
    if (snprintf(device->state_path, sizeof device->state_path, "%s.emulator-state", path) >= (int)sizeof device->state_path) {
        die("scenario path is too long");
    }
    if (snprintf(device->event_path, sizeof device->event_path, "%s.events.jsonl", path) >= (int)sizeof device->event_path) {
        die("scenario path is too long");
    }
    if (!load_state(device)) {
        new_session_id(device);
        save_state(device);
    }
}

static int looks_like_path(const char *text) {
    return strchr(text, '/') != NULL || strchr(text, '\\') != NULL || strchr(text, '.') != NULL;
}

int main(int argc, char **argv) {
    long long pulses = 0;
    int parsed;
    Device device;
    if (argc != 2) {
        fprintf(stderr, "usage: emulator SCENARIO.json\n       emulator PULSE_COUNT\n");
        return 2;
    }
    if (file_exists(argv[1])) {
        prepare(&device, argv[1]);
        serve(&device);
        return 0;
    }
    if (isdigit((unsigned char)argv[1][0])) {
        parsed = parse_pulses(argv[1], &pulses);
        if (parsed == -2) {
            fprintf(stderr, "pulse count overflows\n");
            return 2;
        }
        if (parsed != 0) {
            fprintf(stderr, "pulse count must be a non-negative decimal without extra characters\n");
            return 2;
        }
        printf("{\"emulator\":true,\"physical_execution_proved\":false,\"profile\":\"klein.first-contact.emulator.v1\",\"pulses\":%lld}\n", pulses);
        return 0;
    }
    if (looks_like_path(argv[1])) {
        fprintf(stderr, "scenario file was not found\n");
        return 2;
    }
    fprintf(stderr, "pulse count must be a non-negative decimal without extra characters\n");
    return 2;
}
