/* Bounded coin streams for the versioned research profile. No PRNG state
 * is shared with Sage, OpenSSL field arithmetic or other KEM invocations. */
#ifndef CRUCIBLE_QFESTA_COINS
#define CRUCIBLE_QFESTA_COINS
#include "qfesta_curve.h"

enum { SEED_BYTES=64, KEY_BYTES=49, BLOCK_BYTES=512,
       Q_KEYGEN=1, Q_ENCRYPT=2, Q_BASIS=3, Q_KEY=4, Q_REJECT=5,
       Q_UNIFORM_CAP=256, Q_POINT_CAP=1024, Q_NORM_CAP=1<<21 };

typedef struct { const uint8_t *p; size_t n; } Piece;
typedef struct {
    Piece input[3];
    int tag;
    uint64_t next;
    size_t used;
    uint8_t buf[BLOCK_BYTES];
} Coins;

static Piece part(const uint8_t *p,size_t n) { return (Piece){p,n}; }
static Coins tape(int tag,Piece a,Piece b,Piece c) {
    return (Coins){.input={a,b,c},.tag=tag,.used=BLOCK_BYTES};
}
static Coins source(int tag,Piece a) {
    return tape(tag,a,(Piece){0},(Piece){0});
}
static bool refill(Coins *s) {
    static const uint8_t label[]="Crucible/QFESTA-Split/v1";
    uint8_t tag=(uint8_t)s->tag,bytes[8];
    EVP_MD_CTX *ctx=EVP_MD_CTX_new();
    bool ok=ctx && EVP_DigestInit_ex(ctx,EVP_shake256(),NULL)==1 &&
        EVP_DigestUpdate(ctx,label,sizeof(label))==1 &&
        EVP_DigestUpdate(ctx,QD->domain,sizeof(QD->domain))==1 &&
        EVP_DigestUpdate(ctx,&tag,1)==1;
    for (int i=0; ok && i<3; ++i) {
        putwbe(bytes,8,smallw(s->input[i].n));
        ok=EVP_DigestUpdate(ctx,bytes,8)==1;
        if (ok && s->input[i].n) ok=EVP_DigestUpdate(ctx,s->input[i].p,s->input[i].n)==1;
    }
    putwbe(bytes,8,smallw(s->next++));
    ok=ok && s->next && EVP_DigestUpdate(ctx,bytes,8)==1 &&
       EVP_DigestFinalXOF(ctx,s->buf,BLOCK_BYTES)==1;
    EVP_MD_CTX_free(ctx);
    s->used=0;
    if (!ok) job->error=true;
    return ok;
}
static bool consume(Coins *s,uint8_t *out,size_t n) {
    if (job->error || job->invalid) return false;
    while (n) {
        if (s->used==BLOCK_BYTES && !refill(s)) return false;
        size_t k=BLOCK_BYTES-s->used;
        if (k>n) k=n;
        memcpy(out,s->buf+s->used,k);
        s->used+=k;
        out+=k;
        n-=k;
    }
    return true;
}
static W draw(Coins *s,int bits) {
    uint8_t buf[Q_LIMBS*8];
    int n=(bits+7)/8;
    if (n<0 || n>(int)sizeof(buf) || !consume(s,buf,(size_t)n)) {
        job->error=true;
        return smallw(0);
    }
    return low(getwbe(buf,n),bits);
}
static W below(Coins *s,W lim) {
    int bits=wbits(wminus(lim,smallw(1)));
    for (int j=0; j<Q_UNIFORM_CAP && !job->error; ++j) {
        W v=draw(s,bits);
        if (wcmp(v,lim)<0) return v;
    }
    job->invalid=true;
    return smallw(0);
}
/* One slot for each signed, finite point. Infinity can never pass the
 * projection test. Draw the sign even when there is no square root. */
static bool sample_point(Coins *s,F A,bool three,Point *P,Point *top) {
    for (int j=0; j<Q_POINT_CAP && !job->error && !job->invalid; ++j) {
        W x0=below(s,QD->p);
        W x1=below(s,QD->p);
        int sign=bit(draw(s,1),0);
        F x={pload(x0),pload(x1)},y;
        if (!root(rhs(A,x),&y) || (sign && zero(y))) continue;
        Point R=finitept(x,sign ? neg(y) : y);
        if (three) {
            R=times2(A,timesw(A,R,smallw(QD->f)),QD->e);
            if (R.inf) continue;
            if (!equalpt(plus(A,R,R),opposite(R))) break;
        } else {
            R=timesw(A,R,smallw(3*QD->f));
            Point t=times2(A,R,QD->e-1);
            if (t.inf || equalpt(t,*top)) continue;
            if (!zero(t.y)) break;
            *top=t;
        }
        *P=R;
        return true;
    }
    job->invalid=true;
    return false;
}
static bool canonical_basis(F A,Mark *B) {
    if (same(sq(A),scalar(4))) return false;
    uint8_t buf[2*Q_MAX_W];
    putf(buf,A);
    Coins s=source(Q_BASIS,part(buf,2*QD->fw));
    Point top=infinity();
    B->A=A;
    return sample_point(&s,A,false,&B->P,&top) && sample_point(&s,A,false,&B->Q,&top);
}
#endif
