"""MuMu independent account automation, explicit calibration required."""
__version__ = '1.12.14'

# 2026-11-11 memory: numpy's OpenBLAS reserved ~480 MB of thread buffers for 16
# threads at import. No code here uses BLAS (no dot/matmul/linalg); OpenCV keeps
# its own threading. Must run before numpy is first imported.
import os as _os
for _name in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    _os.environ.setdefault(_name, '1')
