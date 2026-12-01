#!/usr/bin/env python3
"""Offline Boolean-operation witnesses for the DH/RSA accounting appendix.

This counts the stated bit algorithms, not Python instructions or peak Python
memory. Integer arithmetic in the test oracle is separate from the measured
algorithms. No registry, database, network, private keys or challenges are used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models import common as budget


def bits(value, width):
    if not 0 <= value < 1 << width:
        raise ValueError("Integer does not fit the declared width")
    return [(value >> i) & 1 for i in range(width)]


def integer(value):
    return sum(bit << i for i, bit in enumerate(value))


class Gates:
    def __init__(self):
        self.operations = 0

    def xor(self, a, b):
        self.operations += 1
        return a ^ b

    def land(self, a, b):
        self.operations += 1
        return a & b

    def lor(self, a, b):
        self.operations += 1
        return a | b

    def inv(self, a):
        self.operations += 1
        return 1 - a

    def transfer(self, value):
        # One bit at a time, at fixed public addresses. No dynamic addressing.
        for _ in value:
            self.operations += 1
        return list(value)

    def add(self, a, b, carry=0):
        assert len(a) == len(b)
        out = []
        for x, y in zip(a, b):
            t = self.xor(x, y)
            out.append(self.xor(t, carry))
            carry = self.lor(self.land(x, y), self.land(t, carry))
        return out, carry

    def subtract(self, a, b):
        out, carry = self.add(a, [self.inv(x) for x in b], 1)
        return out, self.inv(carry)

    def select(self, s, a, b):
        assert len(a) == len(b)
        return [self.xor(y, self.land(s, self.xor(x, y))) for x, y in zip(a, b)]

    def tick(self, counter, end):
        """Actual ripple increment/comparison, including the branch flag."""
        counter, _ = self.add(counter, bits(1, len(counter)))
        _, borrow = self.subtract(counter, bits(end, len(counter)))
        self.inv(borrow)
        return counter

    def multiply(self, a, b):
        # Add/shift multiplier: only the upper half needs a ripple addition.
        w = len(a)
        product = [0] * (2 * w)
        counter = bits(0, w.bit_length() + 1)
        for bit in a:
            selected = [self.land(bit, x) for x in b] + [0]
            upper, _ = self.add(product[w:] + [0], selected)
            product = (product[:w] + upper)[1:]
            counter = self.tick(counter, w)
        return product

    def divide(self, a, divisor):
        if not any(divisor):
            raise ValueError("Division by zero")
        w = len(a)
        remainder, quotient = [0] * (w + 1), [0] * w
        counter = bits(0, w.bit_length() + 1)
        for index in reversed(range(w)):
            shifted = [a[index]] + remainder[:-1]
            difference, borrow = self.subtract(shifted, divisor + [0])
            remainder = self.select(borrow, shifted, difference)
            quotient[index] = self.inv(borrow)
            counter = self.tick(counter, w)
        return quotient, remainder[:w]

    def mod_add(self, a, b, modulus):
        w = len(a)
        total, _ = self.add(a + [0], b + [0])
        reduced, borrow = self.subtract(total, modulus + [0])
        return self.select(borrow, total, reduced)[:w]

    def mod_multiply(self, a, b, modulus):
        w = len(a)
        accumulator, term = [0] * w, list(a)
        counter = bits(0, w.bit_length() + 1)
        for bit in b:
            candidate = self.mod_add(accumulator, term, modulus)
            accumulator = self.select(bit, candidate, accumulator)
            term = self.mod_add(term, term, modulus)
            counter = self.tick(counter, w)
        return accumulator

    def power(self, base, exponent, modulus):
        w, e = len(base), len(exponent)
        accumulator = bits(1, w)
        counter = bits(0, e + 1)
        for bit in reversed(exponent):
            square = self.mod_multiply(accumulator, accumulator, modulus)
            product = self.mod_multiply(square, base, modulus)
            accumulator = self.select(bit, product, square)
            counter = self.tick(counter, e)
        return accumulator

    def word_xor(self, *words):
        value = list(words[0])
        for other in words[1:]:
            value = [self.xor(a, b) for a, b in zip(value, other)]
        return value

    def word_add(self, *words):
        value = list(words[0])
        for other in words[1:]:
            value, _ = self.add(value, other)
        return value

    def sha256(self, message):
        # FIPS 180-4 constants. Rotations/zero padding are fixed public wiring.
        initial = (0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                   0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19)
        constants = (
            0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
            0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
            0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
            0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
            0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
            0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
            0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
            0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2)
        original = [bit for byte in message for bit in bits(byte, 8)]
        self.transfer(original)
        padded = message + b'\x80'
        padded += b'\x00' * ((56 - len(padded)) % 64)
        padded += (8 * len(message)).to_bytes(8, 'big')
        state = [bits(x, 32) for x in initial]
        rotate = lambda x, n: x[n:] + x[:n]
        shift = lambda x, n: x[n:] + [0] * n
        block_count = len(padded) // 64
        block_counter = bits(0, block_count.bit_length() + 1)
        for block_start in range(0, len(padded), 64):
            block = padded[block_start:block_start + 64]
            block_bits = [bit for byte in block for bit in bits(byte, 8)]
            self.transfer(block_bits)
            self.transfer(block_bits)
            words = [bits(int.from_bytes(block[i:i + 4], 'big'), 32) for i in range(0, 64, 4)]
            for i in range(16, 64):
                s0 = self.word_xor(rotate(words[i-15], 7), rotate(words[i-15], 18), shift(words[i-15], 3))
                s1 = self.word_xor(rotate(words[i-2], 17), rotate(words[i-2], 19), shift(words[i-2], 10))
                words.append(self.word_add(words[i-16], s0, words[i-7], s1))
            a,b,c,d,e,f,g,h = state
            counter = bits(0, 8)
            for i in range(64):
                s1 = self.word_xor(rotate(e, 6), rotate(e, 11), rotate(e, 25))
                choice = self.select_words(e, f, g)
                t1 = self.word_add(h, s1, choice, bits(constants[i], 32), words[i])
                s0 = self.word_xor(rotate(a, 2), rotate(a, 13), rotate(a, 22))
                majority = [self.lor(self.land(x, y), self.land(z, self.xor(x, y))) for x,y,z in zip(a,b,c)]
                t2 = self.word_add(s0, majority)
                a,b,c,d,e,f,g,h = self.word_add(t1,t2),a,b,c,self.word_add(d,t1),e,f,g
                counter = self.tick(counter, 64)
            state = [self.word_add(old, new) for old, new in zip(state, (a,b,c,d,e,f,g,h))]
            block_counter = self.tick(block_counter, block_count)
        output = b''.join(integer(word).to_bytes(4, 'big') for word in state)
        self.transfer([bit for word in state for bit in word])
        return output

    def select_words(self, selectors, a, b):
        return [self.xor(y, self.land(s, self.xor(x, y))) for s,x,y in zip(selectors,a,b)]


def check():
    results = {}

    def case(name, allowed, run, expected, label):
        meter = Gates()
        found = run(meter)
        if found != expected:
            raise AssertionError((name, label, "incorrect result", found, expected))
        if meter.operations > allowed:
            raise AssertionError((name, label, "budget exceeded", meter.operations, allowed))
        row = results.setdefault(name, {"cases": 0, "max_observed_fraction": 0, "max_case": None})
        row['cases'] += 1
        if meter.operations / allowed > row['max_observed_fraction']:
            row.update(max_observed_fraction=meter.operations / allowed,
                       max_case={"input": label, "operations": meter.operations, "budget": allowed})

    rng = random.Random(20261130)
    for w in (1,2,3,4,8,17,32,64):
        pairs = [(a,b) for a in range(1 << w) for b in range(1 << w)] if w <= 4 else [(rng.getrandbits(w),rng.getrandbits(w)) for _ in range(4)]
        for a,b in pairs:
            aa,bb = bits(a,w), bits(b,w)
            case('add',budget.add_bits(w),lambda g:integer(g.add(aa,bb)[0]),(a+b) % (1 << w),[w,a,b])
            case('subtract',budget.sub_bits(w),lambda g:tuple((integer(x) if isinstance(x,list) else x) for x in g.subtract(aa,bb)),((a-b) % (1 << w),int(a<b)),[w,a,b])
            case('multiply',budget.mul_bits(w),lambda g:integer(g.multiply(aa,bb)),a*b,[w,a,b])
            for s in (0,1):
                case('select',budget.mux_bits(w),lambda g:integer(g.select(s,aa,bb)),a if s else b,[w,s,a,b])
            if b:
                case('divide',budget.divmod_bits(w),lambda g:tuple(integer(x) for x in g.divide(aa,bb)),divmod(a,b),[w,a,b])
        modular = [(q,a,b) for q in range(2,1 << w) for a in range(q) for b in range(q)] if w <= 4 else [(q := rng.randrange(2,1 << w),rng.randrange(q),rng.randrange(q)) for _ in range(4)]
        for q,a,b in modular:
            aa,bb,qq = bits(a,w),bits(b,w),bits(q,w)
            case('mod_add',budget.mod_add(w),lambda g:integer(g.mod_add(aa,bb,qq)),(a+b)%q,[w,q,a,b])
            case('mod_multiply',budget.mul_mod(w),lambda g:integer(g.mod_multiply(aa,bb,qq)),a*b%q,[w,q,a,b])
        powers = [(q,a,e) for q in range(2,1 << w) for a in range(q) for e in (0,1,2,7)] if w <= 4 else [(q := rng.randrange(2,1 << w),rng.randrange(q),rng.randrange(16)) for _ in range(2)]
        for q,a,e in powers:
            eb = max(1,e.bit_length())
            case('power',budget.pow_mod(w,eb),lambda g:integer(g.power(bits(a,w),bits(e,eb),bits(q,w))),pow(a,e,q),[w,q,a,e])
    for message in (b'',b'abc',b'a'*55,b'a'*56,b'a'*64,bytes(range(100))):
        case('sha256',budget.sha256(len(message)),lambda g:g.sha256(message).hex(),hashlib.sha256(message).hexdigest(),message.hex())
    return {"format":"crucible-bit-primitive-audit-v1", "seed":20261130,
            "model_id":budget.MODEL_ID, "results":results,
            "limitations":["Finite witnesses supplement the all-width mathematical derivations; they do not prove arbitrary programs correct.",
                           "Counts are Boolean operations and fixed-address bit transfers, not CPython runtime.",
                           "Peak bit storage, table control and configuration setup are manual liveness/accounts in the appendix, not measured here.",
                           "SHA-512 and SHA3/SHAKE are not covered by this DH/RSA audit."],
            "sources":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
                       (Path(__file__).resolve(),ROOT/'crucible/attack_models/common.py',ROOT/'docs/attack-cost-accounting.txt')}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--check', type=Path)
    args = parser.parse_args()
    report = check()
    if args.check and json.loads(args.check.read_text()) != report:
        raise SystemExit('The saved primitive audit does not match this run')
    if args.output:
        args.output.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    print(json.dumps({"cases":sum(x['cases'] for x in report['results'].values()),
                      "primitives":len(report['results']),"all_observed_counts_within_budgets":True}))
