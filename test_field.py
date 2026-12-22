import unittest, json, field
from unittest.mock import patch
class Rules(unittest.TestCase):
    def setUp(self):
        self.rows=json.loads(field.REG.read_text())
    def test_inventory(self):
        self.assertTrue({1,2,3} <= field.check(self.rows))
    def test_duplicate(self):
        self.assertRaises(ValueError,field.check,self.rows+self.rows)
    def test_reserved(self):
        self.assertRaises(ValueError,field.check,[dict(self.rows[0],id=90)])
    def test_wifi(self):
        self.assertRaises(ValueError,field.check,[dict(self.rows[0],driver="wifi-qcom")])
    def test_poe(self):
        self.assertRaises(ValueError,field.check,[dict(self.rows[1],poe_out="ether5")])
    def test_new(self):
        a=field.propose(self.rows[:3],"hAP ax2")
        self.assertEqual((a["id"],a["role"]),(4,"candidate"))
    @patch("field.subprocess.run")
    def test_no_shell(self,run):
        self.assertRaises(ValueError,field.audit,"192.168.88.1","-oProxyCommand")
        run.assert_not_called()
