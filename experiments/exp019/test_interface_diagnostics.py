import unittest

from experiments.exp012.validation import independent_csr

from .integrated_host import encode
from .integrated_kernel import PELayout
from .integrated_output import pack, unpack
from .interface_kernel import DONE, EMPTY, SPILLED, KeyKernel
from .interface_output import canonical
from .key_last import prepare
from .pe import Precision
from .phase3 import validate
from .reference import canonical_arrays, reference
from .test_integration import fixture


class I6Layout(PELayout):
    @property
    def precision(self):
        # Diagnostic arithmetic with the same external field contract.
        return Precision(self.fraction, 6)


class InterfaceDiagnostics(unittest.TestCase):
    def test_fifo_victim_and_cleared_address(self):
        d,_,_,_=encode(fixture(),18,"B0")
        flags,_=prepare(d)
        k=KeyKernel(d,flags,18,4,"M0","B",slots=2)
        k.initialize()
        first=k.allocate(0,EMPTY)
        second=k.allocate(1,EMPTY)
        k.slot_states[first]=(7,True)
        k.slot_states[second]=(9,False)
        self.assertEqual(int(k.lookup[0]),first)
        third=k.allocate(2,EMPTY)
        self.assertEqual(third,first)
        self.assertEqual(int(k.lookup[0]),SPILLED)
        self.assertEqual(k.layout.unpack(k.key_spill.read(0)),(7,True))
        self.assertEqual(k.slot_states[third],(0,False))
        self.assertEqual(list(k.pending),[1,2])

    def test_i6_spilled_state_against_python_integer_reference(self):
        p=fixture()
        x=p.work.counts
        contributions=[(int(cell),int(bin_),int(x.indices[i]),int(x.data[i]),float(weight))
                       for bin_,cell,weight in zip(p.work.bins,p.work.cells,p.work.weights)
                       if weight!=0 for i in range(x.indptr[bin_],x.indptr[bin_+1])]
        for f,w in ((18,4),(23,5),(23,8)):
            d,_,_,_=encode(p,f,"C3")
            flags,_=prepare(d)
            for policy in ("B","C"):
                k=KeyKernel(d,flags,f,w,"M1",policy,slots=1,row=1)
                k.layout=I6Layout(f"F{f}",width=w)
                r=k.run()
                if policy=="B":
                    obs,_=canonical(k.records,(5,6),f,w)
                else:
                    obs=unpack(pack(r["csr"],(5,6),f,w),(5,6),f,w)
                gold=canonical_arrays(reference(contributions,f,6),(5,6))
                validate(obs,gold)
                self.assertGreater(k.stats["reloads"],0)
                self.assertTrue(obs["overflow"][0])

    def test_failed_handoff_does_not_free_a_slot(self):
        class RefusingSink(KeyKernel):
            def accept(self,cell,gene,state):
                raise RuntimeError("Sink refused")

        p=fixture()
        d,_,_,_=encode(p,18,"B0")
        flags,_=prepare(d)
        k=RefusingSink(d,flags,18,4,"M0","B",slots=1)
        with self.assertRaisesRegex(RuntimeError,"Sink refused"):
            k.run()
        self.assertEqual(k.completed,0)
        self.assertEqual(len(k.free),0)
        gene,addr=next(iter(k.pending.items()))
        self.assertNotEqual(k.lookup[gene],DONE)
        self.assertIsNotNone(k.slot_states[addr])

    def test_c_exactly_filled_row_drains_without_spill(self):
        p=fixture()
        d,order,_,_=encode(p,18,"C3")
        flags,_=prepare(d)
        k=KeyKernel(d,flags,18,4,"M1","C",slots=4,row=6)
        r=k.run()
        self.assertEqual(k.stats["peak_row_entries"],6)
        self.assertEqual(k.stats["row_spill_cells"],0)
        validate(r["csr"],independent_csr(p.work,order,"F18","value")[0])
