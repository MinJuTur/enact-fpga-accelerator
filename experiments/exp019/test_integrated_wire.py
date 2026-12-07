import unittest
from types import SimpleNamespace

import numpy as np
from scipy.sparse import csr_matrix

from experiments.exp012.formats import Capacity
from experiments.exp012.workload import Workload
from experiments.exp014 import compressed, wire

from .integrated_host import encode
from .integrated_kernel import CellKernel


class WireAndCacheTests(unittest.TestCase):
    def test_q_zero_final_edge_drains_resident_row(self):
        x=csr_matrix([[3],[9]])
        work=Workload(x,np.array([0,1]),np.array([0,0]),np.array([1.,2.0**-25]),2)
        data,_,_,_=encode(SimpleNamespace(work=work,xy=np.array([[0,0],[1,0]])),18,"B0")
        kernel=CellKernel(data,18,4,"M0",events=True)
        result=kernel.run()
        self.assertEqual(result["csr"]["indptr"],[0,1,1])
        self.assertEqual(result["csr"]["values"],[3<<18])
        self.assertEqual(kernel.lifecycle,[(0,"edge_received",2),(0,"updates_committed",1),
                                          (0,"drain",2),(0,"output_accepted_and_released",2)])
        self.assertEqual(kernel.demands(result)["inactive_contributions"],1)

    def test_last_16_bit_gene_and_capacity_fallback(self):
        x=csr_matrix(([65535],([0],[65535])),shape=(1,65536))
        prepared=SimpleNamespace(work=Workload(x,np.array([0]),np.array([0]),np.array([1.]),1),
                                 xy=np.array([[0,0]]))
        data,_,_,_=encode(prepared,23,"C3")
        self.assertEqual(int(compressed.decode(data).entries[0]["gene"]),65535)
        prepared.work=Workload(csr_matrix(([1],([0],[65536])),shape=(1,65537)),
                               np.array([0]),np.array([0]),np.array([1.]),1)
        with self.assertRaisesRegex(ValueError,"Ineligible"):
            encode(prepared,23,"C3")
        packet=wire.Packet(23,2**32,1,1,np.array([],dtype="<u4"),np.array([0],dtype="<u8"),
                           np.array([],dtype=wire.ENTRY),np.array([],dtype=wire.EDGE))
        with self.assertRaisesRegex(ValueError,"dimensions"):
            wire.encode(packet)

    def test_actual_row_lru_and_evict(self):
        x=csr_matrix([[1],[2],[3]])
        prepared=SimpleNamespace(work=Workload(x,np.array([0,1,0,2,0,1]),np.arange(6),
                                              np.ones(6),6),xy=np.array([[0,0],[1,0],[2,0]]))
        data,_,_,_=encode(prepared,18,"C3")
        cap=Capacity(1708,44,64,1024,256,128,128,64)
        kernel=CellKernel(data,18,4,"M1",cap=cap)
        result=kernel.run()
        demand=kernel.demands(result)
        self.assertEqual((demand["cache_hits"],demand["cache_misses"],demand["cache_evictions"]),(2,4,2))
        self.assertEqual(result["csr"]["values"],[1<<18,2<<18,1<<18,3<<18,1<<18,2<<18])
        self.assertEqual(result["peak"]["cache"],44)
        self.assertEqual(len(kernel.rows),0)
