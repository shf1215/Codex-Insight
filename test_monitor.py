import datetime as dt
import json
import runpy
import tempfile
import unittest
from pathlib import Path

app = runpy.run_path(str(Path(__file__).with_name('monitor.pyw')))
base = 1800000000

def event(index, used=100, hit=99, reset=base+500, total=None):
    last = {'input_tokens': used}
    if hit is not None:
        last['cached_input_tokens'] = hit
    info = {'model_context_window': 260000, 'last_token_usage': last,
            'total_token_usage': {'input_tokens': (index if total is None else total)*1000}}
    quota = {'primary': {'window_minutes': 300, 'used_percent': 1, 'resets_at': reset}}
    return json.dumps({'timestamp': dt.datetime.fromtimestamp(base+index, dt.timezone.utc).isoformat(),
                       'type': 'event_msg', 'payload': {'type': 'token_count', 'info': info, 'rate_limits': quota}})

class MonitorTests(unittest.TestCase):
    def read(self, *lines):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'example.jsonl'
            path.write_text('\n'.join(lines), encoding='utf8')
            return app['readlog'](path)[0]

    def test_four_requests(self):
        rows = self.read(event(1,139988,0),event(2,140460,139985),
                         event(3,140982,140457),event(4,141969,140979))
        self.assertEqual([r.missed for r in rows],[990,525,475,139988])
        count, missed, ratio = app['summary'](rows)
        self.assertEqual((count,missed),(4,141978))
        self.assertAlmostEqual(ratio,100*421421/563399)
        self.assertEqual(app['cache_label'](rows[0],base+4000)[1],'#506779')

    def test_unknown_and_zero(self):
        rows = self.read(event(1,0,0),event(2,100,None),event(3,100,101),event(4,100,-1))
        self.assertEqual([r.missed for r in rows],[None,None,None,0])
        self.assertTrue(all(r.percent is None for r in rows))
        self.assertEqual(app['summary'](rows[:3]),(0,None,None))
        self.assertEqual(app['summary'](rows),(1,0,None))

    def test_repeats_and_truncation(self):
        rows = self.read(*(event(i) for i in range(15)),event(15,total=14),
                         'x'*150000,'{"payload":"token_count"')
        self.assertEqual([r.stamp-base for r in rows],list(range(14,4,-1)))

    def test_boundary(self):
        newest, older, first = self.read(event(1),event(2),event(501,reset=base+18500))
        self.assertTrue(app['crossed'](older,newest))
        self.assertFalse(app['crossed'](first,older))

if __name__ == '__main__':
    unittest.main()
