"""The two-clock analysis [design 8]: the DAC's clock fitted from the capture, resampling onto its grid, and the
turn-back procedures. AES17 asks that an acquisition whose rate can't be made the stimulus's be resampled at the
stimulus rate before the FFT [AES17 A.3.3]; how that is done here is the program's own method [design 8.1 to 8.6].

fit        the ratio and drift between the clocks [design 8.1], block phases [design 7.3], pilots and alignment
           [design 8.5]
resample   the grid and the Kaiser-windowed sinc resampler [design 8.2]
coherent   line lists, the coherent part and the remainder [design 8.3]
blocks     block checks against the fit [design 7.3] and the clock gate [design 8.4]
turnback   the second method, blocks turned back by their own fundamental [design 8.6]

Nothing is imported here: each module is imported by name (from dac.clock import fit)."""
