"""The opt-in integration tests: the only tests that contact the real Hub.

They run only through `HFRAID_INTEGRATION=1 make test-integration` and touch
three tiny public repositories confirmed on 2026-11-25 (MILESTONES.md section 7).
A real model is never downloaded: the largest file pulled is 1.2 MB.
"""
