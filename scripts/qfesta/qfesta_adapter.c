/* QFESTA split-chain v1. Research challenge instances only. This code
 * is variable time and is not a production communications library.
 *
 * Nakagawa & Onuki, ePrint 2023/1468, algorithms 2-6. Distinct finite law,
 * domain separation, encoding, and total product transitions are described
 * in schemes/qfesta-kem/constructions/qfesta-split-v1/specification.txt.
 */
#include "ce_kem.h"
#include "qfesta_theta.h"
#include "qfesta_norm.h"
#include "qfesta_radical.h"
#include "qfesta_codec.h"
#include <stdio.h>

typedef struct { F mid,public_key,left,right,decrypt; } Pairings;
static Pairings targets(void) {
    Mark B={fzero(),QD->base[0],QD->base[1]};
    F g=pairing(B,QD->e);
    F mid=fpow(g,QD->d),pk=fpow(mid,QD->y3);
    F right=fpow(pk,QD->y6);
    return (Pairings){mid,pk,fpow(g,QD->D),right,fpow(right,QD->y9)};
}
static Mark align_first(Mark B) {
    Point X=times2(B.A,B.P,QD->e-2),T=plus(B.A,X,X);
    F u=inv(sub(X.x,T.x));
    Iso iso={u,neg(mul(u,T.x)),mul(u,must_root(u))};
    F A=mul(u,add(B.A,triple(T.x)));
    return (Mark){A,map_iso(iso,B.P),map_iso(iso,B.Q)};
}
static Mark orient(Mark B) {
    if (upper(B.P.y)) { B.P=opposite(B.P); B.Q=opposite(B.Q); }
    return B;
}
static bool aligned_mark(Mark B) {
    Point four=times2(B.A,B.P,QD->e-2);
    return !four.inf && same(four.x,one()) && zero(plus(B.A,four,four).x);
}
static bool key_body(const uint8_t seed[SEED_BYTES],uint8_t *pk,uint8_t *sk) {
    Coins s=source(Q_KEYGEN,part(seed,SEED_BYTES));
    Pairings e=targets();
    W alpha=wplus(wshift(draw(&s,QD->e-1),1),smallw(1)),gamma[4];
    prefix(sk,PRIVATE);
    putwbe(sk+HEADER,QD->sw,alpha);
    uint8_t *z=sk+HEADER+QD->sw;
    Mark mid,A;
    bool ok=false;
    if (!consume(&s,z,KEY_BYTES) || !representation(&s,QD->d,gamma) ||
        !odd_quotient(QD->d,gamma,e.mid,&mid)) goto done;
    mid=orient(align_first(mid));
    if (!walk3(&s,mid,QD->b,&A)) goto done;
    prefix(pk,PUBLIC);
    if (!pack(pk+HEADER,mask(A,alpha),e.public_key)) goto done;
    uint8_t *p=z+KEY_BYTES;
    putf(p,mid.A);
    putf(p+2*QD->fw,mid.P.x);
    putf(p+4*QD->fw,mid.P.y);
    memcpy(p+6*QD->fw,pk,pklen());
    ok=!job->invalid && !job->error;
done:
    OPENSSL_cleanse(&s,sizeof(s));
    OPENSSL_cleanse(&alpha,sizeof(alpha));
    OPENSSL_cleanse(gamma,sizeof(gamma));
    OPENSSL_cleanse(&mid,sizeof(mid));
    return ok;
}
static bool q_encrypt(Pairings e,const uint8_t *pk,Mark A,const uint8_t *msg,uint8_t *ct) {
    W m=getwbe(msg,(int)msglen());
    if (wbits(m)>QD->e-2) return false;
    W beta=wplus(wshift(m,1),smallw(1)),gamma[4];
    Coins s=tape(Q_ENCRYPT,part(pk,pklen()),part(msg,msglen()),(Piece){0});
    Mark L,R;
    bool ok=false;
    if (!representation(&s,QD->D,gamma) || !odd_quotient(QD->D,gamma,e.left,&L) ||
        !walk3(&s,A,2*QD->b,&R)) goto done;
    prefix(ct,CIPHER);
    ok=pack(ct+HEADER,orient(mask(align_first(L),beta)),e.left) &&
       pack(ct+HEADER+recordlen(),orient(mask(R,beta)),e.right);
done:
    OPENSSL_cleanse(&s,sizeof(s));
    OPENSSL_cleanse(gamma,sizeof(gamma));
    OPENSSL_cleanse(&beta,sizeof(beta));
    OPENSSL_cleanse(&m,sizeof(m));
    return ok;
}
static bool derive(int tag,const uint8_t *pk,Piece ct,Piece material,uint8_t *key) {
    Coins s=tape(tag,part(pk,pklen()),ct,material);
    bool ok=consume(&s,key,KEY_BYTES);
    OPENSSL_cleanse(&s,sizeof(s));
    return ok;
}
static bool seal(const uint8_t *pk,const uint8_t *m,uint8_t *ct,uint8_t *key) {
    Mark A;
    Pairings e=targets();
    return header_ok(pk,PUBLIC) && unpack(pk+HEADER,e.public_key,&A) && aligned_mark(A) &&
           q_encrypt(e,pk,A,m,ct) && derive(Q_KEY,pk,part(ct,ctlen()),part(m,msglen()),key);
}
/* The private intermediate point and inverse mask select the right
 * quotient. Both restrictions have odd degree. Their distinct Weil
 * orientations also distinguish the factors when they are isomorphic. */
static bool q_decrypt(Pairings e,F A,Point P,W alpha,const uint8_t *ct,uint8_t *msg) {
    Mark L,R;
    if (!header_ok(ct,CIPHER) || !unpack(ct+HEADER,e.left,&L) ||
        !unpack(ct+HEADER+recordlen(),e.right,&R) || !aligned_mark(L) ||
        !aligned_mark(R) || upper(L.P.y) || upper(R.P.y)) return false;
    R=mask(R,sinv(alpha));
    Bundle B={
        .A={L.A,R.A},
        .points={{{timesw(L.A,L.P,QD->d),R.P}},{{timesw(L.A,L.Q,QD->d),R.Q}},
                 {{infinity(),R.P}},{{infinity(),R.Q}}}
    };
    Mark image_mark;
    Iso h;
    if (!quotient_bundle(&B,QD->e) || !select_mark(&B,e.decrypt,&image_mark) ||
        !iso_to(image_mark.A,A,&h)) return false;
    Point T=map_iso(h,image_mark.P);
    W k=mark_coordinate(A,P,T,QD->e);
    if (job->invalid || !bit(k,0) || !equalpt(timesw(A,P,k),T)) return false;
    W beta=smul(k,sinv(QD->y9));
    if (bit(beta,QD->e-1)) beta=ssub(smallw(0),beta);
    putwbe(msg,(int)msglen(),wdown(beta,1));
    return !job->invalid && !job->error;
}
static bool unseal(const uint8_t *sk,Piece ct,uint8_t *key) {
    if (!header_ok(sk,PRIVATE)) return false;
    W alpha=read_scalar(sk+HEADER);
    const uint8_t *z=sk+HEADER+QD->sw,*p=z+KEY_BYTES,*pk=p+6*QD->fw;
    F A=getf(p);
    Point P=finitept(getf(p+2*QD->fw),getf(p+4*QD->fw));
    if (job->invalid || !bit(alpha,0) || same(sq(A),scalar(4)) ||
        !oncurve(A,P) || !header_ok(pk,PUBLIC)) return false;
    Point top=times2(A,P,QD->e-1);
    if (top.inf || !zero(top.y) || !zero(top.x) || upper(P.y) ||
        !same(times2(A,P,QD->e-2).x,one())) return false;
    Pairings e=targets();
    Mark EA;
    if (!unpack(pk+HEADER,e.public_key,&EA) || !aligned_mark(EA)) return false;
    uint8_t msg[Q_MAX_S]={0},candidate[MAX_CT]={0};
    bool valid=ct.n==ctlen() && q_decrypt(e,A,P,alpha,ct.p,msg) &&
               q_encrypt(e,pk,EA,msg,candidate) && CRYPTO_memcmp(candidate,ct.p,ct.n)==0;
    /* Invalid ciphertexts have a separately labelled fallback. Environment
     * failures must propagate instead of silently becoming fallback keys. */
    job->invalid=false;
    bool ok=!job->error && (valid ? derive(Q_KEY,pk,ct,part(msg,msglen()),key)
                                  : derive(Q_REJECT,pk,ct,part(z,KEY_BYTES),key));
    OPENSSL_cleanse(msg,sizeof(msg));
    OPENSSL_cleanse(candidate,sizeof(candidate));
    OPENSSL_cleanse(&P,sizeof(P));
    OPENSSL_cleanse(&alpha,sizeof(alpha));
    return ok;
}

/* Crucible's fixed-size native byte interface. The immutable parameter
 * table is the only prepared state. All validation runs inside the calls. */
int ce_open(const ce_config *config,void **state) {
    if (!config || !state) return CE_ERROR;
    *state=NULL;
    if (config->parameter_count!=1 || !config->parameters) return CE_UNSUPPORTED;
    const ce_parameter *p=config->parameters;
    if (!p->name || !p->value || !p->type || strcmp(p->name,"scale") ||
        strcmp(p->type,"integer")) return CE_UNSUPPORTED;
    for (size_t i=0; i<sizeof(qprofiles)/sizeof(qprofiles[0]); ++i) {
        const Profile *profile=qprofiles+i;
        char text[16];
        snprintf(text,sizeof(text),"%d",profile->scale);
        if (strcmp(text,p->value)) continue;
        size_t rec=2*profile->fw+3*profile->sw, pl=HEADER+rec;
        size_t sl=HEADER+profile->sw+KEY_BYTES+6*profile->fw+pl;
        if (config->capacities[0]!=pl || config->capacities[1]!=sl ||
            config->capacities[2]!=HEADER+2*rec || config->capacities[3]!=KEY_BYTES)
            return CE_CAPACITY;
        *state=(void *)profile;
        return CE_OK;
    }
    return CE_UNSUPPORTED;
}
void ce_close(void *state) { (void)state; }
static bool begin_job(const Profile *p) {
    /* Keep the active pointer and its storage on the same thread for
     * their full lifetime. Only the current call can own the slot. */
    static _Thread_local Job slot;
    if (job || !p) return false;
    BN_CTX *ctx=BN_CTX_secure_new();
    if (!ctx) return false;
    slot=(Job){.profile=p,.bn=ctx};
    job=&slot;
    return true;
}
static int end_job(int status) {
    if (job->error) status=CE_ERROR;
    BN_CTX_free(job->bn);
    OPENSSL_cleanse(job,sizeof(*job));
    job=NULL;
    return status;
}
static bool fits(ce_buffer *out,size_t n) { return out->data && out->capacity>=n; }
int ce_keygen(void *state,ce_buffer *pk,ce_buffer *sk) {
    if (!pk || !sk || !begin_job(state)) return CE_ERROR;
    pk->length=sk->length=0;
    if (!fits(pk,pklen()) || !fits(sk,sklen())) return end_job(CE_CAPACITY);
    uint8_t seed[SEED_BYTES];
    int rc=CE_ERROR;
    if (RAND_priv_bytes(seed,sizeof(seed))==1 && key_body(seed,pk->data,sk->data)) {
        pk->length=pklen();
        sk->length=sklen();
        rc=CE_OK;
    } else {
        OPENSSL_cleanse(pk->data,pklen());
        OPENSSL_cleanse(sk->data,sklen());
    }
    OPENSSL_cleanse(seed,sizeof(seed));
    return end_job(rc);
}
int ce_encapsulate(void *state,ce_input pk,ce_buffer *ct,ce_buffer *key) {
    if (!ct || !key || !begin_job(state)) return CE_ERROR;
    ct->length=key->length=0;
    if (!fits(ct,ctlen()) || !fits(key,KEY_BYTES)) return end_job(CE_CAPACITY);
    uint8_t m[Q_MAX_S]={0};
    int rc=CE_REJECT;
    if (pk.data && pk.length==pklen()) {
        if (RAND_priv_bytes(m,(int)msglen())!=1) rc=CE_ERROR;
        else {
            m[0]&=(uint8_t)(255U>>(8*msglen()-(QD->e-2)));
            if (seal(pk.data,m,ct->data,key->data)) {
                ct->length=ctlen();
                key->length=KEY_BYTES;
                rc=CE_OK;
            }
        }
    }
    if (rc!=CE_OK) {
        OPENSSL_cleanse(ct->data,ctlen());
        OPENSSL_cleanse(key->data,KEY_BYTES);
    }
    OPENSSL_cleanse(m,sizeof(m));
    return end_job(rc);
}
int ce_decapsulate(void *state,ce_input sk,ce_input ct,ce_buffer *key) {
    if (!key || !begin_job(state)) return CE_ERROR;
    key->length=0;
    if (!fits(key,KEY_BYTES)) return end_job(CE_CAPACITY);
    int rc=CE_REJECT;
    if (sk.data && sk.length==sklen() && ct.length<=MAX_CT && (ct.data || !ct.length) &&
        unseal(sk.data,part(ct.data,ct.length),key->data)) {
        key->length=KEY_BYTES;
        rc=CE_OK;
    } else OPENSSL_cleanse(key->data,KEY_BYTES);
    return end_job(rc);
}
int ce_self_test(const ce_config *config) {
    void *state=NULL;
    int rc=ce_open(config,&state);
    if (rc!=CE_OK) return rc;
    if (!begin_job(state)) return CE_ERROR;
    uint8_t seed[SEED_BYTES]={0},m[Q_MAX_S]={0},ct[MAX_CT],pk[MAX_PK],sk[MAX_SK];
    uint8_t a[KEY_BYTES],b[KEY_BYTES];
    bool ok=key_body(seed,pk,sk) && seal(pk,m,ct,a) && unseal(sk,part(ct,ctlen()),b) &&
            CRYPTO_memcmp(a,b,KEY_BYTES)==0;
    OPENSSL_cleanse(sk,sizeof(sk));
    ce_close(state);
    return end_job(ok ? CE_OK : CE_ERROR);
}
