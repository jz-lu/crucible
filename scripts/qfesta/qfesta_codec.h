/* Fixed-size, big-endian QFS1 records. A curve and two ordered points
 * use two field components and three scalars. The known pairing determines
 * the fourth coefficient over Z/(2^e). No hidden sign bit or trial decoding.
 */
#ifndef CRUCIBLE_QFESTA_CODEC
#define CRUCIBLE_QFESTA_CODEC
#include "qfesta_coins.h"

enum { HEADER=8, PUBLIC=1, CIPHER=2, PRIVATE=3,
       MAX_RECORD=2*Q_MAX_W + 3*Q_MAX_S, MAX_PK=HEADER+MAX_RECORD,
       MAX_CT=HEADER+2*MAX_RECORD, MAX_SK=HEADER+Q_MAX_S+KEY_BYTES+6*Q_MAX_W+MAX_PK };
static size_t recordlen(void) { return 2*QD->fw+3*QD->sw; }
static size_t pklen(void) { return HEADER+recordlen(); }
static size_t ctlen(void) { return HEADER+2*recordlen(); }
static size_t sklen(void) { return HEADER+QD->sw+KEY_BYTES+6*QD->fw+pklen(); }
static size_t msglen(void) { return (QD->e+5)/8; }
static void prefix(uint8_t *s,int kind) {
    s[0]='Q'; s[1]='F'; s[2]='S'; s[3]=1;
    s[4]=(uint8_t)kind;
    s[5]=(uint8_t)QD->scale;
    s[6]=(uint8_t)(QD->e>>8); s[7]=(uint8_t)QD->e;
}
static bool header_ok(const uint8_t *s,int kind) {
    uint8_t expected[HEADER];
    prefix(expected,kind);
    return memcmp(s,expected,HEADER)==0;
}
static W read_scalar(const uint8_t *s) {
    W x=getwbe(s,QD->sw);
    if (wbits(x)>QD->e) job->invalid=true;
    return x;
}
/* For R=aU+bV, e(R,V)=g^a and e(U,R)=g^b. If one coefficient
 * is even, use the sum a+b instead to keep the Miller inputs independent. */
static Coeff coords(Mark B,Point R,Point u,Point v,F g) {
    int e=QD->e;
    Point r=times2(B.A,R,e-1);
    bool a_even=equalpt(r,v), b_even=equalpt(r,u);
    Point S=a_even ? plus(B.A,B.Q,opposite(B.P)) : B.Q;
    Point T=b_even ? plus(B.A,B.P,opposite(B.Q)) : B.P;
    W a=root_coordinate(g,pairing((Mark){B.A,R,S},e),e);
    W b=root_coordinate(g,pairing((Mark){B.A,T,R},e),e);
    if (a_even) a=ssub(a,b);
    if (b_even) b=ssub(b,a);
    return (Coeff){a,b};
}
static bool pack(uint8_t *s,Mark R,F expected) {
    Mark B;
    if (!fullbasis(R,QD->e) || !canonical_basis(R.A,&B)) return false;
    F g=pairing(B,QD->e);
    Mark top=double_basis(B,QD->e-1);
    Coeff a=coords(B,R.P,top.P,top.Q,g);
    Coeff b=coords(B,R.Q,top.P,top.Q,g);
    W det=ssub(smul(a.x,b.y),smul(a.y,b.x));
    if (!bit(det,0) || !same(fpow(g,det),expected) || job->invalid || job->error) return false;
    putf(s,R.A);
    s+=2*QD->fw;
    putwbe(s,QD->sw,a.x);
    putwbe(s+QD->sw,QD->sw,a.y);
    putwbe(s+2*QD->sw,QD->sw,bit(a.x,0) ? b.x : b.y);
    return true;
}
static bool unpack(const uint8_t *s,F expected,Mark *out) {
    F A=getf(s);
    s+=2*QD->fw;
    W a=read_scalar(s),b=read_scalar(s+QD->sw),k=read_scalar(s+2*QD->sw);
    Mark B;
    if (job->invalid || !(bit(a,0)|bit(b,0)) || !canonical_basis(A,&B)) return false;
    F g=pairing(B,QD->e);
    W det=root_coordinate(g,expected,QD->e),c,d;
    if (job->invalid || !bit(det,0)) return false;
    if (bit(a,0)) { c=k; d=smul(sadd(det,smul(b,c)),sinv(a)); }
    else { d=k; c=smul(ssub(smul(a,d),det),sinv(b)); }
    *out=(Mark){A,lincomb(B,a,b),lincomb(B,c,d)};
    return !job->error && !job->invalid && fullbasis(*out,QD->e) &&
           same(pairing(*out,QD->e),expected) && !job->invalid;
}
#endif
