import unittest
from unittest.mock import patch
import audit,parse,sources

class Tests(unittest.TestCase):
    def test_group(self):
        d=parse.plain('Example [1–2, 4].\nReferences\n[1] abc\n[2] def\n[3] ghi\n[4] jkl','PDF')
        self.assertEqual([bool(r['context']) for r in d['refs']],[True,True,False,True])

    def test_year(self):
        r=parse.ref('Kaji','5',title='Effects of myokines on bone',doi='10.1038/bonekey.2016.48',year='2160')
        a=dict(url='example',title=r['title'],years=['2016'],doi=r['doi'])
        audit.verify(r,({},{},{r['doi']:a}), '',False)
        self.assertIn('2160',r['findings'][0]['detail'])
        self.assertEqual(r['year'],'2160')

    def test_unknown(self):
        r=parse.ref('Unknown author (2022)','1')
        audit.verify(r,({},{},{}),'',False)
        self.assertEqual(r['findings'][0]['level'],'unknown')

    @patch('sources.fetch',return_value=b'{"results":[]}')
    def test_batching(self,fetch):
        refs=[parse.ref('10.1234/'+str(i),i) for i in range(21)]
        sources.openalex(refs+refs)
        self.assertEqual(fetch.call_count,2)
