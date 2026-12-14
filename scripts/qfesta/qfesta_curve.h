/* Marked curves use y^2=x^3+A*x^2+x over F_(p^2).
 * Infinity is explicit. The affine point (0,0) is an ordinary 2-torsion point.
 */
#ifndef CRUCIBLE_QFESTA_CURVE
#define CRUCIBLE_QFESTA_CURVE
#include "qfesta_field.h"

typedef struct { F X,Y,Z; } Jacobian;
typedef struct { F A; Point P,Q; } Mark;
typedef struct { F x,z; } XZ;

static F rhs(F A,F x) { return mul(x,add(mul(add(x,A),x),one())); }
static Point infinity(void) { return (Point){.inf=true}; }
static Point finitept(F x,F y) { return (Point){x,y,false}; }
static Point opposite(Point P) { P.y=neg(P.y); return P; }
static bool equalx(Point P,Point Q) {
    return (P.inf || Q.inf) ? P.inf==Q.inf : same(P.x,Q.x);
}
static bool equalpt(Point P,Point Q) {
    return equalx(P,Q) && (P.inf || same(P.y,Q.y));
}
static bool oncurve(F A,Point P) { return P.inf || same(sq(P.y),rhs(A,P.x)); }
static Point liftx(F A,F x) { return finitept(x,must_root(rhs(A,x))); }
static Jacobian project(Point P) {
    return P.inf ? (Jacobian){0} : (Jacobian){P.x,P.y,one()};
}
static Point normalize(Jacobian P) {
    if (zero(P.Z)) return infinity();
    F u=inv(P.Z), v=sq(u);
    return finitept(mul(P.X,v),mul(P.Y,mul(u,v)));
}
static Jacobian twice(F A,Jacobian P) {
    if (zero(P.Z) || zero(P.Y)) return (Jacobian){0};
    F U=sq(P.Z), V=sq(dbl(P.Y)), T=mul(P.X,V);
    F m=add(triple(sq(P.X)),mul(U,add(dbl(mul(A,P.X)),U)));
    F Z=mul(dbl(P.Y),P.Z);
    F X=sub(sq(m),add(dbl(T),mul(A,sq(Z))));
    F Y=sub(mul(m,sub(T,X)),half(sq(V)));
    return (Jacobian){X,Y,Z};
}
static Jacobian jadd(F A,Jacobian P,Point Q) {
    if (Q.inf) return P;
    if (zero(P.Z)) return project(Q);
    F t=sq(P.Z), r=mul(Q.x,t), u=sub(r,P.X);
    F v=sub(mul(Q.y,mul(t,P.Z)),P.Y);
    if (zero(u)) return zero(v) ? twice(A,P) : (Jacobian){0};
    F d=sq(u), Z=mul(P.Z,u);
    F X=sub(sq(v),mul(d,add(add(P.X,r),mul(A,t))));
    F Y=sub(mul(v,sub(mul(P.X,d),X)),mul(P.Y,mul(u,d)));
    return (Jacobian){X,Y,Z};
}
static Point plus(F A,Point P,Point Q) { return normalize(jadd(A,project(P),Q)); }
static Point times2(F A,Point P,int k) {
    Jacobian T=project(P);
    for (int i=0; i<k; ++i) T=twice(A,T);
    return normalize(T);
}
static Point timesw(F A,Point P,W n) {
    Jacobian T={0};
    for (int j=wbits(n)-1; j>=0; --j) {
        T=twice(A,T);
        if (bit(n,j)) T=jadd(A,T,P);
    }
    return normalize(T);
}
static Point lincomb(Mark B,W x,W y) {
    Point comb[4]={infinity(),B.P,B.Q,plus(B.A,B.P,B.Q)};
    int m=wbits(x),n=wbits(y);
    Jacobian R={0};
    for (int i=(m>n?m:n)-1; i>=0; --i) {
        R=twice(B.A,R);
        R=jadd(B.A,R,comb[bit(x,i)+2*bit(y,i)]);
    }
    return normalize(R);
}
static bool fullbasis(Mark B,int e) {
    if (B.P.inf || B.Q.inf || same(sq(B.A),scalar(4)) ||
        !oncurve(B.A,B.P) || !oncurve(B.A,B.Q)) return false;
    Point P=times2(B.A,B.P,e-1), Q=times2(B.A,B.Q,e-1);
    return !P.inf && !Q.inf && zero(P.y) && zero(Q.y) && !same(P.x,Q.x);
}
static void fixsum(F A,Point P,Point *Q,Point sum) {
    if (!equalx(plus(A,P,*Q),sum)) {
        *Q=opposite(*Q);
        if (!equalx(plus(A,P,*Q),sum)) job->invalid=true;
    }
}
static void roots2(F A,F r[3]) {
    F t=must_root(sub(sq(A),scalar(4)));
    r[0]=fzero();
    r[1]=half(sub(t,A));
    r[2]=sub(neg(A),r[1]);
}
static Point half4(F A,Point P) {
    F r[3]; roots2(A,r);
    F a=must_root(P.x),b=must_root(sub(P.x,r[1])),c=must_root(sub(P.x,r[2]));
    if (!same(mul(mul(a,b),c),neg(P.y))) c=neg(c);
    F s=add(mul(a,b),mul(add(a,b),c));
    Point H=finitept(add(P.x,s),sub(neg(P.y),mul(s,add(add(a,b),c))));
    if (!oncurve(A,H) || !equalpt(plus(A,H,H),P)) job->invalid=true;
    return H;
}

/* Doubling over y^2=x^3+a x^2+b x+c, represented by a pair (x:z). */
static XZ xdouble(XZ X,F a,F b,F c) {
    F xx=sq(X.x), zz=sq(X.z), xz=mul(X.x,X.z);
    F t=add(add(xx,mul(a,xz)),mul(b,zz));
    F d=add(mul(X.x,t),mul(c,mul(zz,X.z)));
    F u=sub(xx,mul(b,zz));
    F v=mul(mul(c,zz),add(dbl(xz),mul(a,zz)));
    return (XZ){sub(sq(u),dbl(dbl(v))),dbl(dbl(mul(X.z,d)))};
}

/* N is even. The two lines have the same leading coefficient at infinity.
 * The Miller quotient below is evaluated only on independent points, so
 * the two evaluations are disjoint and need no auxiliary random point. */
typedef struct { F num,den; } Ratio;
static Ratio miller(F A,Point P,Point Q,int e) {
    Jacobian T=project(P);
    F num=one(), den=one();
    for (int j=0; j<e; ++j) {
        F z2=sq(T.Z), dx=sub(mul(Q.x,z2),T.X);
        num=sq(num);
        den=sq(den);
        if (j==e-1) {
            if (zero(T.Z) || !zero(T.Y)) job->invalid=true;
            num=mul(num,dx);
            den=mul(den,z2);
        } else {
            F dy=sub(mul(Q.y,mul(T.Z,z2)),T.Y);
            F m=add(triple(sq(T.X)),mul(z2,add(dbl(mul(A,T.X)),z2)));
            F twoY=dbl(T.Y);
            F ell=sub(mul(twoY,dy),mul(m,dx));
            Jacobian S=twice(A,T);
            num=mul(num,mul(twoY,ell));
            den=mul(den,mul(T.Z,sub(mul(Q.x,sq(S.Z)),S.X)));
            T=S;
        }
    }
    return (Ratio){num,den};
}
static F pairing(Mark B,int e) {
    Ratio a=miller(B.A,B.P,B.Q,e),b=miller(B.A,B.Q,B.P,e);
    return quot(mul(a.num,b.den),mul(a.den,b.num));
}

/* The public coefficient ring has smooth order 2^e. Extract the low
 * digits on a small subgroup, then divide them out before recursing. */
static F fsquares(F a,int n) { for (int j=0; j<n; ++j) a=sq(a); return a; }
static W root_coordinate(F g,F x,int e) {
    if (e==1) {
        if (same(x,one())) return smallw(0);
        if (!same(x,g)) job->invalid=true;
        return smallw(1);
    }
    int k=e/2;
    W a=root_coordinate(fsquares(g,e-k),fsquares(x,e-k),k);
    F residual=mul(x,conjq(fpow(g,a)));
    W b=root_coordinate(fsquares(g,k),residual,e-k);
    return wplus(a,wshift(b,k));
}
static W mark_coordinate(F A,Point G,Point T,int e) {
    if (e==1) {
        if (T.inf) return smallw(0);
        if (!equalpt(T,G)) job->invalid=true;
        return smallw(1);
    }
    int k=e/2;
    W a=mark_coordinate(A,times2(A,G,e-k),times2(A,T,e-k),k);
    Point rest=plus(A,T,opposite(timesw(A,G,a)));
    W b=mark_coordinate(A,times2(A,G,k),rest,e-k);
    return wplus(a,wshift(b,k));
}
typedef struct { W x,y; } Coeff;
static Mark double_basis(Mark B,int n) {
    return (Mark){B.A,times2(B.A,B.P,n),times2(B.A,B.Q,n)};
}
#endif
