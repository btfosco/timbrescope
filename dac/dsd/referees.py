"""The two published 1-bit modulators the loop code is checked against before any profile is trusted
[design 5.5 "Published designs as referees"; the coefficients as the papers print them are also in the design's
companion rationale, R8].

SEVENTH_ORDER: Lipshitz and Vanderkooy's seventh-order error-feedback design "Lip7ZP" [Lipshitz & Vanderkooy 2001,
p.4], at 2.8224 MHz. The loop is their noise shaper of Fig. 1 with the mid-riser quantiser of Fig. 2 (outputs +-step/2,
[Lipshitz & Vanderkooy 2001, p.3]); they set the step to 1, and a DSD full-scale sine has amplitude a quarter step
[Lipshitz & Vanderkooy 2001, pp.4-5], which is 0 dB SA-CD [SA-CD Part 2 D.2]. H(z), printed in powers of z, is

    0.67147148261434210554 (z^2 - 1.8188518739882731732 z + 0.82800290523865701387)
                           (z^2 - 1.8703147300286237302 z + 0.88232721441979615814)
                           (z^2 - 1.9638172195444934487 z + 0.98421718272643295544)
    / [(z^2 - 1.912458 z + 0.935593) (z^2 - 1.804714 z + 0.8264) (z^2 - 1.737374 z + 0.758104) (z - 0.855219)]

(the paper prints the denominator's coefficients padded with zeros to twenty decimals; the values are the same).
Numerator of degree 6 over denominator of degree 7: dividing both by z^7 leaves z^-1 (the loop's one-sample delay)
times sections in z^-1. Pairing the numerator quadratics with the denominator quadratics in the order printed, then
the first-order section, then the gain, is this program's choice: the product, and so H, is the same in any pairing.

FIFTH_ORDER_FF: the fifth-order feed-forward design of [Reiss 2008, eq. 28, 29, p.55], which Reiss takes from his
reference [5] (Reefman, Reiss, Janssen and Sandler); noise transfer function corner at 80 kHz at 64 x 44.1 kHz,
outputs +-1, no resonators and no clippers, as published.
"""
from __future__ import annotations

from .reference import ChainLoop, ErrorFeedbackLoop

SEVENTH_ORDER_RATE = 2822400
SEVENTH_ORDER_0DB_SACD_AMP = 0.25       # step 1: full modulation is +-0.5, 0 dB SA-CD a peak of half of it
                                        # [SA-CD Part 2 D.2; Lipshitz & Vanderkooy 2001, p.5: full scale is step/4]

SEVENTH_ORDER = ErrorFeedbackLoop(
    sos=(
        (1.0, -1.8188518739882731732, 0.82800290523865701387, -1.912458, 0.935593),
        (1.0, -1.8703147300286237302, 0.88232721441979615814, -1.804714, 0.8264),
        (1.0, -1.9638172195444934487, 0.98421718272643295544, -1.737374, 0.758104),
        (1.0, 0.0, 0.0, -0.855219, 0.0),
    ),
    gain=0.67147148261434210554,
    step=1.0,
)

FIFTH_ORDER_FF_RATE = 2822400

FIFTH_ORDER_FF = ChainLoop(
    c=(0.5761069262, 0.1624753515, 0.0276093301, 0.0028053934, 0.0001360361),
    step=2.0,
)
