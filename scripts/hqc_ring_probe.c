/* Public deterministic arithmetic fixtures; not a KEM randomness provider. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "parameters.h"
#include "gf2x.h"

static uint64_t state=UINT64_C(0x86da42e09d3815f7);
static uint64_t next_word(void) {
    state^=state<<13;state^=state>>7;state^=state<<17;return state;
}

int main(void) {
    for (unsigned test=0;test<4;test++) {
        uint64_t a[VEC_N_SIZE_64]={0},b[VEC_N_SIZE_64]={0},c[VEC_N_SIZE_64]={0};
        for (unsigned j=0;j<VEC_N_SIZE_64;j++) { a[j]=next_word();b[j]=next_word(); }
        if (test==0) {
            memset(a,0,sizeof a);memset(b,0,sizeof b);
            a[(PARAM_N-1)/64]=UINT64_C(1)<<((PARAM_N-1)%64);b[0]=2;
        } else if (test==1) {
            for (unsigned j=0;j<VEC_N_SIZE_64;j++) a[j]=UINT64_MAX;
        } else if (test==3) {
            memset(a,0,sizeof a);
        }
        a[VEC_N_SIZE_64-1]&=BITMASK(PARAM_N,64);
        b[VEC_N_SIZE_64-1]&=BITMASK(PARAM_N,64);
        vect_mul(c,a,b);
        if (fwrite(a,1,VEC_N_SIZE_BYTES,stdout)!=VEC_N_SIZE_BYTES ||
            fwrite(b,1,VEC_N_SIZE_BYTES,stdout)!=VEC_N_SIZE_BYTES ||
            fwrite(c,1,VEC_N_SIZE_BYTES,stdout)!=VEC_N_SIZE_BYTES) return 1;
    }
    return 0;
}
