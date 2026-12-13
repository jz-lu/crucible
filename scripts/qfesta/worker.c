/* One disposable QFESTA exchange per process. No user-supplied keys. */
#include "ce_kem.h"
#include <openssl/crypto.h>
#include <stdio.h>
#include <sys/resource.h>
#include <unistd.h>

static void ceiling(int kind, rlim_t value) {
    struct rlimit r;
    if (getrlimit(kind,&r)) _exit(70);
    if (r.rlim_cur==RLIM_INFINITY || r.rlim_cur>value) r.rlim_cur=value;
    if (setrlimit(kind,&r)) _exit(70);
}

int main(int argc,char **argv) {
    if (argc!=2 || strlen(argv[1])!=7) return 64;
    const char *a=argv[1];
    for (int i=0; i<7; ++i) if (a[i]<'0' || a[i]>'9') return 64;
    unsigned t=100*(a[0]-'0')+10*(a[1]-'0')+a[2]-'0';
    unsigned f=10*(a[3]-'0')+a[4]-'0',s=10*(a[5]-'0')+a[6]-'0';
    if (t<10 || t>128 || !f || f>50 || !s || s>49) return 64;
    ceiling(RLIMIT_CORE,0);
    ceiling(RLIMIT_CPU,10);
    ceiling(RLIMIT_FSIZE,4096);
    ceiling(RLIMIT_STACK,8*1024*1024);
#ifndef __APPLE__
    ceiling(RLIMIT_AS,512UL*1024*1024);
#endif
    alarm(12);
    char name[4];
    snprintf(name,sizeof(name),"%u",t);
    size_t plen=8+2*f+3*s, slen=8+s+49+6*f+plen, clen=2*plen-8;
    ce_parameter parameter={"scale","integer",name};
    ce_config config={"qfesta-split-v1",&parameter,1,{plen,slen,clen,49}};
    unsigned char pk[255],sk[661],ct[502],sender[49],receiver[49];
    ce_buffer pub={pk,plen,0},priv={sk,slen,0},cipher={ct,clen,0};
    ce_buffer out={sender,49,0},test={receiver,49,0};
    void *state=NULL;
    int rc=70;
    if (ce_open(&config,&state)!=CE_OK ||
        ce_keygen(state,&pub,&priv)!=CE_OK || pub.length!=plen || priv.length!=slen ||
        CRYPTO_memcmp(sk+slen-plen,pk,plen) ||
        ce_encapsulate(state,(ce_input){pk,plen},&cipher,&out)!=CE_OK ||
        cipher.length!=clen || out.length!=49 ||
        ce_decapsulate(state,(ce_input){sk,slen},(ce_input){ct,clen},&test)!=CE_OK ||
        test.length!=49) goto done;
    /* The internal frame stays on the parent pipe. Preserve mismatches. */
    unsigned char hdr[]={'Q','F','K','1',(unsigned char)t,(unsigned char)f,
                         (unsigned char)s,CRYPTO_memcmp(sender,receiver,49)==0};
    if (fwrite(hdr,1,sizeof(hdr),stdout)==sizeof(hdr) &&
        fwrite(pk,1,plen,stdout)==plen && fwrite(ct,1,clen,stdout)==clen &&
        fwrite(sender,1,49,stdout)==49 && !fflush(stdout)) rc=0;
done:
    ce_close(state);
    OPENSSL_cleanse(sk,sizeof(sk));
    OPENSSL_cleanse(sender,sizeof(sender));
    OPENSSL_cleanse(receiver,sizeof(receiver));
    return rc;
}
