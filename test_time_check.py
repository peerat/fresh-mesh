import unittest
from unittest.mock import patch
import time_check as tc


def values(offsets,err=0.1):
    return {i:dict(offset_s=offset,uncertainty_s=err) for i,offset in enumerate(offsets,1)}


class TimeCheck(unittest.TestCase):
    def test_return_after_outage(self):
        data=values([0.06,-920.57,0.02])
        result=tc.assess(data,False)
        self.assertEqual(result['state'],'divergent')
        self.assertGreater(result['max_peer_difference_s'][0],920)

    def test_reference(self):
        data=values([900,900,900])
        self.assertEqual(tc.assess(data,False)['state'],'ok')
        self.assertEqual(tc.assess(data,True)['state'],'divergent')

    def test_measurement(self):
        self.assertEqual(tc.assess(values([0,1.9,0]),True)['state'],'uncertain')
        self.assertEqual(tc.assess(values([0,0.1,0]),True)['state'],'ok')
        self.assertEqual(tc.assess(values([0,0.1]),True)['state'],'incomplete')
        with self.assertRaises(ValueError):
            tc.assess(values([0,0.1,float('nan')]),True)

    def test_roles_are_insufficient(self):
        result=dict(nodes=values([0,-920,0]),expected_sources=True)
        with patch.object(tc.mesh_time,'status',return_value=result),patch.object(tc,'host_synced',return_value=True):
            self.assertFalse(tc.status(None,[])['healthy'])
