import unittest

import numpy as np
from scipy.sparse import csr_matrix

from experiments.exp012.formats import Capacity
from experiments.exp012.validation import independent_csr
from experiments.exp012.workload import Workload

from .integrated_host import audit, encode
from .integrated_kernel import CellKernel, PELayout, capacity
from .integrated_output import pack, unpack
from .integrated_system import system
from .phase3 import validate
from types import SimpleNamespace


def fixture():
    x=csr_matrix([[65535,2,3,0,0,0], [1,0,0,4,5,6], [0,0,0,0,0,0],
                  [2,0,0,0,0,0]])
    work=Workload(x,np.array([0,1,2,3,2,1]),np.array([0,0,0,1,2,3]),
                  np.array([1.,.5,1.,0.,1.,1.]),5)
    return SimpleNamespace(work=work,xy=np.column_stack((np.arange(4),np.zeros(4))))


class IntegrationTests(unittest.TestCase):
    def test_roundtrip_spill_and_cell_retirement(self):
        prepared=fixture()
        cap=Capacity(1912,256,56,1024,256,128,128,64)
        for f,w in ((18,4),(23,5),(23,8)):
            results=[]
            for name in ("B0","C3"):
                with self.subTest(f=f,w=w,format=name):
                    data,order,sizes,_=encode(prepared,f,name)
                    equal=len(data)==sum(sizes.values())
                    self.assertTrue(equal)
                    audit(data,prepared,order,f)
                    model=CellKernel(data,f,w,"M0",cap=cap,events=True)
                    r=model.run()
                    d=model.demands(r)
                    gold=independent_csr(prepared.work,order,f"F{f}","value")[0]
                    output=pack(r["csr"],(5,6),f,w)
                    results.append(validate(unpack(output,(5,6),f,w),gold))
                    self.assertEqual(model.external_segments,1)
                    self.assertGreater(d["partial_read"],0)
                    self.assertGreater(d["partial_write"],0)
                    self.assertEqual(d["d2h_bytes"],len(output))
                    self.assertTrue(r["csr"]["overflow"][0])
                    self.assertEqual(r["csr"]["indptr"],[0,6,6,6,10,10])
                    self.assertEqual(r["live"],dict(resident=0,spilled=0,temporary=0))
                    self.assertEqual(model.lifecycle[:4],[(0,"edge_received",3),
                                     (0,"updates_committed",2),(0,"drain",3),
                                     (0,"output_accepted_and_released",3)])
                    self.assertIn((1,"updates_committed",None),model.lifecycle)
            self.assertEqual(results[0],results[1])

    def test_invalid_packets_precision_and_padding(self):
        data,_,_,_=encode(fixture(),23,"C3")
        with self.assertRaises(ValueError):
            CellKernel(b"bad"+data[3:],23,5,"M1")
        with self.assertRaises(ValueError):
            CellKernel(data,18,4,"M1")
        csr=dict(indptr=[0,1],indices=[0],values=[1],overflow=[True])
        blob=pack(csr,(1,1),23,8)
        with self.assertRaises(ValueError):
            unpack(blob,(1,1),23,5)
        for pos in (84,95):
            bad=bytearray(blob)
            bad[pos]=255
            with self.assertRaises(ValueError):
                unpack(bytes(bad),(1,1),23,8)

    def test_memory_partition_and_event_engine(self):
        for m in ("M0","M1"):
            c=capacity(m)
            self.assertEqual(c.reserve+c.cache+c.accumulator,65536)
        data,_,_,_=encode(fixture(),18,"B0")
        kernel=CellKernel(data,18,4,"M0")
        r=kernel.run()
        modeled=system(kernel.demands(r),18,4,r["peak"]["total"]+84,1000,1000)
        self.assertEqual(len(modeled["events"]["events"]),14)
        self.assertLessEqual(modeled["events"]["peak"]["sram"],65536)

    def test_precision_boundaries(self):
        for f,w in ((18,4),(23,5),(23,8)):
            layout=PELayout(f"F{f}",width=w)
            cap=(1<<(11+f))-1
            self.assertEqual(layout.accumulate((cap-1,False),1),(cap,False))
            state=layout.accumulate((cap,False),1)
            self.assertEqual(layout.accumulate(layout.unpack(layout.pack(state)),0),(cap,True))
