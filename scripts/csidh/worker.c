/* One fresh, passive CSIDH research instance per process. No key inputs. */
#include "ce_kem.h"
#include <openssl/crypto.h>
#include <stdio.h>
#include <sys/resource.h>
#include <unistd.h>

static void limit(int kind, rlim_t ceiling) {
    struct rlimit cap;
    if (getrlimit(kind, &cap)) _exit(70);
    if (cap.rlim_cur == RLIM_INFINITY || cap.rlim_cur > ceiling) cap.rlim_cur = ceiling;
    if (setrlimit(kind, &cap)) _exit(70);
}

int main(int argc, char **argv) {
    if (argc != 2 || strlen(argv[1]) != 4) return 64;
    for (int i = 0; i < 4; ++i) {
        if (argv[1][i] < '0' || argv[1][i] > '9') return 64;
    }
    /* Decimal nnLL. ce_open independently checks L against the exact field. */
    char label[] = {argv[1][0], argv[1][1], 0};
    int n = 10*(label[0]-'0') + (label[1]-'0');
    size_t len = (size_t)(10*(argv[1][2]-'0') + (argv[1][3]-'0'));
    if (n < 11 || n > 74 || !len || len > 64) return 64;
    limit(RLIMIT_CORE, 0);
    limit(RLIMIT_CPU, 8);
    limit(RLIMIT_FSIZE, 4096);
    limit(RLIMIT_STACK, 8*1024*1024);
#ifndef __APPLE__
    limit(RLIMIT_AS, 512UL*1024*1024);
#endif
    alarm(10);

    ce_parameter parameter = {"n", "integer", label};
    ce_config config = {"csidh-action-v1", &parameter, 1, {len, n+len, len, 32}};
    void *domain = NULL;
    unsigned char pk[64], ct[64], sk[138], target[32], received[32];
    ce_buffer pub = {pk,len,0}, priv = {sk,n+len,0}, ciphertext = {ct,len,0};
    ce_buffer sender = {target,32,0}, receiver = {received,32,0};
    int status = 70;
    if (ce_open(&config, &domain) != CE_OK ||
        ce_keygen(domain, &pub, &priv) != CE_OK || pub.length != len ||
        priv.length != n+len || memcmp(sk+n, pk, len) ||
        ce_encapsulate(domain, (ce_input){pk,len}, &ciphertext, &sender) != CE_OK ||
        ciphertext.length != len || sender.length != 32 ||
        ce_decapsulate(domain, (ce_input){sk,n+len}, (ce_input){ct,len}, &receiver) != CE_OK ||
        receiver.length != 32) goto done;
    unsigned char header[] = {'C','S','K','1', (unsigned char)n, (unsigned char)len,
                              CRYPTO_memcmp(target, received, 32) == 0};
    /* Private framing on the parent pipe. Only pk and ct go to the browser. */
    if (fwrite(header, 1, sizeof(header), stdout) == sizeof(header) &&
        fwrite(pk, 1, len, stdout) == len && fwrite(ct, 1, len, stdout) == len &&
        fwrite(target, 1, 32, stdout) == 32 && !fflush(stdout)) status = 0;
done:
    ce_close(domain);
    OPENSSL_cleanse(sk, sizeof(sk));
    OPENSSL_cleanse(target, sizeof(target));
    OPENSSL_cleanse(received, sizeof(received));
    return status;
}
