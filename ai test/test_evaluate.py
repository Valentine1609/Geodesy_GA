import json
import unittest
import numpy as np
from pathlib import Path
from evaluate import (clear_plan, inside_or_boundary, evaluate, jacobi_legacy,
                      normal_matrix, spectrum, read_json)

R=Path(__file__).resolve().parent
class Tests(unittest.TestCase):
    def test_polygon(self):
        poly=[np.array(v,dtype=float) for v in [[0,0],[10,0],[10,10],[0,10]]]
        self.assertTrue(inside_or_boundary(np.array([1.,1.]),poly))
        self.assertFalse(clear_plan(np.array([-2.,5.]),np.array([12.,5.]),[poly]))
        self.assertTrue(clear_plan(np.array([-2.,-2.]),np.array([12.,-2.]),[poly]))
        self.assertTrue(clear_plan(np.array([5.,-4.]),np.array([5.,0.]),[poly]))
    def test_planar_rigid(self):
        st={'T1':np.array([0.,0.]),'T2':np.array([10.,0.]),'T3':np.array([12.,10.])}
        gt={'G1':np.array([5.,5.]),'G2':np.array([2.,9.])}
        vis={k:list(gt) for k in st}
        pairs=[('T1','T2'),('T2','T3'),('T1','T3')]
        N,_=normal_matrix(st,gt,vis,2,2,'2d',pairs)
        r=spectrum(N,'2d')
        self.assertEqual(r['nullity'],3)
        self.assertGreater(r['K4_planar'],1.)
        self.assertTrue(np.allclose(N,N.T))
        # Both translations are in the null space.
        for x in [[1,0],[0,1]]:
            self.assertTrue(np.linalg.norm(N@np.tile(x,len(st)+len(gt)))<1e-4)
    def test_jacobi_2x2(self):
        A=np.array([[5.,2.],[2.,3.]])
        eig,_,res=jacobi_legacy(A)
        self.assertTrue(np.allclose(eig,np.linalg.eigvalsh(A)))
        self.assertLess(res,1e-12)
    def test_demo_3d(self):
        d,N=evaluate(read_json(R/'demo_scene.json'),read_json(R/'demo_design.json'),'3d','mask','source')
        self.assertEqual(d['matrix_observations']['station_station_distances'],15)
        self.assertEqual(d['covered_marks'],9)
        self.assertEqual(d['repeated_marks'],9)
        self.assertEqual(len(N),45)
        self.assertFalse(d['spectral']['legacy_converged'])
        self.assertGreater(d['spectral']['K8'],1.)
        self.assertNotAlmostEqual(d['spectral']['K8'],d['spectral']['K8_legacy_200'])
    def test_missing_heights(self):
        s=read_json(R/'demo_scene.json');s['marks'][0]['y_m']=None
        with self.assertRaises(ValueError):
            evaluate(s,read_json(R/'demo_design.json'),'3d','mask','source')
if __name__=='__main__':unittest.main()
