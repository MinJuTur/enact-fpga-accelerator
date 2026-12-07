import unittest

import numpy as np

from experiments.exp012.validation import independent_csr
from .integrated_host import encode
from .integrated_output import pack,unpack
from .interface_kernel import KeyKernel,partition
from .interface_output import canonical
from .key_last import prepare,verify
from .phase3 import validate
from .test_integration import fixture


def forced():
    output=[]
    source=fixture()
    for f,w in ((18,4),(23,5),(23,8)):
        for policy in ("B","C"):
            data,order,_,_=encode(source,f,"C3")
            sideband,_=prepare(data)
            k=KeyKernel(data,sideband,f,w,"M1",policy,slots=1,row=1)
            result=k.run()
            demand=k.demands(result)
            if policy=="B":
                decoded,_=canonical(k.records,(5,6),f,w)
            else:
                wire=pack(result["csr"],(5,6),f,w)
                decoded=unpack(wire,(5,6),f,w)
            gold=independent_csr(source.work,order,f"F{f}","value")[0]
            hashes=validate(decoded,gold)
            if not k.stats["spills"] or not k.stats["reloads"] or not decoded["overflow"][0]:
                raise AssertionError("Forced spill did not exercise overflow")
            if policy=="C" and not k.stats["row_spill_cells"]:
                raise AssertionError("Forced C row overflow not exercised")
            output.append(dict(f=f,width=w,policy=policy,status="PASS",hashes=hashes,
                               stats=k.stats,live=result["live"],demand=demand))
    return output


class InterfacesTests(unittest.TestCase):
    def test_forced_widths_spill_and_sticky(self):
        self.assertEqual(len(forced()),6)

    def test_bad_last_and_early_cell_drain(self):
        data,_,_,_=encode(fixture(),18,"B0")
        side,_=prepare(data)
        invalid=bytearray(side)
        invalid[64]|=1  # gene zero has a later contribution
        model=KeyKernel(data,bytes(invalid),18,4,"M0","B")
        with self.assertRaisesRegex(ValueError,"after key last"):
            model.run()
        invalid=bytearray(side)
        invalid[65]&=~1
        with self.assertRaisesRegex(ValueError,"unfinished key|Sideband count"):
            KeyKernel(data,bytes(invalid),18,4,"M0","C").run()
        model=KeyKernel(data,side,18,4,"M0","C")
        model.memory.edge=1
        with self.assertRaisesRegex(ValueError,"Premature"):
            model.finalize(0)
        with self.assertRaises(ValueError):
            verify(np.array([1,2,1]),np.array([1,1,0]))

    def test_partition_fixed_capacity(self):
        for mem in ("M0","M1"):
            for policy in ("B","C"):
                cap,p=partition(mem,policy,18085)
                self.assertEqual(cap.reserve+cap.cache+cap.accumulator,65536)
                self.assertEqual(cap.accumulator,p["slots"]*16+p["row"])
                self.assertEqual(p["lookup"],36170)
                with self.assertRaisesRegex(ValueError,"Capacity requires"):
                    partition(mem,policy,65536)

    def test_duplicate_or_truncated_record_is_rejected(self):
        data,_,_,_=encode(fixture(),23,"C3")
        side,_=prepare(data)
        k=KeyKernel(data,side,23,5,"M1","B")
        k.run()
        blob=k.records
        self.assertEqual(k.stats["staging_peak"],13)
        with self.assertRaisesRegex(ValueError,"count"):
            canonical(blob[:-1],(5,6),23,5)
        bad=bytearray(blob)
        bad[77:90]=bad[64:77]
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            canonical(bad,(5,6),23,5)
