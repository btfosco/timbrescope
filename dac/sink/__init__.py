"""The sinks that carry a signal to a DAC [design 4.1]: the interface and the conditions of [design 6.1] (base),
restore records and their guard process (restore, guard), the simulated sink and the test-file sink. The interface,
the conditions and the guard are the program's own [design 4.1, 6.1]. No audio device of the computer is opened: that
backend waits for the bench trial with a real DAC [design 4.2]. Nothing is imported here, so the guard starts
quickly."""
