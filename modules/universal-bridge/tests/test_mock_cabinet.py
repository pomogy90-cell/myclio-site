"""Server-side fixture tests, independently of browser availability."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.request import urlopen, Request
from urllib.parse import urlencode
from urllib.error import HTTPError
import json

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.browser_mock import MockCabinet
from core.mock_worker import LostResponse
from core.store import StoreError
from test_durable_store import event, TENANT

class CabinetTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"cabinet.db"
        self.c=MockCabinet(self.path,"dikidi",page_size=2)
        self.addCleanup(self.c.close)

    def test_persistent_save_and_lost_response(self):
        self.c.lose_next_response=True
        with self.assertRaises(LostResponse):
            self.c.save(TENANT,"create","","",event())
        d=MockCabinet(self.path,"dikidi")
        self.addCleanup(d.close)
        self.assertEqual(d.writes,1)
        self.assertIn("myclio-evt-1",d.render(TENANT,1))

    def test_cas_and_scope(self):
        t=self.c.save(TENANT,"create","","",event())
        with self.assertRaisesRegex(StoreError,"MOCK_STALE_TARGET"):
            self.c.save(TENANT,"update",t,"wrong",event())
        with self.assertRaisesRegex(StoreError,"MOCK_SCOPE"):
            self.c.save("synthetic-other","create","","",event())
        self.assertEqual(self.c.writes,1)

    def test_pagination_snapshot_revision(self):
        for i in range(5): self.c.seed(event(i,origin="dikidi"))
        a=self.c.render(TENANT,1)
        b=self.c.render(TENANT,3)
        self.assertIn("1|3|5|",a)
        self.assertIn("3|3|5|",b)
        self.assertNotIn("dikidi-4",a)
        self.assertIn("dikidi-4",b)
        self.assertIn("1|1|0|",self.c.render("synthetic-other",1))
        x=event(1,origin="dikidi"); x["source_revision"]="changed"
        self.c.seed(x)
        self.assertNotEqual(a,self.c.render(TENANT,1))

    def test_http_visible_form_and_rejected_scope(self):
        url=self.c.url+"?"+urlencode({"tenant":TENANT,"page":1})
        with urlopen(url,timeout=3) as r:
            self.assertIn("Save synthetic booking",r.read().decode())
        body=urlencode({"operation":"create","target":"","revision":"","source":json.dumps(event())}).encode()
        with urlopen(Request(url,data=body),timeout=3) as r:
            self.assertIn("saved-id",r.read().decode())
        self.assertEqual(self.c.writes,1)
        with self.assertRaises(HTTPError) as err:
            urlopen(self.c.url+"?tenant=real&page=1",timeout=3)
        self.assertEqual(err.exception.code,400)

    def test_cancellation_requires_existing_mapping(self):
        e=event(); e["operation"]="cancel"; e["record"]["state"]="cancelled"
        with self.assertRaisesRegex(StoreError,"MOCK_OPERATION"):
            self.c.save(TENANT,"create","","",e)
        self.assertEqual(self.c.writes,0)

    def test_dom_faults_visible(self):
        self.c.seed(event(origin="dikidi"))
        self.c.incomplete=True
        self.c.broken_ui=True
        html=self.c.render(TENANT,1)
        self.assertIn("unexpected",html)
        self.assertNotIn('data-testid="booking"',html)
        self.assertIn("1|1|1|",html)
