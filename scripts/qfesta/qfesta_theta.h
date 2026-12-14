/* Product-aware (2^e,2^e) quotients. Mathematical conventions follow
 * Dartois, Maino, Pope & Robert (2023/1747), §§3-4 and Appendix A.
 * Stop at every decomposable surface, recover coherent marked points and
 * continue on its actual product. A split before the endpoint is allowed.
 */
#ifndef CRUCIBLE_QFESTA_THETA
#define CRUCIBLE_QFESTA_THETA
#include "qfesta_curve.h"

typedef struct { Point v[2]; } Pair;
typedef struct { F A[2]; Pair points[4]; } Bundle;
typedef struct { F v[4]; } Quad;
typedef struct { F v[2][2]; } Matrix2;
typedef struct { Quad row[4], weights; Pair shift[2]; int missing; } Join;
typedef struct { int change, slot, sign; XZ origin[2]; F A[2]; } Split;
typedef struct {
    Join join;
    Quad weights[Q_MAX_E];
    int length;
    Split split;
} Segment;

static Pair pair_add(const Bundle *B,Pair x,Pair y) {
    return (Pair){{plus(B->A[0],x.v[0],y.v[0]),plus(B->A[1],x.v[1],y.v[1])}};
}
static Pair pair_double(const Bundle *B,Pair x,int delta) {
    return (Pair){{times2(B->A[0],x.v[0],delta),times2(B->A[1],x.v[1],delta)}};
}
static Quad had(Quad t) {
    F p=add(t.v[0],t.v[1]),q=sub(t.v[0],t.v[1]);
    F r=add(t.v[2],t.v[3]),s=sub(t.v[2],t.v[3]);
    return (Quad){{add(p,r),add(q,s),sub(p,r),sub(q,s)}};
}
static Quad qsq(Quad x) {
    for (int i=0; i<4; ++i) x.v[i]=sq(x.v[i]);
    return x;
}
static Quad dual(Quad x) { return had(qsq(x)); }
static Quad qmul(Quad x,Quad y) {
    for (int i=0; i<4; ++i) x.v[i]=mul(x.v[i],y.v[i]);
    return x;
}
static Quad qadd(Quad x,Quad y) {
    for (int i=0; i<4; ++i) x.v[i]=add(x.v[i],y.v[i]);
    return x;
}
static bool qnonzero(Quad t) {
    for (int i=0; i<4; ++i) if (!zero(t.v[i])) return true;
    return false;
}
static bool proportional(Quad x,Quad y) {
    int k=0;
    while (k<4 && zero(y.v[k])) ++k;
    if (k==4 || zero(x.v[k])) return false;
    for (int i=0; i<4; ++i)
        if (!same(mul(x.v[i],y.v[k]),mul(x.v[k],y.v[i]))) return false;
    return true;
}
/* Inversion in projective space needs only six field products. */
static Quad reciprocal(Quad t) {
    F l=mul(t.v[0],t.v[1]),r=mul(t.v[2],t.v[3]);
    if (zero(l) || zero(r)) job->invalid=true;
    return (Quad){{mul(t.v[1],r),mul(t.v[0],r),mul(t.v[3],l),mul(t.v[2],l)}};
}
static Quad image(Quad weights,Quad p) { return had(qmul(weights,dual(p))); }
static Quad qdouble(Quad p,Quad invO,Quad invD,int count) {
    for (int k=0; k<count; ++k) p=qmul(invO,had(qmul(invD,qsq(dual(p)))));
    return p;
}
static Quad step8(Quad origin,Quad U,Quad V,Quad *weights) {
    Quad x=dual(U), y=dual(V);
    F u=mul(y.v[0],y.v[1]);
    Quad L={{mul(x.v[0],u),mul(x.v[1],u),
             mul(x.v[0],mul(y.v[1],y.v[2])),mul(x.v[1],mul(y.v[0],y.v[3]))}};
    if (!proportional(qsq(L),dual(origin))) job->invalid=true;
    *weights=reciprocal(L);
    return had(L);
}
static Quad last_step(Quad origin,const Quad *U4,Quad *weights) {
    Quad r=dual(origin);
    F t=inv(r.v[0]);
    Quad L={{one(),must_root(mul(r.v[1],t)),must_root(mul(r.v[2],t)),fzero()}};
    if (U4) {
        Quad a=dual(*U4);
        L.v[3]=quot(mul(a.v[2],L.v[1]),mul(a.v[0],L.v[2]));
    } else {
        L.v[3]=must_root(mul(r.v[3],t));
    }
    if (!proportional(qsq(L),r)) job->invalid=true;
    *weights=reciprocal(L);
    return had(L);
}

/* Tensor action on the four Segre entries, with the first factor as the
 * row index. The commuting involutions have a common one-dimensional
 * +1 eigenspace. Project coordinate vectors until the projection is nonzero. */
static Matrix2 involution(Point four,Point two) {
    F x=four.x,u=two.x,t=inv(sub(x,u)),r=mul(t,u);
    return (Matrix2){{{neg(r),neg(t)},{mul(mul(x,sub(dbl(u),x)),t),r}}};
}
static Quad tensor(Quad x,Matrix2 M,int stride) {
    Quad z={0};
    for (int k=0; k<4; ++k) {
        int i=(k&stride)!=0;
        z.v[k]=add(mul(M.v[i][0],x.v[k&~stride]),mul(M.v[i][1],x.v[k|stride]));
    }
    return z;
}
static Quad project_plus(Quad x,const Matrix2 M[2]) {
    return qadd(x,tensor(tensor(x,M[0],2),M[1],1));
}
static F dotq(Quad x,Quad y) {
    F z=fzero();
    for (int i=0; i<4; ++i) z=add(z,mul(x.v[i],y.v[i]));
    return z;
}
static Quad initial(const Join *g,Pair X) {
    XZ st[2];
    for (int i=0; i<2; ++i)
        st[i]=X.v[i].inf ? (XZ){one(),fzero()} : (XZ){X.v[i].x,one()};
    Quad v={{mul(st[0].x,st[1].x),mul(st[0].x,st[1].z),
             mul(st[0].z,st[1].x),mul(st[0].z,st[1].z)}};
    Quad z;
    for (int i=0; i<4; ++i) z.v[i]=dotq(g->row[i],v);
    return dual(z);
}
static Quad glue_setup(Join *g,const Bundle *B,Pair U,Pair V) {
    Matrix2 m[2][2];
    for (int i=0; i<2; ++i) {
        Pair four=pair_double(B,i ? V : U,1), two=pair_double(B,four,1);
        g->shift[i]=four;
        for (int k=0; k<2; ++k) m[i][k]=involution(four.v[k],two.v[k]);
    }
    Quad a={0};
    for (int j=0; j<4 && !qnonzero(a); ++j) {
        a.v[j]=one();
        a=project_plus(project_plus(a,m[1]),m[0]);
    }
    g->row[0]=a;
    g->row[1]=tensor(a,m[1][1],1);
    g->row[2]=tensor(a,m[0][0],2);
    g->row[3]=tensor(g->row[1],m[0][0],2);
    Quad base=initial(g,(Pair){{infinity(),infinity()}});
    Quad x=initial(g,U),y=initial(g,V);
    int h=-1;
    for (int k=0; k<4; ++k) {
        if (zero(base.v[k])) {
            if (h!=-1 || !zero(x.v[k]) || !zero(y.v[k])) job->invalid=true;
            h=k;
        }
    }
    if (h<0) { job->invalid=true; return (Quad){0}; }
    g->missing=h;
    Quad L={0};
    L.v[h^3]=one();
    L.v[h^1]=quot(y.v[h^1],y.v[h^3]);
    L.v[h^2]=quot(x.v[h^2],x.v[h^3]);
    if (!proportional(qsq(L),base)) job->invalid=true;
    g->weights=L;
    g->weights.v[h^1]=inv(L.v[h^1]);
    g->weights.v[h^2]=inv(L.v[h^2]);
    QCOUNT(glue);
    return had(L);
}
static Quad glue_image(const Join *g,const Bundle *B,Pair P) {
    Quad x=qmul(initial(g,P),g->weights);
    int h=g->missing;
    if (!qnonzero(x)) {
        QCOUNT(single);
        x.v[h]=one();
    } else {
        /* A 4-torsion lift permutes the dual indices by XOR. Either lift
         * can supply the missing coordinate. Pick a common nonzero pivot. */
        int s=(!zero(x.v[h^2]) || !zero(x.v[h^3])) ? 1 : 2;
        if (s==2) QCOUNT(shifted);
        int i=0;
        while (i<4 && (zero(x.v[i]) || (i^s)==h)) ++i;
        if (i==4) { job->invalid=true; return x; }
        Quad y=qmul(initial(g,pair_add(B,P,g->shift[s-1])),g->weights);
        F pivot=y.v[i^s];
        if (zero(pivot)) job->invalid=true;
        F missing=mul(y.v[h^s],x.v[i]);
        for (int k=0; k<4; ++k) x.v[k]=mul(x.v[k],pivot);
        x.v[h]=missing;
    }
    return had(x);
}

/* Six signed pair-product tests and four Walsh sums of squares are the
 * ten even constants. For the last four a Hadamard (and, for the sum of
 * all squares, one phase change) reduces to a pair-product relation.
 * This avoids a table of ten 4 by 4 splitting matrices. */
static Quad chart(Quad p,int change) {
    if (change==2) {
        p.v[1]=mul(p.v[1],fi());
        p.v[3]=mul(p.v[3],fi());
    }
    return change==0 ? p : had(p);
}
static void project_lines(const Split *s,Quad v,XZ z[2]) {
    v=chart(v,s->change);
    F a=v.v[0],b=v.v[s->slot==1 ? 2 : 1],c=v.v[s->slot==3 ? 2 : 3];
    F d=s->sign ? neg(v.v[s->slot]) : v.v[s->slot];
    if (!same(mul(a,d),mul(b,c)) || !qnonzero(v)) job->invalid=true;
    z[0]=(zero(a) && zero(b)) ? (XZ){c,d} : (XZ){a,b};
    z[1]=(zero(a) && zero(c)) ? (XZ){b,d} : (XZ){a,c};
}
static bool pair_relation(Quad c,Split *s) {
    for (int k=3; k>0; --k) {
        F a=mul(c.v[0],c.v[k]);
        F b=mul(c.v[k==1 ? 2 : 1],c.v[k==3 ? 2 : 3]);
        if (same(a,b) || same(a,neg(b))) {
            s->slot=k;
            s->sign=!same(a,b);
            return true;
        }
    }
    return false;
}
static bool split_at(Quad null,Split *s) {
    s->change=0;
    if (!pair_relation(null,s)) {
        Quad r=dual(null);
        if (!zero(r.v[0]) && !zero(r.v[1]) && !zero(r.v[2]) && !zero(r.v[3])) return false;
        s->change=zero(r.v[0]) ? 2 : 1;
        if (!pair_relation(chart(null,s->change),s)) {
            job->invalid=true;
            return false;
        }
    }
    project_lines(s,null,s->origin);
    for (int j=0; j<2; ++j) {
        F a=sq(s->origin[j].x),b=sq(s->origin[j].z);
        F r=add(a,b),t=sub(a,b);
        s->A[j]=neg(quot(add(sq(r),sq(t)),mul(r,t)));
        if (same(sq(s->A[j]),scalar(4))) job->invalid=true;
    }
    return true;
}
static Pair read_point(const Split *s,Quad v) {
    XZ z[2];
    project_lines(s,v,z);
    Pair Y;
    for (int j=0; j<2; ++j) {
        F a=mul(s->origin[j].x,z[j].z),b=mul(s->origin[j].z,z[j].x);
        Y.v[j]=same(a,b) ? infinity() : liftx(s->A[j],quot(add(a,b),sub(a,b)));
    }
    return Y;
}
static Pair segment_image(const Bundle *B,const Segment *g,Pair x) {
    Quad v=glue_image(&g->join,B,x);
    for (int i=1; i<g->length; ++i) v=image(g->weights[i],v);
    return read_point(&g->split,v);
}
/* The Kummer quotient forgets a sign. On each factor, select a point
 * of order > 2. Its sum with every other non-fixed point determines all
 * relative signs. The remaining simultaneous negation is an isomorphism. */
static void transport(Bundle *B,const Segment *g,bool last) {
    Bundle T={0};
    int first=last ? 2 : 0;
    for (int i=first; i<4; ++i) T.points[i]=segment_image(B,g,B->points[i]);
    for (int j=0; j<2; ++j) {
        T.A[j]=g->split.A[j];
        int pivot=-1;
        for (int i=first; i<4; ++i) {
            Point *P=&T.points[i].v[j];
            if (P->inf || zero(P->y)) continue;
            if (pivot<0) { pivot=i; continue; }
            Pair sum=pair_add(B,B->points[pivot],B->points[i]);
            Pair val=segment_image(B,g,sum);
            fixsum(T.A[j],T.points[pivot].v[j],P,val.v[j]);
        }
    }
    *B=T;
}

/* An isomorphism between monic Weierstrass models sends the three roots
 * by x -> u*x+v, with y scaled by a chosen square root of u^3. */
typedef struct { F u,v,w; } Iso;
static Point map_iso(Iso h,Point P) {
    return P.inf ? P : finitept(add(mul(h.u,P.x),h.v),mul(h.w,P.y));
}
static bool iso_roots(F x,F y,F z,F X,F Y,F Z,Iso *out) {
    F u=quot(sub(X,Y),sub(x,y)),v=sub(X,mul(x,u)),sqrtu;
    if (zero(u) || !same(add(mul(u,z),v),Z) || !root(u,&sqrtu)) return false;
    *out=(Iso){u,v,mul(u,sqrtu)};
    return true;
}
static bool iso_to(F from,F to,Iso *h) {
    F a[3],b[3];
    roots2(from,a);
    roots2(to,b);
    for (int i=0; i<3; ++i) for (int j=0; j<3; ++j)
        if (i!=j && iso_roots(a[0],a[1],a[2],b[i],b[j],b[3-i-j],h)) return true;
    return false;
}
static void quotient2(Bundle *B,int j,F r) {
    F A=B->A[j],a=add(A,triple(r)),b=add(mul(r,add(triple(r),dbl(A))),one());
    F scale=inv(must_root(sub(sq(a),dbl(dbl(b)))));
    Iso normalize2={scale,fzero(),mul(scale,must_root(scale))};
    B->A[j]=neg(mul(dbl(a),scale));
    for (int i=0; i<4; ++i) {
        Point *P=&B->points[i].v[j];
        if (P->inf || same(P->x,r)) { *P=infinity(); continue; }
        F x=sub(P->x,r),u=inv(x),v=mul(b,u);
        Point T=finitept(add(add(x,a),v),mul(P->y,sub(one(),mul(v,u))));
        *P=map_iso(normalize2,T);
        if (!oncurve(B->A[j],*P)) job->invalid=true;
    }
}
static bool direct(Bundle *B,Pair U,Pair V) {
    bool rank1[2];
    for (int j=0; j<2; ++j) {
        Point a=U.v[j],b=V.v[j];
        if ((a.inf && b.inf) || !zero(a.y) || !zero(b.y)) job->invalid=true;
        rank1[j]=(a.inf || b.inf || equalpt(a,b));
    }
    if (rank1[0]!=rank1[1] || (equalpt(U.v[0],V.v[0]) && equalpt(U.v[1],V.v[1])) ||
        (U.v[0].inf && U.v[1].inf) || (V.v[0].inf && V.v[1].inf)) job->invalid=true;
    if (job->invalid) return false;
    if (rank1[0]) {
        QCOUNT(separate);
        for (int j=0; j<2; ++j) quotient2(B,j,U.v[j].inf ? V.v[j].x : U.v[j].x);
        return true;
    }
    Pair T=pair_add(B,U,V);
    Iso h;
    if (!iso_roots(U.v[1].x,V.v[1].x,T.v[1].x,U.v[0].x,V.v[0].x,T.v[0].x,&h))
        return false;
    QCOUNT(graph);
    B->A[1]=B->A[0];
    for (int i=0; i<4; ++i) {
        Point a=B->points[i].v[0], b=map_iso(h,B->points[i].v[1]);
        B->points[i]=(Pair){{plus(B->A[0],a,opposite(b)),plus(B->A[0],a,b)}};
    }
    return true;
}

static F pair_test(const Bundle *B,Pair U,Pair V) {
    F e0=pairing((Mark){B->A[0],U.v[0],V.v[0]},3);
    F e1=pairing((Mark){B->A[1],U.v[1],V.v[1]},3);
    return mul(e0,e1);
}
static void compatible_halves(const Bundle *B,Pair *U,Pair *V) {
    Pair fix=pair_double(B,*V,1);
    for (int i=0; i<2; ++i) {
        U->v[i]=half4(B->A[i],U->v[i]);
        V->v[i]=half4(B->A[i],V->v[i]);
    }
    F test=pair_test(B,*U,*V);
    if (same(test,neg(one()))) V->v[0]=plus(B->A[0],V->v[0],fix.v[0]);
    if (!same(pair_test(B,*U,*V),one())) job->invalid=true;
}

/* A balanced stack retains the images needed for later 8-torsion steps.
 * Its maximum depth is bounded by 1+ceil(log2(390)). The original
 * generators remain available for sign reconstruction at each split. */
typedef struct { Quad u,v; int order; } StackEntry;
static Quad image_double(const Bundle *B,const Segment *g,int which,int k) {
    Pair P=pair_double(B,B->points[which],k);
    Quad X=glue_image(&g->join,B,P);
    for (int i=1; i<g->length; ++i) X=image(g->weights[i],X);
    return X;
}
static bool theta_segment(Bundle *B,int e,Pair U,Pair V,Segment *g) {
    if (e==2) {
        QCOUNT(lastpair);
        compatible_halves(B,&U,&V);
    }
    Quad origin=glue_setup(&g->join,B,U,V);
    g->length=1;
    if (job->invalid || split_at(origin,&g->split)) return false;
    StackEntry stack[12];
    int top=0;
    stack[0]=(StackEntry){glue_image(&g->join,B,B->points[0]),
                          glue_image(&g->join,B,B->points[1]),e-1};
    while (stack[0].order>=3 && !job->invalid) {
        bool regular=true;
        for (int i=0; i<4; ++i) regular=regular && !zero(origin.v[i]);
        Quad invO={0},invD={0};
        if (regular && stack[top].order>3) {
            invO=reciprocal(origin);
            invD=reciprocal(dual(origin));
        }
        while (stack[top].order>3) {
            if (top>=11) { job->error=true; return false; }
            StackEntry a=stack[top++];
            int m=(a.order-2)/2;
            if (regular) {
                stack[top]=(StackEntry){qdouble(a.u,invO,invD,m),
                                        qdouble(a.v,invO,invD,m),a.order-m};
            } else {
                /* Doubling commutes with the quotient. A zero null
                 * coordinate makes only this doubling chart unavailable. */
                int k=e-g->length-a.order+m;
                if (k<1 || k>=e) return false;
                QCOUNT(redirect);
                stack[top]=(StackEntry){image_double(B,g,0,k),image_double(B,g,1,k),
                                        a.order-m};
            }
        }
        Quad *w=&g->weights[g->length++];
        origin=step8(origin,stack[top].u,stack[top].v,w);
        if (job->invalid) return false;
        if (split_at(origin,&g->split)) return !job->invalid;
        if (top) --top;
        for (int i=0; i<=top; ++i) {
            stack[i].u=image(*w,stack[i].u);
            stack[i].v=image(*w,stack[i].v);
            --stack[i].order;
        }
    }
    if (job->invalid) return false;
    if (e>2) {
        origin=last_step(origin,&stack[0].u,&g->weights[g->length++]);
        if (job->invalid) return false;
        if (split_at(origin,&g->split)) return !job->invalid;
    }
    origin=last_step(origin,NULL,&g->weights[g->length++]);
    return !job->invalid && split_at(origin,&g->split) && !job->invalid;
}
static bool quotient_bundle(Bundle *B,int e) {
    if (e<1 || e>Q_MAX_E) return false;
    Segment *g=OPENSSL_zalloc(sizeof(*g));
    if (!g) { job->error=true; return false; }
    while (e>0 && !job->invalid && !job->error) {
        int shift=e>3 ? e-3 : 0;
        Pair U=pair_double(B,B->points[0],shift),V=pair_double(B,B->points[1],shift);
        Pair u=pair_double(B,U,e-1-shift),v=pair_double(B,V,e-1-shift);
        if (direct(B,u,v)) { --e; continue; }
        if (job->invalid || e<2 || !theta_segment(B,e,U,V,g)) {
            job->invalid=true;
            break;
        }
        e-=g->length;
        if (e) QCOUNT(interior);
        transport(B,g,e==0);
    }
    OPENSSL_clear_free(g,sizeof(*g));
    return !job->invalid && !job->error && e==0;
}
static Mark factor(const Bundle *B,int side) {
    return (Mark){B->A[side],B->points[2].v[side],B->points[3].v[side]};
}
static bool select_mark(const Bundle *B,F expected,Mark *out) {
    for (int i=0; i<2; ++i) {
        Mark T=factor(B,i);
        if (fullbasis(T,QD->e) && same(pairing(T,QD->e),expected)) {
            *out=T;
            return !job->invalid;
        }
    }
    return false;
}
static bool odd_quotient(W degree,const W gamma[4],F expected,Mark *out) {
    Mark E={fzero(),QD->base[0],QD->base[1]};
    W M[2][2];
    for (int i=0; i<2; ++i) for (int j=0; j<2; ++j) {
        W v=(i==j) ? gamma[0] : smallw(0);
        for (int k=0; k<3; ++k)
            v=sadd(v,smul(gamma[k+1],QD->action[k][i][j]));
        M[i][j]=v;
    }
    W d=ssub(smallw(0),degree);
    if (!weq(ssub(smul(M[0][0],M[1][1]),smul(M[0][1],M[1][0])),smul(d,degree)))
        return false;
    Bundle B={0};
    for (int j=0; j<2; ++j) {
        B.points[j]=(Pair){{timesw(E.A,QD->base[j],d),lincomb(E,M[0][j],M[1][j])}};
        B.points[j+2]=(Pair){{QD->base[j],infinity()}};
    }
    return quotient_bundle(&B,QD->e) && select_mark(&B,expected,out);
}
#endif
