/* Test-only HQC reference oracle: deterministic inputs, no timing interface. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "hqc-kem.h"
#include "parameters.h"
#include "fips202.h"
#include "code.h"
#include "reed_solomon.h"
#include "parsing.h"
#include "symmetric.h"

static shake256incctx rng;
static void reseed(unsigned value) {
    uint8_t seed[8] = {'H','Q','C','t',(uint8_t)value,(uint8_t)PARAM_OMEGA,
                       (uint8_t)PARAM_K,(uint8_t)(PARAM_N2/128)};
    shake256_inc_init(&rng);
    shake256_inc_absorb(&rng,seed,sizeof seed);
    shake256_inc_finalize(&rng);
}
int randombytes(uint8_t *out, size_t size) {
    shake256_inc_squeeze(out,size,&rng);
    return 0;
}

static int codec(void) {
    for (unsigned value=0;value<256;value++) {
        uint64_t message[(PARAM_K+7)/8]={0}, recovered[(PARAM_K+7)/8]={0};
        uint64_t rs[VEC_N1_SIZE_64]={0}, corrupt[VEC_N1_SIZE_64]={0};
        uint64_t encoded[VEC_N1N2_SIZE_64]={0};
        uint8_t *m=(uint8_t *)message;
        for (unsigned j=0;j<PARAM_K;j++) m[j]=(uint8_t)(value+17*j);
        reed_solomon_encode(rs,message);
        code_encode(encoded,message);
        if (fwrite(rs,1,PARAM_N1,stdout)!=PARAM_N1 ||
            fwrite(encoded,1,VEC_N1N2_SIZE_BYTES,stdout)!=VEC_N1N2_SIZE_BYTES) return 10;
        code_decode(recovered,encoded);
        if (memcmp(message,recovered,PARAM_K)) return 11;
        /* Cyclic intervals cross both parity and message portions. Exactly
           delta nonzero corruptions must decode, for every interval start. */
        for (unsigned start=0;start<PARAM_N1;start++) {
            memcpy(corrupt,rs,sizeof rs);
            for (unsigned j=0;j<PARAM_T;j++)
                ((uint8_t *)corrupt)[(start+j)%PARAM_N1]^=(uint8_t)(j+1);
            memset(recovered,0xa5,sizeof recovered);
            reed_solomon_decode(recovered,corrupt);
            if (memcmp(message,recovered,PARAM_K)) return 12;
        }
    }
    return 0;
}

static int kem(void) {
    sha3_256incctx transcript;
    uint8_t digest[32];
    sha3_256_inc_init(&transcript);
    for (unsigned round=0;round<10;round++) {
        uint8_t pk[CRYPTO_PUBLICKEYBYTES],sk[CRYPTO_SECRETKEYBYTES];
        uint8_t pk_again[CRYPTO_PUBLICKEYBYTES],sk_again[CRYPTO_SECRETKEYBYTES];
        reseed(round);
        if (hqc_kem_keygen(pk,sk)) return 20;
        reseed(round);
        if (hqc_kem_keygen(pk_again,sk_again)) return 21;
        if (memcmp(pk,pk_again,sizeof pk) || memcmp(sk,sk_again,sizeof sk)) return 22;
        for (unsigned index=0;index<3;index++) {
            uint8_t ct[CRYPTO_CIPHERTEXTBYTES], key[32],dec[32],expected[32];
            uint8_t hash_pk[32],seed_pke[SEED_BYTES],sigma[PARAM_K],salt[SALT_BYTES];
            uint64_t u[VEC_N_SIZE_64]={0},v[VEC_N1N2_SIZE_64]={0};
            shake256_xof_ctx expansion;
            if (hqc_kem_encaps(key,ct,pk) || hqc_kem_decaps(dec,sk,ct)) return 23;
            if (memcmp(key,dec,32)) return 24;
            sha3_256_inc_absorb(&transcript,pk,sizeof pk);
            sha3_256_inc_absorb(&transcript,ct,sizeof ct);
            sha3_256_inc_absorb(&transcript,key,32);
            /* Known-invalid fixture: salt bit changed without re-encryption.
               Verify the specified J fallback, not merely a different key. */
            ct[sizeof ct-1]^=1;
            xof_init_dom_sep(&expansion,sk,SEED_BYTES,PARAM_K);
            xof_get_bytes(&expansion,seed_pke,SEED_BYTES);
            xof_get_bytes(&expansion,sigma,PARAM_K);
            hash_h(hash_pk,pk);
            hqc_c_kem_from_string(u,v,salt,ct);
            hash_j(expected,hash_pk,sigma,u,v,salt);
            if (hqc_kem_decaps(dec,sk,ct) || memcmp(dec,expected,32)) return 25;
            sha3_256_inc_absorb(&transcript,dec,32);
        }
    }
    sha3_256_inc_finalize(digest,&transcript);
    printf("{\"keys\":10,\"exchanges\":30,\"fallback_checks\":30,\"transcript_sha3_256\":\"");
    for (unsigned i=0;i<32;i++) printf("%02x",digest[i]);
    printf("\"}\n");
    return 0;
}

int main(int argc,char **argv) {
    if (argc==2 && !strcmp(argv[1],"codec")) return codec();
    if (argc!=1) return 1;
    return kem();
}
