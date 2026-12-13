/* The odd ternary walks in the finite QFESTA profile. In Tate normal
 * form, choose one of the three radical lifts at every step. The points
 * stay projective until a full Montgomery normalization at the end.
 */
#ifndef CRUCIBLE_QFESTA_RADICAL
#define CRUCIBLE_QFESTA_RADICAL
#include "qfesta_coins.h"

static bool walk3(Coins *s,Mark B,int length,Mark *out) {
    Point T;
    if (!sample_point(s,B.A,true,&T,NULL)) return false;
    F r=T.x;
    F a=quot(add(add(triple(sq(r)),dbl(mul(B.A,r))),one()),T.y);
    F b=dbl(T.y);
    Point S=plus(B.A,B.P,B.Q);
    XZ x[3]={{sub(B.P.x,r),one()},{sub(B.Q.x,r),one()},{sub(S.x,r),one()}};
    for (int k=0; k<length; ++k) {
        F u=cube_root(neg(b));
        Word j=below(s,smallw(3)).w[0];
        if (j==1) u=mul(u,QD->zeta);
        if (j==2) u=mul(u,conjq(QD->zeta));
        F ab=mul(a,b),bb=sq(b),delta=mul(u,sub(a,triple(u)));
        for (int i=0; i<3; ++i) {
            F X=x[i].x,Z=x[i].z;
            F top=add(mul(sq(X),add(X,mul(delta,Z))),
                      mul(sq(Z),add(mul(ab,X),mul(bb,Z))));
            x[i]=(XZ){top,mul(sq(X),Z)};
        }
        b=sub(triple(triple(b)),mul(a,delta));
        a=sub(a,dbl(triple(u)));
        if (job->invalid || job->error) return false;
    }
    F c=half(a),d=half(b),a2=sq(c),a4=mul(a,d),a6=sq(d);
    XZ w=x[0];
    for (int j=0; j<QD->e-2; ++j) w=xdouble(w,a2,a4,a6);
    XZ twice_w=xdouble(w,a2,a4,a6);
    F x2=quot(twice_w.x,twice_w.z);
    F h=inv(sub(quot(w.x,w.z),x2));
    F A=mul(add(a2,triple(x2)),h);
    if (!zero(add(mul(x2,add(mul(x2,add(x2,a2)),a4)),a6))) return false;
    if (!same(mul(sq(h),add(add(triple(sq(x2)),dbl(mul(a2,x2))),a4)),one())) return false;
    Point marks[3];
    for (int i=0; i<3; ++i)
        marks[i]=liftx(A,mul(h,sub(quot(x[i].x,x[i].z),x2)));
    fixsum(A,marks[0],&marks[1],marks[2]);
    *out=(Mark){A,marks[0],marks[1]};
    return !job->invalid && !job->error && fullbasis(*out,QD->e);
}
static Mark mask(Mark B,W a) {
    return (Mark){B.A,timesw(B.A,B.P,a),timesw(B.A,B.Q,sinv(a))};
}
#endif
