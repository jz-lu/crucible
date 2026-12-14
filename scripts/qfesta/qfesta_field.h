/* Finite arithmetic for the QFESTA split-chain research KEM.
 * Variable time. The scalar ring is Z/(2^e). A field element is (u + v i),
 * i^2 = -1. Each Fp component is in Montgomery representation.
 */
#ifndef CRUCIBLE_QFESTA_FIELD
#define CRUCIBLE_QFESTA_FIELD
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <openssl/bn.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/rand.h>

enum { Q_LIMBS = 7, Q_MAX_E = 390, Q_MAX_W = 50, Q_MAX_S = 49 };
typedef uint64_t Word;
typedef __uint128_t Wide;
typedef struct { Word w[Q_LIMBS]; } W;
typedef struct { W r, i; } F;
typedef struct { F x, y; bool inf; } Point;

typedef struct {
    int scale, e, b, f, n, fw, sw, pbits;
    Word m0;
    W p, R, R2, invexp, sqrtexp, cubelo, cubehi;
    W d, D, y3, y6, y9;
    F zeta;
    Point base[2];
    W action[3][2][2];
    uint8_t domain[32];
} Profile;

#include "qfesta_tables.h"

/* Each external call selects its read-only profile and a fresh operation.
 * No mutable key material is shared between calls or threads. */
typedef struct {
    const Profile *profile;
    bool invalid, error;
    BN_CTX *bn;
#ifdef QFESTA_INSTRUMENT
    unsigned graph, separate, glue, interior, shifted, single, lastpair, redirect, norm[2];
#endif
} Job;
static _Thread_local Job *job;
#define QD (job->profile)
#ifdef QFESTA_INSTRUMENT
#define QCOUNT(k) ((void)(++job->k))
#else
#define QCOUNT(k) ((void)0)
#endif

static W smallw(Word x) { return (W){{x}}; }
static int wbits(W x) {
    for (int j=Q_LIMBS-1; j>=0; --j) {
        if (x.w[j]) return 64*j + 64 - __builtin_clzll(x.w[j]);
    }
    return 0;
}
static int bit(W x,int j) { return (int)((x.w[j/64] >> (j%64)) & 1); }
static bool weq(W x,W y) { return memcmp(&x,&y,sizeof(W))==0; }
static bool wiszero(W x) { return weq(x,smallw(0)); }
static int wcmp(W a,W b) {
    for (int i=Q_LIMBS-1; i>=0; --i)
        if (a.w[i]!=b.w[i]) return a.w[i]>b.w[i] ? 1 : -1;
    return 0;
}
static W wplus(W a,W b) {
    Wide carry=0;
    for (int i=0; i<Q_LIMBS; ++i) {
        carry += (Wide)a.w[i]+b.w[i];
        a.w[i]=(Word)carry;
        carry >>= 64;
    }
    return a;
}
static W wminus(W a,W b) {
    Word borrow=0;
    for (int i=0; i<Q_LIMBS; ++i) {
        Wide t=(Wide)a.w[i]-b.w[i]-borrow;
        a.w[i]=(Word)t;
        borrow=(Word)(t>>127);
    }
    return a;
}
static W wshift(W a,int k) {
    W r={{0}};
    for (int i=k/64; i<Q_LIMBS; ++i) {
        r.w[i]=a.w[i-k/64]<<(k%64);
        if (k%64 && i>k/64) r.w[i]|=a.w[i-k/64-1]>>(64-k%64);
    }
    return r;
}
static W wdown(W a,int k) {
    W r={{0}};
    for (int i=0; i+k/64<Q_LIMBS; ++i) {
        r.w[i]=a.w[i+k/64]>>(k%64);
        if (k%64 && i+k/64+1<Q_LIMBS) r.w[i]|=a.w[i+k/64+1]<<(64-k%64);
    }
    return r;
}
static W low(W x,int bits) {
    if (bits%64) x.w[bits/64] &= (UINT64_C(1)<<(bits%64))-1;
    for (int i=(bits+63)/64; i<Q_LIMBS; ++i) x.w[i]=0;
    return x;
}
static W smul(W x,W y) {
    W r={{0}};
    for (int i=0; i<Q_LIMBS; ++i) {
        Wide z=0;
        for (int j=0; i+j<Q_LIMBS; ++j) {
            z += (Wide)x.w[i]*y.w[j]+r.w[i+j];
            r.w[i+j]=(Word)z;
            z >>= 64;
        }
    }
    return low(r,QD->e);
}
static W sadd(W x,W y) { return low(wplus(x,y),QD->e); }
static W ssub(W x,W y) { return low(wminus(x,y),QD->e); }
static W sinv(W x) {
    if (!bit(x,0)) job->invalid=true;
    W z=smallw(1);
    for (int k=1; k<QD->e; k*=2) z=smul(z,ssub(smallw(2),smul(x,z)));
    return z;
}
static void putwbe(uint8_t *s,int n,W x) {
    for (int i=0; i<n; ++i) s[n-1-i]=(uint8_t)(x.w[i/8]>>(8*(i%8)));
}
static W getwbe(const uint8_t *s,int n) {
    W x={{0}};
    for (int i=0; i<n; ++i) x.w[i/8]|=(Word)s[n-1-i]<<(8*(i%8));
    return x;
}
static W padd(W x,W y) {
    W r=wplus(x,y);
    return wcmp(r,QD->p)<0 ? r : wminus(r,QD->p);
}
static W psub(W x,W y) {
    W r=wminus(x,y);
    return wcmp(x,y)<0 ? wplus(r,QD->p) : r;
}

/* Coarsely integrated operand scanning. Every admitted modulus has at least
 * one spare high bit. Thus 2p < R and a single subtraction suffices. */
static inline W mont_n(W x,W y,const Profile *q,int n) {
    Word t[Q_LIMBS+2]={0};
    W z={{0}};
    for (int j=0; j<n; ++j) {
        Wide a=0;
        for (int i=0; i<n; ++i) {
            a+=(Wide)x.w[i]*y.w[j]+t[i];
            t[i]=(Word)a;
            a>>=64;
        }
        a+=t[n];
        t[n]=(Word)a;
        t[n+1]=(Word)(a>>64);
        Word m=t[0]*q->m0;
        a=((Wide)m*q->p.w[0]+t[0])>>64;
        for (int i=1; i<n; ++i) {
            a+=(Wide)m*q->p.w[i]+t[i];
            t[i-1]=(Word)a;
            a>>=64;
        }
        a+=t[n];
        t[n-1]=(Word)a;
        t[n]=t[n+1]+(Word)(a>>64);
    }
    for (int i=0; i<n; ++i) z.w[i]=t[i];
    return wcmp(z,q->p)<0 ? z : wminus(z,q->p);
}
static W pmul(W a,W b) {
    const Profile *q=QD;
    switch(q->n) {
        case 1: return mont_n(a,b,q,1);
        case 2: return mont_n(a,b,q,2);
        case 3: return mont_n(a,b,q,3);
        case 4: return mont_n(a,b,q,4);
        case 5: return mont_n(a,b,q,5);
        case 6: return mont_n(a,b,q,6);
        default:return mont_n(a,b,q,7);
    }
}
static W raw(W x) { return pmul(x,smallw(1)); }
static W pload(W x) { return pmul(x,QD->R2); }
static W psq(W x) { return pmul(x,x); }
static W phalf(W x) { return wdown(bit(x,0)?wplus(x,QD->p):x,1); }
static W ppow(W a,W k) {
    W t=QD->R;
    for (int j=wbits(k)-1; j>=0; --j) {
        t=psq(t);
        if (bit(k,j)) t=pmul(t,a);
    }
    return t;
}
static W pinv(W a) {
    if (wiszero(a)) job->invalid=true;
    return ppow(a,QD->invexp);
}
static bool proot(W x,W *r) {
    *r=ppow(x,QD->sqrtexp);
    return weq(psq(*r),x);
}
static F fzero(void) { return (F){0}; }
static F one(void) { F r=fzero(); r.r=QD->R; return r; }
static F fi(void) { F r=fzero(); r.i=QD->R; return r; }
static F scalar(Word k) { F r=fzero(); r.r=pload(smallw(k)); return r; }
static bool same(F a,F b) { return weq(a.r,b.r) && weq(a.i,b.i); }
static bool zero(F a) { return wiszero(a.r) && wiszero(a.i); }
static F add(F a,F b) { return (F){padd(a.r,b.r),padd(a.i,b.i)}; }
static F sub(F a,F b) { return (F){psub(a.r,b.r),psub(a.i,b.i)}; }
static F neg(F a) { return sub(fzero(),a); }
static F dbl(F a) { return add(a,a); }
static F triple(F a) { return add(dbl(a),a); }
static F half(F a) { return (F){phalf(a.r),phalf(a.i)}; }
static F conjq(F a) { return (F){a.r,psub(smallw(0),a.i)}; }
static W norm(F a) { return padd(psq(a.r),psq(a.i)); }
static F mul(F a,F b) {
    W u=pmul(a.r,b.r),v=pmul(a.i,b.i);
    return (F){psub(u,v),psub(pmul(padd(a.r,a.i),padd(b.r,b.i)),padd(u,v))};
}
static F sq(F a) {
    return (F){pmul(padd(a.r,a.i),psub(a.r,a.i)),pmul(padd(a.r,a.r),a.i)};
}
static F inv(F a) {
    W z=pinv(norm(a));
    return (F){pmul(a.r,z),psub(smallw(0),pmul(a.i,z))};
}
static F quot(F a,F b) { return mul(a,inv(b)); }
static F fpow(F a,W k) {
    F z=one();
    for (int j=wbits(k)-1; j>=0; --j) {
        z=sq(z);
        if (bit(k,j)) z=mul(z,a);
    }
    return z;
}
static bool upper(F a) {
    W r=raw(wiszero(a.r)?a.i:a.r);
    return wcmp(wplus(r,r),QD->p)>0;
}
static bool root(F a,F *out) {
    F r=fzero();
    if (wiszero(a.i)) {
        if (!proot(a.r,&r.r)) {
            r.r=smallw(0);
            if (!proot(psub(smallw(0),a.r),&r.i)) return false;
        }
    } else {
        W s;
        if (!proot(norm(a),&s)) return false;
        if (!proot(phalf(padd(a.r,s)),&r.r) && !proot(phalf(psub(a.r,s)),&r.r))
            return false;
        r.i=pmul(phalf(a.i),pinv(r.r));
    }
    if (!same(sq(r),a)) return false;
    *out=upper(r) ? neg(r) : r;
    return true;
}
static F must_root(F a) {
    F r=fzero();
    if (!root(a,&r)) job->invalid=true;
    return r;
}
/* a^((3^-1) mod ((p^2-1)/3)), decomposed in base p. */
static F cube_root(F a) {
    F table[4]={one(),a,conjq(a),(F){.r=norm(a)}};
    F z=one();
    for (int i=QD->pbits-1; i>=0; --i)
        z=mul(sq(z),table[bit(QD->cubelo,i)+2*bit(QD->cubehi,i)]);
    if (!same(mul(sq(z),z),a)) job->invalid=true;
    return z;
}
static void putf(uint8_t *buf,F x) {
    putwbe(buf,QD->fw,raw(x.r));
    putwbe(buf+QD->fw,QD->fw,raw(x.i));
}
static F getf(const uint8_t *buf) {
    W a=getwbe(buf,QD->fw), b=getwbe(buf+QD->fw,QD->fw);
    if (wcmp(a,QD->p)>=0 || wcmp(b,QD->p)>=0) {
        job->invalid=true;
        return fzero();
    }
    return (F){pload(a),pload(b)};
}
#endif
