/* CSIDH-KEM research implementation. Variable time, for isolated test
 * instances only. Curve and validation conventions follow Castryck et al.,
 * CSIDH, sections 4-8. The oracle and distribution are defined in the
 * construction specification. No participant keys or test tapes are embedded.
 */
#include "ce_kem.h"
#include <openssl/bn.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

enum { MIN_N = 11, MAX_N = 74, MAX_BYTES = 64, KEY_BYTES = 32,
       VALIDATION_LIMIT = 64, ACTION_ATTEMPTS = 2, COORDINATE_LIMIT = 32 };

/* p = 4 times the first n-1 odd primes times the selected final prime,
 * minus one. Test code independently checks minimality and primality. */
static const unsigned short prefix[MAX_N-1] = {
    3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41,
    43, 47, 53, 59, 61, 67, 71, 73, 79, 83, 89, 97,
    101, 103, 107, 109, 113, 127, 131, 137, 139, 149, 151, 157,
    163, 167, 173, 179, 181, 191, 193, 197, 199, 211, 223, 227,
    229, 233, 239, 241, 251, 257, 263, 269, 271, 277, 281, 283,
    293, 307, 311, 313, 317, 331, 337, 347, 349, 353, 359, 367,
    373
};
static const unsigned short final_prime[MAX_N-MIN_N+1] = {
    37, 59, 61, 97, 67, 97, 179, 97, 71, 179, 79, 97,
    227, 199, 103, 149, 181, 113, 113, 263, 163, 179, 467, 269,
    233, 251, 173, 197, 191, 277, 271, 233, 569, 347, 229, 269,
    313, 257, 569, 1069, 311, 307, 661, 331, 311, 457, 389, 331,
    563, 397, 359, 547, 317, 331, 577, 691, 431, 743, 379, 433,
    751, 443, 563, 587
};

typedef struct {
    unsigned n, width, ell[MAX_N];
    BIGNUM *prime, *order, *one, *quarter, *hasse_square;
    BN_MONT_CTX *mont;
} Domain;

typedef struct {
    const Domain *domain;
    BN_CTX *ctx;
} Work;
typedef struct { BIGNUM *x, *z; } Point;

#define CHECK(x) do { if (!(x)) goto done; } while (0)
#define TEMP(v) BIGNUM *v = BN_CTX_get(w->ctx); CHECK(v)
#define POINT(v) Point v = {BN_CTX_get(w->ctx), BN_CTX_get(w->ctx)}; CHECK(v.x && v.z)
#define ADD(a,b,c) CHECK(BN_mod_add_quick((a),(b),(c),w->domain->prime))
#define SUB(a,b,c) CHECK(BN_mod_sub_quick((a),(b),(c),w->domain->prime))
#define MUL(a,b,c) CHECK(BN_mod_mul_montgomery((a),(b),(c),w->domain->mont,w->ctx))
#define COPY(a,b) CHECK(BN_copy((a),(b)) != NULL)
#define COPY_POINT(a,b) do { COPY((a).x,(b).x); COPY((a).z,(b).z); } while (0)

void ce_close(void *state) {
    Domain *d = state;
    if (!d) return;
    BN_free(d->prime); BN_free(d->order); BN_free(d->one);
    BN_free(d->quarter); BN_free(d->hasse_square);
    BN_MONT_CTX_free(d->mont);
    free(d);
}

int ce_open(const ce_config *config, void **state) {
    if (!state || !config) return CE_ERROR;
    *state = NULL;
    if (config->parameter_count != 1 || !config->parameters ||
        !config->parameters[0].name || !config->parameters[0].type ||
        strcmp(config->parameters[0].type, "integer") != 0) return CE_UNSUPPORTED;
    const char *label = ce_param(config, "n");
    if (!label || label[0] < '1' || label[0] > '7' ||
        label[1] < '0' || label[1] > '9' || label[2]) return CE_UNSUPPORTED;
    unsigned n = 10U * (unsigned)(label[0]-'0') + (unsigned)(label[1]-'0');
    if (n < MIN_N || n > MAX_N) return CE_UNSUPPORTED;
    int rc = CE_ERROR;
    Domain *d = calloc(1, sizeof(*d));
    BN_CTX *ctx = BN_CTX_new();
    CHECK(d && ctx);
    d->n = n;
    d->prime = BN_new(); d->order = BN_new(); d->mont = BN_MONT_CTX_new();
    d->one = BN_new(); d->quarter = BN_new(); d->hasse_square = BN_new();
    CHECK(d->prime && d->order && d->mont && d->one && d->quarter && d->hasse_square);
    CHECK(BN_set_word(d->order, 4));
    for (unsigned i = 0; i < n; ++i) {
        d->ell[i] = i+1 == n ? final_prime[n-MIN_N] : prefix[i];
        CHECK(BN_mul_word(d->order, d->ell[i]));
    }
    COPY(d->prime, d->order);
    CHECK(BN_sub_word(d->prime, 1));
    CHECK(BN_lshift(d->hasse_square, d->prime, 4));
    CHECK(BN_MONT_CTX_set(d->mont, d->prime, ctx));
    CHECK(BN_to_montgomery(d->one, BN_value_one(), d->mont, ctx));
    /* Since 4 divides p+1, (p+1)/4 represents the inverse of 4. */
    CHECK(BN_rshift(d->quarter, d->order, 2));
    CHECK(BN_to_montgomery(d->quarter, d->quarter, d->mont, ctx));
    d->width = (unsigned)BN_num_bytes(d->prime);
    CHECK(d->width <= MAX_BYTES);
    if (config->capacities[0] != d->width || config->capacities[1] != n + d->width ||
        config->capacities[2] != d->width || config->capacities[3] != KEY_BYTES) {
        rc = CE_CAPACITY; goto done;
    }
    *state = d; d = NULL; rc = CE_OK;
done:
    BN_CTX_free(ctx); ce_close(d);
    return rc;
}

int ce_self_test(const ce_config *config) {
    (void)config;
    return CE_UNSUPPORTED;
}

/* All field coordinates, including A and (A+2)/4, are in Montgomery
 * representation. Scalar exponents and point orders use ordinary integers.
 * Both arithmetic primitives allow the result to alias a moving point. */
static int double_point(Work *w, Point out, Point p, const BIGNUM *a24) {
    int ok = 0;
    BN_CTX_start(w->ctx);
    TEMP(plus); TEMP(minus); TEMP(delta);
    ADD(plus, p.x, p.z); SUB(minus, p.x, p.z);
    MUL(plus, plus, plus); MUL(minus, minus, minus);
    SUB(delta, plus, minus);
    MUL(out.x, plus, minus);
    MUL(out.z, a24, delta); ADD(out.z, out.z, minus); MUL(out.z, out.z, delta);
    ok = 1;
done:
    BN_CTX_end(w->ctx); return ok;
}

static int add_point(Work *w, Point out, Point p, Point q, Point difference) {
    int ok = 0;
    BN_CTX_start(w->ctx);
    TEMP(a); TEMP(b); TEMP(t);
    ADD(a, p.x, p.z); SUB(t, q.x, q.z); MUL(a, a, t);
    SUB(b, p.x, p.z); ADD(t, q.x, q.z); MUL(b, b, t);
    ADD(t, a, b); SUB(b, a, b);
    MUL(t, t, t); MUL(b, b, b);
    MUL(out.x, difference.z, t); MUL(out.z, difference.x, b);
    ok = 1;
done:
    BN_CTX_end(w->ctx); return ok;
}

static int multiply(Work *w, Point out, Point p, const BIGNUM *k, const BIGNUM *a24) {
    int ok = 0;
    BN_CTX_start(w->ctx);
    POINT(left); POINT(right);
    COPY(left.x, w->domain->one); BN_zero(left.z);
    if (!BN_is_zero(p.z)) {
        COPY_POINT(right, p);
        for (int bit = BN_num_bits(k)-1; bit >= 0; --bit) {
            if (BN_is_bit_set(k, bit)) {
                CHECK(add_point(w, left, left, right, p));
                CHECK(double_point(w, right, right, a24));
            } else {
                CHECK(add_point(w, right, left, right, p));
                CHECK(double_point(w, left, left, a24));
            }
        }
    }
    COPY_POINT(out, left); ok = 1;
done:
    BN_CTX_end(w->ctx); return ok;
}

static int update_a24(Work *w, BIGNUM *a24, const BIGNUM *a) {
    const Domain *d = w->domain;
    return BN_mod_add_quick(a24, d->one, d->one, d->prime) &&
           BN_mod_add_quick(a24, a24, a, d->prime) &&
           BN_mod_mul_montgomery(a24, a24, d->quarter, d->mont, w->ctx);
}


/* Evaluate an odd-degree isogeny at the remaining point and on its curve.
 * Over the positive half of the kernel, accumulate P = product(X),
 * T = product(X Z), S/T = sum(x - 1/x). Thus (P^2/T)^2 is the
 * factor multiplying A - 6 S/T. This costs just one field inversion. */
static int quotient(Work *w, BIGNUM *a, BIGNUM *a24,
                    Point kernel, unsigned ell, Point q) {
    int ok = 0;
    const Domain *d = w->domain;
    BN_CTX_start(w->ctx);
    POINT(prev); POINT(cur); POINT(next);
    TEMP(product); TEMP(sum); TEMP(t); TEMP(numerator); TEMP(denominator);
    TEMP(u); TEMP(v); TEMP(xz); TEMP(inv);
    COPY_POINT(cur, kernel);
    COPY(product, d->one); COPY(t, d->one); BN_zero(sum);
    COPY(numerator, d->one); COPY(denominator, d->one);
    unsigned half = (ell-1)/2;
    for (unsigned j = 1; j <= half; ++j) {
        CHECK(!BN_is_zero(cur.x) && !BN_is_zero(cur.z));
        MUL(product, product, cur.x);
        MUL(xz, cur.x, cur.z);
        ADD(u, cur.x, cur.z); SUB(v, cur.x, cur.z);
        MUL(u, u, v); MUL(u, u, t);
        MUL(sum, sum, xz); ADD(sum, sum, u); MUL(t, t, xz);

        MUL(u, q.x, cur.x); MUL(v, q.z, cur.z); SUB(u, u, v);
        MUL(numerator, numerator, u);
        MUL(u, q.x, cur.z); MUL(v, q.z, cur.x); SUB(u, u, v);
        MUL(denominator, denominator, u);
        if (j == half) break;
        if (j == 1) {
            CHECK(double_point(w, next, cur, a24));
        } else {
            CHECK(add_point(w, next, cur, kernel, prev));
        }
        Point spare = prev;
        prev = cur; cur = next; next = spare;
    }
    CHECK(BN_from_montgomery(u, t, d->mont, w->ctx));
    CHECK(BN_mod_inverse(inv, u, d->prime, w->ctx));
    CHECK(BN_to_montgomery(inv, inv, d->mont, w->ctx));
    MUL(product, product, product);
    MUL(product, product, inv);
    MUL(product, product, product);
    MUL(sum, sum, inv);
    ADD(u, sum, sum); ADD(u, u, sum); ADD(u, u, u);
    SUB(a, a, u); MUL(a, a, product);
    CHECK(update_a24(w, a24, a));
    MUL(numerator, numerator, numerator); MUL(q.x, q.x, numerator);
    MUL(denominator, denominator, denominator); MUL(q.z, q.z, denominator);
    CHECK(!BN_is_zero(q.x) || !BN_is_zero(q.z));
    ok = 1;
done:
    BN_CTX_end(w->ctx); return ok;
}

/* The fixed-width draw is part of the profile. A sign of zero skips
 * the line entirely. The sign distinguishes the curve from its twist. */
static int draw(Work *w, Point p, const BIGNUM *a, int *sign) {
    int ok = 0;
    const Domain *d = w->domain;
    unsigned char bytes[MAX_BYTES+16];
    int length = (int)d->width+16;
    BN_CTX_start(w->ctx);
    TEMP(t); TEMP(x);
    CHECK(RAND_priv_bytes(bytes, length) == 1);
    CHECK(BN_lebin2bn(bytes, length, t));
    CHECK(BN_nnmod(x, t, d->prime, w->ctx));
    CHECK(BN_to_montgomery(p.x, x, d->mont, w->ctx));
    COPY(p.z, d->one);
    ADD(t, p.x, a); MUL(t, t, p.x); ADD(t, t, d->one); MUL(t, t, p.x);
    CHECK(BN_from_montgomery(x, t, d->mont, w->ctx));
    *sign = BN_kronecker(x, d->prime, w->ctx);
    ok = *sign >= -1 && *sign <= 1;
done:
    OPENSSL_cleanse(bytes, sizeof(bytes));
    BN_CTX_end(w->ctx); return ok;
}

/* An exhausted draw budget is different from malformed input and from
 * allocation, randomness, or arithmetic failure. Only exhaustion retries. */
enum { ACTION_FAILED, ACTION_DONE, ACTION_EXHAUSTED };

static int action_once(Work *w, BIGNUM *out, const BIGNUM *in, const int *secret) {
    int rc = ACTION_FAILED;
    int e[MAX_N] = {0};
    const Domain *d = w->domain;
    unsigned left = 0;
    for (unsigned i = 0; i < d->n; ++i) {
        e[i] = secret[i]; left += (unsigned)abs(e[i]);
    }
    const unsigned limit = 64*(left + d->n);
    BN_CTX_start(w->ctx);
    TEMP(a); TEMP(a24); TEMP(k); TEMP(cofactor);
    POINT(p); POINT(q); POINT(r);
    COPY(a, in); CHECK(update_a24(w, a24, a));
    for (unsigned it = 0; left && it < limit; ++it) {
        int sign;
        CHECK(draw(w, p, a, &sign));
        if (sign == 0) continue;
        CHECK(BN_one(k));
        for (unsigned i = 0; i < d->n; ++i)
            if (e[i]*sign > 0) CHECK(BN_mul_word(k, d->ell[i]));
        if (BN_is_one(k)) continue;
        CHECK(BN_div(cofactor, NULL, d->order, k, w->ctx));
        CHECK(multiply(w, q, p, cofactor, a24));
        for (unsigned i = 0; i < d->n && !BN_is_zero(q.z); ++i) {
            if (e[i]*sign <= 0) continue;
            CHECK(BN_div_word(k, d->ell[i]) == 0);
            CHECK(multiply(w, r, q, k, a24));
            if (BN_is_zero(r.z)) continue;
            CHECK(quotient(w, a, a24, r, d->ell[i], q));
            e[i] -= sign; --left;
        }
    }
    if (left) { rc = ACTION_EXHAUSTED; goto done; }
    COPY(out, a); rc = ACTION_DONE;
done:
    OPENSSL_cleanse(e, sizeof(e));
    BN_CTX_end(w->ctx); return rc;
}

static int action(Work *w, BIGNUM *out, const BIGNUM *in, const int *secret) {
    for (int attempt = 0; attempt < ACTION_ATTEMPTS; ++attempt) {
        int rc = action_once(w, out, in, secret);
        if (rc != ACTION_EXHAUSTED) return rc == ACTION_DONE;
    }
    return 0;
}

/* A certificate is for a single point. Never combine factors from two
 * different curve/twist draws. The threshold is an exact integer comparison. */
static int validate(Work *w, const BIGNUM *a) {
    int rc = CE_ERROR;
    const Domain *d = w->domain;
    BN_CTX_start(w->ctx);
    TEMP(a24); TEMP(factor); TEMP(cofactor); TEMP(order); TEMP(square);
    POINT(p); POINT(q); POINT(r);
    CHECK(update_a24(w, a24, a));
    for (int attempt = 0; attempt < VALIDATION_LIMIT; ++attempt) {
        int sign;
        CHECK(draw(w, p, a, &sign));
        if (!sign) continue;
        CHECK(BN_one(order));
        for (unsigned i = 0; i < d->n; ++i) {
            COPY(cofactor, d->order); CHECK(BN_div_word(cofactor, d->ell[i]) == 0);
            CHECK(multiply(w, q, p, cofactor, a24));
            if (BN_is_zero(q.z)) continue;
            if (BN_is_zero(q.x)) { rc = CE_REJECT; goto done; }
            CHECK(BN_set_word(factor, d->ell[i]));
            CHECK(multiply(w, r, q, factor, a24));
            if (!BN_is_zero(r.z)) { rc = CE_REJECT; goto done; }
            CHECK(BN_mul_word(order, d->ell[i]));
        }
        CHECK(BN_sqr(square, order, w->ctx));
        if (BN_cmp(square, d->hasse_square) > 0) { rc = CE_OK; break; }
    }
done:
    BN_CTX_end(w->ctx); return rc;
}

static int import_curve(Work *w, BIGNUM *a, ce_input input) {
    const Domain *d = w->domain;
    if (!input.data || input.length != d->width) return CE_REJECT;
    int rc = CE_ERROR;
    BN_CTX_start(w->ctx);
    TEMP(x); TEMP(two);
    CHECK(BN_lebin2bn(input.data, (int)input.length, x));
    if (BN_cmp(x, d->prime) >= 0) { rc = CE_REJECT; goto done; }
    CHECK(BN_to_montgomery(a, x, d->mont, w->ctx));
    ADD(two, d->one, d->one);
    ADD(x, a, two);
    rc = BN_cmp(a, two) == 0 || BN_is_zero(x) ? CE_REJECT : CE_OK;
done:
    BN_CTX_end(w->ctx); return rc;
}

static int export_curve(Work *w, unsigned char *out, const BIGNUM *a) {
    const Domain *d = w->domain;
    int ok = 0;
    BN_CTX_start(w->ctx);
    TEMP(x);
    CHECK(BN_from_montgomery(x, a, d->mont, w->ctx));
    CHECK(BN_bn2lebinpad(x, out, (int)d->width) == (int)d->width);
    ok = 1;
done:
    BN_CTX_end(w->ctx); return ok;
}

static int sample_secret(const Domain *d, int *secret) {
    unsigned char b = 0;
    int ok = 0;
    for (unsigned i = 0; i < d->n; ++i) {
        int j;
        for (j = 0; j < COORDINATE_LIMIT; ++j) {
            CHECK(RAND_priv_bytes(&b, 1) == 1);
            if (b < 253) break; /* 253 = 23 * 11 */
        }
        CHECK(j < COORDINATE_LIMIT);
        secret[i] = (int)(b % 11) - 5;
    }
    ok = 1;
done:
    OPENSSL_cleanse(&b, 1); return ok;
}

static int derive(Work *w, unsigned char *out, const unsigned char *pk,
                  const unsigned char *ct, const BIGNUM *shared) {
    static const unsigned char domain[] = "CRUCIBLE-CSIDH-KEM-v1";
    const Domain *d = w->domain;
    unsigned char input[sizeof(domain)-1+2+3*MAX_BYTES];
    size_t offset = sizeof(domain)-1;
    int ok = 0;
    unsigned int written = 0;
    memcpy(input, domain, offset);
    input[offset++] = 0;
    input[offset++] = (unsigned char)d->n;
    memcpy(input+offset, pk, d->width); offset += d->width;
    memcpy(input+offset, ct, d->width); offset += d->width;
    CHECK(export_curve(w, input+offset, shared));
    CHECK(EVP_Digest(input, offset+d->width, out, &written, EVP_sha3_256(), NULL));
    CHECK(written == KEY_BYTES);
    ok = 1;
done:
    OPENSSL_cleanse(input, sizeof(input)); return ok;
}

int ce_keygen(void *state, ce_buffer *pk, ce_buffer *sk) {
    if (!state || !pk || !sk) return CE_ERROR;
    const Domain *d = state;
    pk->length = sk->length = 0;
    if (!pk->data || !sk->data ||
        pk->capacity < d->width || sk->capacity < d->n+d->width) return CE_CAPACITY;
    int rc = CE_ERROR;
    int secret[MAX_N] = {0};
    Work workspace = {d, BN_CTX_secure_new()}, *w = &workspace;
    if (!w->ctx) return CE_ERROR;
    BN_CTX_start(w->ctx);
    TEMP(base); TEMP(a);
    BN_zero(base);
    CHECK(sample_secret(d, secret));
    CHECK(action(w, a, base, secret));
    CHECK(export_curve(w, pk->data, a));
    for (unsigned i = 0; i < d->n; ++i) sk->data[i] = (unsigned char)secret[i];
    memcpy(sk->data+d->n, pk->data, d->width);
    pk->length = d->width; sk->length = d->n+d->width;
    rc = CE_OK;
done:
    if (rc != CE_OK) {
        OPENSSL_cleanse(pk->data, d->width);
        OPENSSL_cleanse(sk->data, d->n+d->width);
    }
    OPENSSL_cleanse(secret, sizeof(secret));
    BN_CTX_end(w->ctx); BN_CTX_free(w->ctx); return rc;
}

int ce_encapsulate(void *state, ce_input pk, ce_buffer *ct, ce_buffer *key) {
    if (!state || !ct || !key) return CE_ERROR;
    const Domain *d = state;
    ct->length = key->length = 0;
    if (!ct->data || !key->data ||
        ct->capacity < d->width || key->capacity < KEY_BYTES) return CE_CAPACITY;
    int rc = CE_ERROR;
    int secret[MAX_N] = {0};
    Work workspace = {d, BN_CTX_secure_new()}, *w = &workspace;
    if (!w->ctx) return CE_ERROR;
    BN_CTX_start(w->ctx);
    TEMP(base); TEMP(a); TEMP(b); TEMP(z);
    BN_zero(base);
    rc = import_curve(w, a, pk);
    if (rc != CE_OK) goto done;
    rc = validate(w, a);
    if (rc != CE_OK) goto done;
    rc = CE_ERROR;
    CHECK(sample_secret(d, secret));
    CHECK(action(w, b, base, secret));
    CHECK(action(w, z, a, secret));
    CHECK(export_curve(w, ct->data, b));
    CHECK(derive(w, key->data, pk.data, ct->data, z));
    ct->length = d->width; key->length = KEY_BYTES;
    rc = CE_OK;
done:
    if (rc != CE_OK) {
        OPENSSL_cleanse(ct->data, d->width);
        OPENSSL_cleanse(key->data, KEY_BYTES);
    }
    OPENSSL_cleanse(secret, sizeof(secret));
    BN_CTX_end(w->ctx); BN_CTX_free(w->ctx); return rc;
}

int ce_decapsulate(void *state, ce_input sk, ce_input ct, ce_buffer *key) {
    if (!state || !key) return CE_ERROR;
    const Domain *d = state;
    key->length = 0;
    if (!key->data || key->capacity < KEY_BYTES) return CE_CAPACITY;
    if (!sk.data || sk.length != d->n+d->width) {
        OPENSSL_cleanse(key->data, KEY_BYTES);
        return CE_REJECT;
    }
    int rc = CE_ERROR;
    int secret[MAX_N] = {0};
    Work workspace = {d, BN_CTX_secure_new()}, *w = &workspace;
    if (!w->ctx) return CE_ERROR;
    BN_CTX_start(w->ctx);
    TEMP(a); TEMP(b); TEMP(z);
    const ce_input pk = {sk.data+d->n, d->width};
    rc = import_curve(w, a, pk);
    if (rc != CE_OK) goto done;
    for (unsigned i = 0; i < d->n; ++i) {
        unsigned char v = sk.data[i];
        if (v > 5 && v < 251) { rc = CE_REJECT; goto done; }
        secret[i] = v <= 5 ? (int)v : (int)v - 256;
    }
    rc = import_curve(w, b, ct);
    if (rc != CE_OK) goto done;
    rc = validate(w, b);
    if (rc != CE_OK) goto done;
    rc = CE_ERROR;
    CHECK(action(w, z, b, secret));
    CHECK(derive(w, key->data, pk.data, ct.data, z));
    key->length = KEY_BYTES;
    rc = CE_OK;
done:
    if (rc != CE_OK) OPENSSL_cleanse(key->data, KEY_BYTES);
    OPENSSL_cleanse(secret, sizeof(secret));
    BN_CTX_end(w->ctx); BN_CTX_free(w->ctx); return rc;
}
