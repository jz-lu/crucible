#ifndef CRUCIBLE_EVALUATION_KEM_V1_H
#define CRUCIBLE_EVALUATION_KEM_V1_H
#include <stddef.h>
#include <string.h>

/* Data passed in native memory. No JSON, IPC, clock or statistics in the adapter.
 * A buffer's length is set by the adapter; capacity is owned by the runner.
 * Serialized inputs must be imported/validated inside the operation.
 * The initialized state may hold fixed public parameters or library caches.
 * Per-key prepared state cannot be hidden in it under this baseline profile.
 */
typedef struct { unsigned char *data; size_t capacity,length; } ce_buffer;
typedef struct { const unsigned char *data; size_t length; } ce_input;
typedef struct { const char *name,*type,*value; } ce_parameter;
typedef struct { const char *id; const ce_parameter *parameters; size_t parameter_count; size_t capacities[4]; } ce_config;
enum { CE_OK=0,CE_REJECT=1,CE_CAPACITY=2,CE_UNSUPPORTED=3,CE_ERROR=4 };
static inline const char *ce_param(const ce_config *c,const char *name) {
    for(size_t i=0;i<c->parameter_count;i++) if(!strcmp(name,c->parameters[i].name)) return c->parameters[i].value;
    return NULL;
}
int ce_open(const ce_config *config,void **state);
void ce_close(void *state);
int ce_keygen(void *state,ce_buffer *public_key,ce_buffer *private_key);
int ce_encapsulate(void *state,ce_input public_key,ce_buffer *ciphertext,ce_buffer *shared_secret);
int ce_decapsulate(void *state,ce_input private_key,ce_input ciphertext,ce_buffer *shared_secret);
/* Optional adapter-supplied checks. CE_UNSUPPORTED explicitly means not supplied.
 * Passing this hook is self-reported test evidence, not independent conformance. */
int ce_self_test(const ce_config *config);
#endif
