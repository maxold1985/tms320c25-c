import json
import tempfile
import unittest
from collections import deque
from pathlib import Path
from c25cpp import Preprocessor
from c25system21 import main as build
from test_abi_execution import execute, signed

ROOT = Path(__file__).resolve().parents[1]
MASTER = ROOT/"examples/system21_cube_master.c"
SLAVE = ROOT/"examples/system21_cube_slave.c"

def source(example, libs):
    pp = Preprocessor([ROOT/"include"])
    return "\n".join(pp.preprocess_file(p) for p in [example] + [ROOT/"libc"/n for n in libs])

class CubeTests(unittest.TestCase):
    def test_cube_pipeline(self):
        memory = {}
        queue = deque()
        writes = []
        def master_write(port, value):
            self.assertEqual((port,value),(2,0x7000))
            addr = 0x8000 + value
            count = memory[addr]
            self.assertEqual(count,55)
            self.assertEqual(memory[addr+count+1],0xffff)
            queue.extend(memory[addr+i] for i in range(count+1))
        master = source(MASTER,["system21_c67.c","system21_math3d.c"])
        self.assertEqual(execute(master,optimize=True,stack_words=512,limit=3000000,
                         io_write=master_write,memory_out=memory)[0],0)
        self.assertEqual(len(queue),56)
        packet = list(queue)
        self.assertEqual(packet[:2],[55,0xc067])
        points = []
        for i in range(8):
            x,y,z = (signed(v,16) for v in packet[2+3*i:5+3*i])
            self.assertTrue(64 <= z <= 512)
            points.append([int(x*128/z)&65535,int(y*128/z)&65535,z])
        self.assertGreater(len(set(tuple(p) for p in points)),4)
        def slave_read(port):
            if port == 2:
                return int(bool(queue))
            if port == 0:
                return queue.popleft()
            if port == 3:
                return 0
            raise AssertionError(port)
        slave = source(SLAVE,["system21_c67_slave.c"])
        self.assertEqual(execute(slave,optimize=True,limit=3000000,io_read=slave_read,
                         io_write=lambda p,v:writes.append((p,v)))[0],0)
        self.assertFalse(queue)
        expected = []
        for i in range(6):
            color,*indices = packet[26+i*5:31+i*5]
            expected += [(0,13),(0,color)]
            for idx in indices:
                expected += [(0,v) for v in points[idx]]
        self.assertEqual(writes,expected)
        self.assertEqual(len(writes),84)
        # MAME's screen-space culling should leave at least one visible face.
        visible = 0
        for i in range(6):
            _,*indices = packet[26+i*5:31+i*5]
            a,b,c,d = [[signed(v,16) for v in points[j]] for j in indices]
            cross = (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
            if cross < 0:
                visible += 1
        self.assertGreater(visible,0)
        self.assertLess(visible,6)

    def test_cube_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            for role,example,stack,limit in [("master",MASTER,512,16384),("slave",SLAVE,256,4096)]:
                with self.subTest(role=role):
                    out=Path(tmp)/role
                    self.assertEqual(build([str(example),"--role",role,"--with-sdk",
                         "--stack-words",str(stack),"-o",str(out)]),0)
                    m=json.loads((out/"manifest.json").read_text())
                    self.assertLessEqual(m["program"]["words"],limit)
                    self.assertLessEqual(m["data"]["words"],512 if role=="slave" else 24576)

    def test_host_boot_gate(self):
        master = source(ROOT/"examples/system21_cube_host_master.c",
                        ["system21_c67.c","system21_math3d.c"])
        writes=[]
        self.assertEqual(execute(master,optimize=True,stack_words=512,limit=6000000,
            io_write=lambda p,v:writes.append((p,v)),memory_initial={0xfff0:0})[0],10)
        self.assertEqual(writes,[])
        self.assertEqual(execute(master,optimize=True,stack_words=512,limit=3000000,
            io_write=lambda p,v:writes.append((p,v)),memory_initial={0xfff0:0xc067})[0],0)
        self.assertEqual(writes,[(2,0x7000)])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(build([str(ROOT/"examples/system21_cube_host_master.c"),
                "--with-sdk","--stack-words","512","-o",tmp]),0)
