"""Esme 11-03 ruling (c): lay() writes no -0.0. eigh's last-bit noise (e.g. -4.6e-17) rounds to -0.0 in the info's grain / up /
matrix, and json.dumps writes "-0.0" - those bytes are hashed into the laid model's asset names; the Rust port's exact zeros give
0.0. lay() now turns every -0.0 in info into 0.0 (the same value), so both sides write the same bytes."""
import json, os, sys, unittest
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from cozy.vector import two_sided as ts


def box(x, y, z):
    v = np.array([[i * x, j * y, k * z] for i in (0, 1) for j in (0, 1) for k in (0, 1)], float)
    f = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    return v[np.array(f)]


def negzeros(o, at=''):
    if isinstance(o, float):
        return [at] if o == 0 and np.signbit(o) else []
    if isinstance(o, dict):
        return [p for k, v in o.items() for p in negzeros(v, f'{at}.{k}')]
    if isinstance(o, (list, tuple)):
        return [p for i, v in enumerate(o) for p in negzeros(v, f'{at}[{i}]')]
    return []


class LayNegZero(unittest.TestCase):
    def test_lay_info_has_no_negative_zero(self):
        for T in (box(1.5, 4.0, 1.0), box(1.5, 4.0, 1.0) + [0.3, -0.2, 0.1]):
            infos = [ts.lay(T, 5.5, 8, 1.25)[2], ts.lay(T, 5.5, 8, 1.25, grain='+y', up='+z', grain_axis='x')[2]]
            infos += [li for _, _, li in ts.lay_candidates(T, 5.5, 8, 1.25)]
            for li in infos:
                self.assertEqual(negzeros(li), [], json.dumps(li))
                self.assertNotIn('-0.0,', json.dumps(li).replace('-0.0]', '-0.0,'))


if __name__ == '__main__':
    unittest.main()
