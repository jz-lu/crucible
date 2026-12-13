/* Exact quaternion norm sampler. A residual must pass a deterministic
 * Cornacchia test. Primality of the residual is neither used nor asserted.
 * Failed candidates consume their coins. The cap applies to the entire call.
 */
#ifndef CRUCIBLE_QFESTA_NORM
#define CRUCIBLE_QFESTA_NORM
#include "qfesta_coins.h"

#define QTRY(call) do { if (!(call)) { job->error=true; goto done; } } while (0)
#define QNUM(v) BIGNUM *v=BN_CTX_get(ctx); QTRY(v)
static bool bn_w(BIGNUM *out,W a) {
    uint8_t s[8*Q_LIMBS];
    putwbe(s,sizeof(s),a);
    return BN_bin2bn(s,sizeof(s),out)!=NULL;
}
static W w_bn(const BIGNUM *a) {
    uint8_t s[8*Q_LIMBS];
    if (BN_bn2binpad(a,s,sizeof(s))!=(int)sizeof(s)) {
        job->error=true;
        return smallw(0);
    }
    W t=getwbe(s,sizeof(s));
    return BN_is_negative(a) ? wminus(smallw(0),t) : t;
}
static bool isqrt_bn(BIGNUM *root,const BIGNUM *v) {
    BN_CTX *ctx=job->bn;
    if (BN_is_zero(v)) { BN_zero(root); return true; }
    bool ok=false;
    BN_CTX_start(ctx);
    QNUM(a); QNUM(b);
    QTRY(!BN_is_negative(v) && BN_one(a) && BN_lshift(a,a,(BN_num_bits(v)+1)/2));
    for (int j=0; j<32; ++j) {
        QTRY(BN_div(b,NULL,v,a,ctx) && BN_add(b,b,a) && BN_rshift1(b,b));
        if (BN_cmp(b,a)>=0) {
            QTRY(BN_copy(root,a));
            ok=true;
            break;
        }
        QTRY(BN_copy(a,b));
    }
    if (!ok) job->error=true;
done:
    BN_CTX_end(ctx);
    return ok;
}
static bool interval(Coins *s,BIGNUM *v,const BIGNUM *square) {
    BN_CTX *ctx=job->bn;
    bool ok=false;
    BN_CTX_start(ctx);
    QNUM(z);
    QTRY(isqrt_bn(z,square));
    W r=w_bn(z),count=wplus(wplus(r,r),smallw(1));
    W a=below(s,count);
    if (job->invalid || job->error) goto done;
    QTRY(bn_w(v,a) && BN_sub(v,v,z));
    ok=true;
done:
    BN_CTX_end(ctx);
    return ok;
}
static bool cornacchia(const BIGNUM *n,BIGNUM *x,BIGNUM *y) {
    if (BN_is_word(n,2)) return BN_one(x) && BN_one(y);
    if (!BN_is_bit_set(n,0) || BN_is_bit_set(n,1)) return false;
    bool ok=false;
    BN_CTX *ctx=job->bn;
    BN_CTX_start(ctx);
    QNUM(a); QNUM(b); QNUM(c); QNUM(e); QNUM(s);
    QTRY(BN_copy(a,n) && BN_copy(e,n) && BN_rshift(e,e,2));
    int j;
    for (j=2; j<=257; ++j) {
        QTRY(BN_set_word(s,(BN_ULONG)j));
        int v=BN_kronecker(s,n,ctx);
        QTRY(v!=-2);
        if (v==-1) break;
    }
    if (j>257) goto done;
    QTRY(BN_mod_exp(b,s,e,n,ctx) && BN_mod_sqr(c,b,n,ctx) && BN_add_word(c,1));
    if (BN_cmp(c,n)) goto done;
    QTRY(BN_sub(c,n,b));
    if (BN_cmp(c,b)<0) QTRY(BN_copy(b,c));
    int bound=2*BN_num_bits(n)+2;
    for (int step=0; step<bound; ++step) {
        QTRY(BN_sqr(c,b,ctx));
        if (BN_cmp(c,n)<=0) {
            QTRY(BN_copy(x,b) && BN_sub(s,n,c) && isqrt_bn(y,s) && BN_sqr(c,y,ctx));
            ok=BN_cmp(c,s)==0;
            break;
        }
        QTRY(BN_mod(c,a,b,ctx) && BN_copy(a,b) && BN_copy(b,c));
    }
done:
    BN_CTX_end(ctx);
    return ok;
}
static bool rotate_factor(Coins *s,BIGNUM *x,BIGNUM *y,const BIGNUM *m) {
    bool ok=false;
    BN_CTX *ctx=job->bn;
    BN_CTX_start(ctx);
    QNUM(a); QNUM(b); QNUM(c); QNUM(d); QNUM(t);
    if (!cornacchia(m,a,b)) goto done;
    Word v=draw(s,3).w[0];
    if (v&1) { BIGNUM *z=a; a=b; b=z; }
    BN_set_negative(a,(v&2)!=0);
    BN_set_negative(b,(v&4)!=0);
    QTRY(BN_mul(c,x,a,ctx) && BN_mul(t,y,b,ctx) && BN_sub(c,c,t));
    QTRY(BN_mul(d,x,b,ctx) && BN_mul(t,y,a,ctx) && BN_add(y,d,t) && BN_copy(x,c));
    ok=!job->error;
done:
    BN_CTX_end(ctx);
    return ok;
}
static const int primes100[]={
    2,3,5,7,11,13,17,19,23,29,31,37,41,43,47,53,59,61,67,71,73,79,83,89,97,
    101,103,107,109,113,127,131,137,139,149,151,157,163,167,173,179,181,191,
    193,197,199,211,223,227,229,233,239,241,251,257,263,269,271,277,281,283,
    293,307,311,313,317,331,337,347,349,353,359,367,373,379,383,389,397,401,
    409,419,421,431,433,439,443,449,457,461,463,467,479,487,491,499,503,509,
    521,523,541
};
static bool two_squares(Coins *s,const BIGNUM *v,BIGNUM *x,BIGNUM *y) {
    bool ok=false;
    BN_CTX *ctx=job->bn;
    BN_CTX_start(ctx);
    QNUM(m); QNUM(q); QNUM(u);
    QTRY(!BN_is_negative(v) && BN_copy(m,v) && BN_one(x));
    BN_zero(y);
    if (BN_is_zero(m)) { BN_zero(x); ok=true; goto done; }
    for (size_t j=0; j<sizeof(primes100)/sizeof(primes100[0]) && !BN_is_one(m); ++j) {
        BN_ULONG p=(BN_ULONG)primes100[j];
        int k=0;
        for (;;) {
            BN_ULONG r=BN_mod_word(m,p);
            QTRY(r!=(BN_ULONG)-1);
            if (r) break;
            QTRY(BN_div_word(m,p)==0);
            if ((++k&1)==0) QTRY(BN_mul_word(x,p) && BN_mul_word(y,p));
        }
        if (k&1) {
            QTRY(BN_set_word(q,p));
            if (!rotate_factor(s,x,y,q)) goto done;
        }
    }
    if (!BN_is_one(m) && !rotate_factor(s,x,y,m)) goto done;
    QTRY(BN_sqr(q,x,ctx) && BN_sqr(u,y,ctx) && BN_add(q,q,u) && BN_cmp(q,v)==0);
    ok=true;
done:
    BN_CTX_end(ctx);
    return ok;
}

/* Fixed trial count is used for independent, unconditioned calibration.
 * Normal key generation and encryption stop at the first success. */
static int sample_norm(Coins *s,W degree,W alpha[4],int limit,bool survey) {
    BN_CTX *ctx=job->bn;
    BN_CTX_start(ctx);
    int accepted=0;
    QNUM(p); QNUM(fourM); QNUM(u); QNUM(v); QNUM(z); QNUM(t);
    QNUM(x); QNUM(y); QNUM(a); QNUM(b); QNUM(c);
    QTRY(bn_w(p,QD->p) && bn_w(a,degree) && bn_w(b,ssub(smallw(0),degree)));
    QTRY(BN_mul(fourM,a,b,ctx) && BN_lshift(fourM,fourM,2) && BN_div(u,NULL,fourM,p,ctx));
    for (int i=0; i<limit && !job->error && !job->invalid; ++i) {
        QCOUNT(norm[weq(degree,QD->D)]);
        if (!interval(s,z,u)) break;
        QTRY(BN_sqr(a,z,ctx) && BN_sub(v,u,a));
        if (!interval(s,t,v)) break;
        QTRY(BN_sqr(b,t,ctx) && BN_add(c,a,b) && BN_mul(a,c,p,ctx) && BN_sub(v,fourM,a));
        if (!two_squares(s,v,x,y)) continue;
        if (BN_is_odd(x)!=BN_is_odd(t) || BN_is_odd(y)!=BN_is_odd(z)) continue;
        QTRY(BN_sub(x,x,t) && BN_sub(y,y,z) && BN_rshift1(x,x) && BN_rshift1(y,y));
        alpha[0]=low(w_bn(x),QD->e);
        alpha[1]=low(w_bn(y),QD->e);
        alpha[2]=low(w_bn(z),QD->e);
        alpha[3]=low(w_bn(t),QD->e);
        ++accepted;
        if (!survey) break;
    }
done:
    BN_CTX_end(ctx);
    return accepted;
}
static bool representation(Coins *s,W degree,W alpha[4]) {
    return sample_norm(s,degree,alpha,Q_NORM_CAP,false)==1 && !job->error && !job->invalid;
}
#undef QNUM
#undef QTRY
#endif
